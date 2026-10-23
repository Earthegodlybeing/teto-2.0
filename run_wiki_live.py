"""run_wiki_live.py - `python wiki_eval.py --live --only 1,2,3` for VS Code's Run button.

Starts the Teto browser first if it is not running: the same Opera GX, profile folder and settings as
the desktop shortcut that tools/make_teto_browser_shortcut.ps1 makes (its own profile, debugging port
on this PC only). Then Teto browses Wikipedia for three questions. Stop: Ctrl+Alt+Q or mouse corner.
Other arguments replace "--only 1,2,3": python run_wiki_live.py --only 1,4,7
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import cdp
import config
import monitors
import wiki_eval


def teto_browser_command(env=None):
    """The command line of the Teto browser shortcut, or None when Opera is not found."""
    env = os.environ if env is None else env
    roots = [Path(env.get("LOCALAPPDATA", "")) / "Programs", Path(env.get("ProgramFiles", "")),
             Path(env.get("ProgramFiles(x86)", ""))]  # fmt: skip
    for root in roots:
        for name in ("Opera GX", "Opera"):
            exe = root / name / "opera.exe"
            if exe.is_file():
                profile = Path(env.get("LOCALAPPDATA", "")) / "Teto2" / "opera-profile"
                return [
                    str(exe), f"--user-data-dir={profile}", f"--remote-debugging-port={config.BROWSER_PORT}",
                    "--remote-debugging-address=127.0.0.1", "--no-first-run", "--no-default-browser-check",
                ]  # fmt: skip
    return None


def place_browser(browser, area=None):
    """Teto's browser on Teto's screen (Dawid 2026-10-23: her workspace is screen 2). Never stops a job."""
    place = getattr(browser, "place_window", None)
    if place is None or not config.WORK_SCREEN_MOVE_WINDOWS:
        return False
    try:
        moved = place(area or monitors.current())
    except (cdp.CDPError, monitors.MonitorError, OSError) as exc:
        print(f"(could not put the Teto browser on Teto's screen: {exc})")
        return False
    if moved:
        print("(moved the Teto browser to Teto's screen)")
    return moved


def ensure_teto_browser(browser=None, start=subprocess.Popen, sleep=time.sleep, wait=20.0, env=None):
    """True when the Teto browser answers on its port (started here if needed), else False. It is put on Teto's
    screen (config.WORK_SCREEN) either way."""
    browser = browser or cdp.Browser()
    if browser.is_up():
        place_browser(browser)
        return True
    command = teto_browser_command(env)
    if command is None:
        print("[error] opera.exe not found; start the Teto browser from its desktop shortcut")
        return False
    print("(starting the Teto browser...)")
    start(command)
    for _ in range(int(wait / 0.5)):
        sleep(0.5)
        if browser.is_up():
            place_browser(browser)
            return True
    print("[error] the Teto browser did not answer on its port")
    return False


if __name__ == "__main__":
    if not ensure_teto_browser():
        sys.exit(1)
    sys.exit(wiki_eval._main(["--live", *(sys.argv[1:] or ["--only", "1,2,3"])]))
