"""control.py - carries out a desktop request: parse it, find the element, act, verify.

The steps are intents.parse, screen.snapshot, matching.resolve, hands.execute, then a second
screenshot to check that something on screen changed. If no element name matches and a picker
is given (picker.pick), a model chooses from the element list; that choice is confirmed first.
From the command line it is a dry run unless you pass --live.

Manual test:
    python control.py "can you open file explorer?"
    python control.py --live "click start"
"""
import json
import re
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import actions
import config
import hands
import intents
import llm
import matching
import picker
import screen

OPEN_KINDS = ("Button", "SplitButton", "ListItem", "MenuItem", "Hyperlink")
HELP = (
    "I can open or click something by name, go to a site, type text, press a key, "
    "or scroll up/down. Try: open file explorer. To work inside another window: "
    "in opera, click the search box."
)
# What people call a window -> a regex for its title. "browser" means any known browser.
WINDOW_ALIASES = {
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "code": "Visual Studio Code",
    "explorer": "File Explorer",
    "settings": "Settings",
}
DEFAULT_TRACE = Path(__file__).parent / "logs" / "trace.jsonl"
# Clicking something with one of these words in its name asks for confirmation first.
RISKY_NAME = re.compile(
    r"\b(?:close|exit|quit|delete|remove|uninstall|shut ?down|restart|sign out|log out"
    r"|erase|format|reset)\b"
)
# The model may only click things that navigate. Anything that sounds like an action
# (sync, push, delete, ...) is refused unless the user's own words contain that word.
AI_ACTION_WORDS = re.compile(
    r"\b(?:sync|synchronize|push|pull|publish|commit|send|submit|post|delete|remove|erase"
    r"|uninstall|install|pay|buy|purchase|order|sign out|log out|logout|shut ?down|restart"
    r"|format|reset|close|exit|quit|stop|kill|discard|clear|empty)\b"
)


@dataclass(frozen=True)
class Report:
    ok: bool
    message: str
    choices: tuple = ()  # candidate names when the request matched several things
    changed: bool | None = None  # did the screen visibly change? None = not checked


