"""hands.py - runs validated actions on the desktop through pyautogui.

Safety layers: only actions that actions.parse_action() accepted can run; typing and
key presses need confirmation; the pyautogui failsafe (mouse to the top-left corner)
is on; Ctrl+Alt+Q aborts if the optional pynput package is installed; dry-run mode
only describes what would happen. Only the primary monitor is supported.

Manual test (dry run unless --live):
    python hands.py move 500 400
    python hands.py --live click 500 400
    python hands.py type hello
    python hands.py press ctrl+l
    python hands.py scroll -3
"""
import logging
import sys
import threading
from dataclasses import dataclass

import actions

try:
    import pyautogui
except ImportError:  # optional here so the tests can run without a display
    pyautogui = None

try:
    from pynput import keyboard
except ImportError:  # optional: only needed for the abort hotkey
    keyboard = None

_log = logging.getLogger(__name__)


class HandsError(RuntimeError):
    """Base class for desktop-control failures."""


class Aborted(HandsError):
    """The abort hotkey or the failsafe corner stopped the run."""


class _NeverRaised(Exception):
    """Stand-in for a failsafe exception class a backend does not have."""


@dataclass(frozen=True)
class Result:
    ok: bool
    message: str


def console_confirm(description):
    answer = input(f"Allow Teto to {description}? [y/N] ").strip().lower()
    return answer in {"y", "yes"}


class Hands:
    def __init__(
        self,
        backend=None,
        *,
        confirm=console_confirm,
        dry_run=False,
        pause=0.15,
        abort_hotkey="<ctrl>+<alt>+q",
    ):
        if backend is None:
            if pyautogui is None:
                raise HandsError("pyautogui is not installed (pip install pyautogui)")
            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = pause
            backend = pyautogui
        self.backend = backend
        self.confirm = confirm
        self.dry_run = dry_run
        self._abort = threading.Event()
        self._failsafe = getattr(backend, "FailSafeException", _NeverRaised)
        self._listener = self._start_abort_listener(abort_hotkey)

    def _start_abort_listener(self, hotkey):
        if not hotkey:
            return None
        if keyboard is None:
            _log.warning(
                "pynput is not installed: abort hotkey disabled (failsafe corner works)"
            )
            return None
        listener = keyboard.GlobalHotKeys({hotkey: self.abort})
        listener.start()
        return listener

    def abort(self):
        self._abort.set()
        _log.warning("abort requested: no more actions will run")

    def reset_abort(self):
        self._abort.clear()

    @property
    def aborted(self):
        return self._abort.is_set()

    def screen_size(self):
        width, height = self.backend.size()
        return int(width), int(height)

    def close(self):
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    def execute(self, action, *, confirmed=False):
        """Run one validated action. Returns a Result; raises Aborted if stopped.

        confirmed=True means the caller already got your approval for a whole plan that
        includes this action, so the per-action prompt is skipped.
        """
        if self._abort.is_set():
            raise Aborted("aborted; call reset_abort() to continue")
        self._check_bounds(action)
        description = actions.describe(action)
        if self.dry_run:
            return Result(True, f"[dry run] would {description}")
        needs_ok = actions.needs_confirmation(action) and not confirmed
        if needs_ok and not self.confirm(description):
            return Result(False, f"denied: {description}")
        try:
            self._perform(action)
        except self._failsafe as exc:
            self._abort.set()
            raise Aborted("failsafe corner triggered") from exc
        return Result(True, f"done: {description}")

    def _check_bounds(self, action):
        if action.kind not in ("move", "click"):
            return
        width, height = self.screen_size()
        x, y = action.x, action.y
        if x is None or y is None or not (0 <= x < width and 0 <= y < height):
            raise actions.ActionError(f"({x}, {y}) is outside the {width}x{height} screen")

    def _perform(self, action):
        backend = self.backend
        if action.kind == "move":
            backend.moveTo(action.x, action.y, duration=0.2)
        elif action.kind == "click":
            clicks = 2 if action.double else 1
            backend.click(
                x=action.x, y=action.y, clicks=clicks, button=action.button, duration=0.2
            )
        elif action.kind == "type":
            backend.write(action.text, interval=0.02)
        elif action.kind == "press":
            if len(action.keys) == 1:
                backend.press(action.keys[0])
            else:
                backend.hotkey(*action.keys)
        elif action.kind == "scroll":
            backend.scroll(action.amount)
        else:
            raise actions.ActionError(f"unsupported action '{action.kind}'")


def _to_int(text):
    try:
        return int(text)
    except ValueError:
        return text  # parse_action will reject it with a clear message


def _args_to_data(args):
    kind, rest = args[0], args[1:]
    data = {"action": kind}
    if kind in ("move", "click") and len(rest) >= 2:
        data.update(x=_to_int(rest[0]), y=_to_int(rest[1]))
        if kind == "click":
            data["button"] = "right" if "right" in rest[2:] else "left"
            data["double"] = "double" in rest[2:]
    elif kind == "type":
        data["text"] = " ".join(rest)
    elif kind == "press" and rest:
        data["key"] = rest[0]
    elif kind == "scroll" and rest:
        data["amount"] = _to_int(rest[0])
    return data


def _main(argv):
    live = "--live" in argv
    args = [a for a in argv if a != "--live"]
    if not args:
        print(__doc__)
        return 2
    try:
        with Hands(dry_run=not live) as hands:
            width, height = hands.screen_size()
            print(f"Screen: {width}x{height} ({'LIVE' if live else 'dry run'})")
            action = actions.parse_action(_args_to_data(args), (width, height))
            print(hands.execute(action).message)
    except (actions.ActionError, HandsError) as exc:
        print(f"[error] {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
