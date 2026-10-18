"""apps.py - the apps installed on this PC, found by name and started by code (no model, no typing).

"open spotify" first looks for a button called Spotify on screen (control.py). When there is none,
this module looks the name up in the Start menu list (Windows' own list of installed apps, the one
`Get-StartApps` prints) and starts the app the way the Start menu does. If PowerShell cannot give
the list, the .lnk shortcuts in the two Start Menu folders are used instead.

What keeps this safe:
  * Only entries of that list can be started. A path, a command or a web address in the request is
    never run (`open C:\\x.exe` finds no app called that). The model never picks a command.
  * Starting is `explorer.exe shell:AppsFolder\\<id>` or os.startfile on a shortcut: no shell, no arguments.
  * policy.app_risk() decides whether Teto asks first (shells, admin tools, installers, guesses).

    index = AppIndex()                  # reads the list on first use, keeps it APPS_CACHE_SECONDS
    found = index.find("vs code")       # Found("ok", (App("Visual Studio Code", ...),))
    index.start(found.apps[0])

Manual test (lists, never starts):  python apps.py [words]
"""
import difflib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass

import config

# Start menu entries that are not apps: uninstallers, readmes, links to websites.
_JUNK = re.compile(
    r"\buninstall\w*\b|\bread ?me\b|release notes|\blicen[cs]e\b|\bdocumentation\b|\bmanual\b|\bchangelog\b"
    r"|\bwebsite\b|\bhelp\b|\bsupport\b|\bsetup\b|\binstaller?\b|\bupdater?\b|\bcrash\b|\bonline\b",
    re.IGNORECASE,
)
_NOISE = re.compile(r"\((?:x64|x86|64-bit|32-bit)\)", re.IGNORECASE)
_POWERSHELL = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
    "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"
)


class AppError(RuntimeError):
    """The app list could not be read, or the app could not be started."""


@dataclass(frozen=True)
class App:
    name: str
    target: str  # a Start menu AppID ("appid") or the path of a shortcut ("file")
    kind: str = "appid"


@dataclass(frozen=True)
class Found:
    status: str  # "ok", "ambiguous" or "none"
    apps: tuple = ()
    fuzzy: bool = False  # only a spelling-like match: a guess, not the name asked for


def normalize(text):
    """Lower-case words only: "Visual Studio Code (x64)" -> "visual studio code"."""
    text = _NOISE.sub(" ", text.casefold())
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def _clean(apps):
    """Drop junk entries, entries with no usable target and repeats of the same name."""
    seen, kept = set(), []
    for app in apps:
        key = normalize(app.name)
        if not key or not app.target or _JUNK.search(app.name) or key in seen:
            continue
        seen.add(key)
        kept.append(app)
    return kept


# -- reading the list ---------------------------------------------------------------------------


def start_apps_from_json(text):
    """Apps from Get-StartApps' JSON (one object when there is a single app, else a list)."""
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise AppError(f"the app list was not readable: {exc}") from exc
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise AppError("the app list had an unexpected shape")
    apps = []
    for row in data:
        if isinstance(row, dict) and isinstance(row.get("Name"), str) and isinstance(row.get("AppID"), str):
            apps.append(App(row["Name"].strip(), row["AppID"].strip(), "appid"))
    return apps


def _powershell_list():
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _POWERSHELL],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=config.APPS_LIST_TIMEOUT,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # no console window flashing up
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise AppError(f"PowerShell gave no app list ({(result.stderr or '').strip()[:120] or 'empty'})")
    return start_apps_from_json(result.stdout)


def start_menu_folders():
    folders = []
    for variable in ("ProgramData", "APPDATA"):
        base = os.environ.get(variable)
        if base:
            folders.append(os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs"))
    return folders


def shortcut_list(folders=None):
    """Apps from the .lnk files in the Start Menu folders (the fallback)."""
    apps = []
    for folder in start_menu_folders() if folders is None else folders:
        for root, _dirs, files in os.walk(folder):
            for file in files:
                stem, extension = os.path.splitext(file)
                if extension.lower() == ".lnk":
                    apps.append(App(stem, os.path.join(root, file), "file"))
    return apps


def read_installed():
    """The installed apps: PowerShell's list, else the shortcuts. Raises AppError if neither works."""
    if sys.platform != "win32":
        raise AppError("the app list only exists on Windows")
    try:
        return _powershell_list()
    except (AppError, OSError, subprocess.SubprocessError):
        apps = shortcut_list()
        if not apps:
            raise AppError("I couldn't read the list of installed apps") from None
        return apps


def start_app(app):
    """Start it the way the Start menu does. No shell, no arguments."""
    try:
        if app.kind == "file":
            os.startfile(app.target)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app.target])
    except (OSError, AttributeError) as exc:
        raise AppError(f"couldn't start {app.name}: {exc}") from exc