class Trace:
    """Appends one JSON line per request. Typed text is never written, only its length."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None

    def log(self, **event):
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), **event}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def is_browser(title, hints=None):
    cleaned = screen.clean_name(title).lower()
    wanted = config.BROWSER_HINTS if hints is None else hints
    return any(cleaned.endswith(hint.lower()) for hint in wanted)


def _is_risky(name):
    return RISKY_NAME.search(matching.normalize_name(name)) is not None


def ai_blocked_word(name, target):
    """The action word that makes an AI-picked element too risky to click, else None."""
    asked = matching.normalize_name(target)
    for word in AI_ACTION_WORDS.findall(matching.normalize_name(name)):
        if word not in asked:
            return word
    return None


def _trace_fields(intent):
    if intent.kind == "unknown":
        return {"intent": "unknown"}
    if intent.kind == "type":
        return {"intent": "type", "chars": len(intent.text)}
    if intent.kind == "scroll":
        return {"intent": "scroll", "amount": intent.amount}
    if intent.kind == "press":
        return {"intent": "press", "key": intent.text}
    fields = {"intent": intent.kind, "target": intent.target}
    if intent.window:
        fields["window"] = intent.window
    return fields


class Controller:
    def __init__(
        self,
        manager,
        *,
        snapshot=screen.snapshot,
        foreground_title=screen.foreground_title,
        find_windows=screen.find_windows,
        sites=None,
        trace=None,
        settle=0.4,
        sleep=time.sleep,
        min_change=0.002,
        pick=None,
        window_at=screen.window_at,
    ):
        self.hands = manager
        self._snapshot = snapshot
        self._foreground_title = foreground_title
        self._find_windows = find_windows
        self.sites = config.SITES if sites is None else sites
        self.trace = trace or Trace()
        self.settle = settle
        self._sleep = sleep
        self.min_change = min_change
        self._window_at = window_at
        self._pick = pick  # callable(target, elements) -> Element or None, or None

    def handle(self, text):
        intent = intents.parse(text)
        try:
            report = self._dispatch(intent)
        except (actions.ActionError, hands.HandsError, screen.ScreenError) as exc:
            report = Report(False, f"Could not do that: {exc}")
        # Typed text can be a password, so the trace keeps only its length and the outcome.
        message = "(typed text not logged)" if intent.kind == "type" else report.message
        self.trace.log(**_trace_fields(intent), ok=report.ok, message=message)
        return report

    def _dispatch(self, intent):
        if intent.kind == "unknown":
            return Report(False, HELP)
        if intent.kind == "scroll":
            return self._simple({"action": "scroll", "amount": intent.amount})
        if intent.kind == "type":
            return self._simple({"action": "type", "text": intent.text})
        if intent.kind == "press":
            return self._simple({"action": "press", "key": intent.text})
        if intent.kind == "goto":
            url = intents.to_url(intent.target, self.sites)
            if url is None:
                known = ", ".join(sorted(self.sites))
                message = f"I only open http(s) addresses and known sites ({known})."
                return Report(False, message)
            return self._open_url(url)
        return self._find_and_click(intent)

    def _simple(self, data):
        action = actions.parse_action(data, self.hands.screen_size())
        result = self.hands.execute(action)
        return Report(result.ok, result.message)

    def _resolve_window(self, name):
        """(handle, title) of the window the user named, or a failure Report."""
        key = name.strip().lower()
        if key in ("browser", "web browser", "my browser"):
            pattern = "(?:" + "|".join(re.escape(h) for h in config.BROWSER_HINTS) + ")$"
        else:
            pattern = re.escape(WINDOW_ALIASES.get(key, name.strip()))
        found = self._find_windows(pattern)
        if not found:
            return Report(False, f"I couldn't find a window called '{name}'.")
        return found[0]

    def _find_and_click(self, intent):
        scope = None
        if intent.window:
            scope = self._resolve_window(intent.window)
            if isinstance(scope, Report):
                return scope
            before = self._snapshot(hwnds=[scope[0]])
        else:
            before = self._snapshot()
        kinds = OPEN_KINDS if intent.kind == "open" else None
        found = matching.resolve(intent.target, before.elements, kinds)
        if found.status == "ambiguous":
            names = tuple(m.element.name for m in found.matches)
            listed = "; ".join(names[:5])
            return Report(False, f"That matches several things: {listed}. Which one?", names)
        ai_pick = False
        if found.status == "none":
            url = intents.to_url(intent.target, self.sites) if intent.kind == "open" else None
            if url:
                return self._open_url(url)
            try:
                element = self._ask_picker(intent.target, before.elements, kinds)
            except llm.LLMError as exc:
                message = f"I couldn't find '{intent.target}' by name and the AI helper failed: {exc}"
                return Report(False, message)
            if element is None:
                close = ", ".join(m.element.name for m in found.matches)
                hint = f" Closest: {close}." if close else ""
                return Report(False, f"I couldn't find '{intent.target}' on screen.{hint}")
            ai_pick = True
        else:
            element = found.best.element
        return self._click_element(element, intent, before, ai_pick, scope)

    def _ask_picker(self, target, elements, kinds):
        if self._pick is None:
            return None
        allowed = [e for e in elements if kinds is None or e.kind in kinds]
        return self._pick(target, allowed)

    def _click_element(self, element, intent, before, ai_pick, scope=None):
        if ai_pick:
            word = ai_blocked_word(element.name, intent.target)
            if word:
                message = (
                    f"The AI picked '{element.name}', but that sounds like an action "
                    f"('{word}'), so I won't click it on a guess. Say its name if you mean it."
                )
                return Report(False, message)
        x, y = element.center
        if scope is not None and self._window_at(x, y) != scope[0]:
            message = (
                f"'{element.name}' is in '{scope[1]}', but another window is on top of that "
                "spot, so I won't click there. Bring that window to the front and try again."
            )
            return Report(False, message)
        reasons = []
        if _is_risky(element.name):
            reasons.append("this can close or delete things")
        if ai_pick and config.CONFIRM_AI_PICKS:
            reasons.append(f"picked by the AI, not an exact match for '{intent.target}'")
        if reasons and not self.hands.dry_run:
            question = f"click '{element.name}' ({'; '.join(reasons)})"
            if not self.hands.confirm(question):
                return Report(False, f"Cancelled: {question}")
        click = {
            "action": "click",
            "x": x,
            "y": y,
            "button": intent.button,
            "double": intent.double,
        }
        action = actions.parse_action(click, before.size)
        result = self.hands.execute(action)
        label = f"{result.message} -> '{element.name}'"
        label += f" in '{scope[1]}'" if scope else ""
        label += " [AI pick]" if ai_pick else ""
        if not result.ok or self.hands.dry_run:
            return Report(result.ok, label)
        self._sleep(self.settle)
        after = self._snapshot(use_uia=False)
        changed = screen.diff_ratio(before.image, after.image) >= self.min_change
        note = "screen changed" if changed else "nothing visibly changed"
        return Report(True, f"{label} ({note})", changed=changed)

    def _find_browser_window(self):
        for hint in config.BROWSER_HINTS:
            found = self._find_windows(re.escape(hint) + "$")
            if found:
                return hint, found[0][1]
        return None

    def _bring_browser_forward(self):
        """Click the browser's taskbar button, then check that it really is in front."""
        browser = self._find_browser_window()
        if browser is None:
            return Report(False, "I couldn't find an open browser window.")
        hint, title = browser
        suffix = rf"\s*[-\u2013\u2014]\s*{re.escape(hint)}$"
        label = re.sub(suffix, "", screen.clean_name(title), flags=re.IGNORECASE)
        snap = self._snapshot()
        found = matching.resolve(label, snap.elements, ("Button",))
        if found.status != "ok":
            return Report(False, f"I couldn't find your browser's taskbar button ('{label}').")
        element = found.best.element
        x, y = element.center
        action = actions.parse_action({"action": "click", "x": x, "y": y}, snap.size)
        result = self.hands.execute(action)
        text = f"{result.message} -> '{element.name}' (browser)"
        if self.hands.dry_run or not result.ok:
            return Report(result.ok, text)
        for _ in range(6):
            self._sleep(self.settle)
            if is_browser(self._foreground_title()):
                return Report(True, text)
        return Report(
            False, "I clicked the browser's taskbar button, but it did not come forward."
        )

    def _open_url(self, url):
        need_focus = not is_browser(self._foreground_title())
        size = self.hands.screen_size()
        plan = [
            actions.parse_action(data, size)
            for data in (
                {"action": "press", "key": "ctrl+t"},
                {"action": "type", "text": url},
                {"action": "press", "key": "enter"},
            )
        ]
        first = "bring the browser forward, " if need_focus else ""
        steps = "Ctrl+T, type the address, Enter"
        description = f"open {url} in a new browser tab ({first}{steps})"
        if not self.hands.dry_run and not self.hands.confirm(description):
            return Report(False, f"Cancelled: {description}")
        messages = []
        if need_focus:
            focus = self._bring_browser_forward()
            if not focus.ok:  # never type anything unless a browser is really in front
                return focus
            messages.append(focus.message)
        for index, action in enumerate(plan):
            if index:
                self._sleep(self.settle)
            messages.append(self.hands.execute(action, confirmed=True).message)
        return Report(True, "; ".join(messages))


def _main(argv):
    live = "--live" in argv
    words = [word for word in argv if word != "--live"]
    if not words:
        print(__doc__)
        return 2
    try:
        with hands.Hands(dry_run=not live) as manager:
            report = Controller(manager, trace=Trace(DEFAULT_TRACE), pick=picker.pick).handle(" ".join(words))
    except hands.HandsError as exc:
        print(f"[error] {exc}")
        return 1
    print(("OK: " if report.ok else "NOT DONE: ") + report.message)
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