# -- finding by name ------------------------------------------------------------------------------


def _words(text):
    return normalize(text).split()


def match(query, apps):
    """Found for what the user called the app (an alias like "vs code" is tried first, then the words as said)."""
    alias = config.APP_ALIASES.get(normalize(query))
    found = _match(alias, apps) if alias else Found("none")
    return found if found.status != "none" else _match(query, apps)


def _match(query, apps):
    """Names are compared by code; nothing is guessed silently.

    Order: the whole name ("notepad"), then names that start with it, then names containing all the
    words. One winner is "ok"; several in the best group is "ambiguous"; only a spelling-alike (difflib)
    is "ok" with fuzzy=True, which policy treats as a guess.
    """
    wanted = normalize(query)
    if not wanted:
        return Found("none")
    words = wanted.split()
    rows = [(app, normalize(app.name)) for app in apps]
    groups = (
        [app for app, name in rows if name == wanted],
        [app for app, name in rows if name.startswith(wanted + " ")],
        [app for app, name in rows if set(words) <= set(name.split())],
    )
    for group in groups:
        if len(group) == 1:
            return Found("ok", tuple(group))
        if group:
            return Found("ambiguous", tuple(sorted(group, key=lambda a: len(a.name)))[:6])
    close = difflib.get_close_matches(wanted, [name for _app, name in rows], n=2, cutoff=config.APPS_FUZZY_CUTOFF)
    found = tuple(next(app for app, name in rows if name == c) for c in close)
    if len(found) == 1:
        return Found("ok", found, fuzzy=True)
    if found:
        return Found("ambiguous", found, fuzzy=True)
    return Found("none")


class AppIndex:
    """The installed apps, read once and kept for a while (reading takes a second or two)."""

    def __init__(self, reader=read_installed, starter=start_app, clock=time.monotonic):
        self._reader = reader
        self._starter = starter
        self._clock = clock
        self._apps = None
        self._read_at = 0.0

    def apps(self, *, refresh=False):
        old = self._apps is None or self._clock() - self._read_at > config.APPS_CACHE_SECONDS
        if refresh or old:
            self._apps = _clean(self._reader())
            self._read_at = self._clock()
        return list(self._apps)

    def find(self, query):
        """Found for the request. Reads the list if needed; raises AppError if it cannot be read."""
        apps = self.apps()
        found = match(query, apps)
        if found.status == "none" and self._clock() - self._read_at > 30:  # maybe just installed
            found = match(query, self.apps(refresh=True))
        return found

    def start(self, app):
        self._starter(app)


def lines(index, query="", limit=40):
    """Lines for `/apps [words]`: what Teto can start, or what a name would start (never starts anything)."""
    if index is None:
        return ["(starting apps by name is off)"]
    try:
        apps = index.apps()
    except AppError as exc:
        return [f"(I couldn't read the app list: {exc})"]
    query = query.strip()
    if query:
        found = match(query, apps)
        names = ", ".join(a.name for a in found.apps)
        guess = " (a guess: I would ask first)" if found.fuzzy else ""
        if found.status == "none":
            return [f"(no installed app matches '{query}')"]
        word = "would start" if found.status == "ok" else "matches several"
        return [f"({word}: {names}{guess})"]
    names = sorted((a.name for a in apps), key=str.casefold)
    more = f", and {len(names) - limit} more (/apps <name> checks one)" if len(names) > limit else ""
    return [f"({len(names)} installed apps: " + ", ".join(names[:limit]) + more + ")"]


def _main(argv):
    try:
        apps = AppIndex().apps()
    except AppError as exc:
        print(f"[error] {exc}")
        return 1
    query = " ".join(argv)
    if query:
        found = match(query, apps)
        print(f"{found.status}{' (fuzzy)' if found.fuzzy else ''}: " + ", ".join(a.name for a in found.apps))
    else:
        print(f"{len(apps)} apps")
        for app in sorted(apps, key=lambda a: a.name.casefold()):
            print(" ", app.name)
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
