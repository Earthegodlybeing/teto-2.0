"""hands.py - runs validated actions on the desktop through pyautogui.

Safety layers: only actions that actions.parse_action() accepted can run; typing and
key presses need confirmation; the pyautogui failsafe (mouse to the top-left corner)
is on; Ctrl+Alt+Q aborts if the optional pynput package is installed; dry-run mode
only describes what would happen. Positions are in Teto's own screen (monitors.py, config.WORK_SCREEN).

Typing: plain ASCII goes through pyautogui as before. Text with other letters (Polish ż, Vietnamese ế, emoji)
is sent as Unicode key events (Windows SendInput with KEYEVENTF_UNICODE), one character at a time, with the
same abort and failsafe checks between characters. pyautogui alone cannot type those letters.

Manual test (dry run unless --live):
    python hands.py move 500 400
    python hands.py --live click 500 400
    python hands.py type hello
    python hands.py press ctrl+l
    python hands.py scroll -3
"""
import ctypes
import logging
import sys
import threading
import time
from dataclasses import dataclass

import actions
import monitors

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


# -- Unicode typing (Windows SendInput) -------------------------------------------------------------------
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
TYPE_INTERVAL = 0.02  # seconds between characters, the same pace as pyautogui.write


class _MOUSEINPUT(ctypes.Structure):  # only here so the union has the size Windows expects
    _fields_ = (
        ("dx", ctypes.c_int32), ("dy", ctypes.c_int32), ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t),
    )  # fmt: skip


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = (
        ("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16), ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t),
    )  # fmt: skip


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = (("uMsg", ctypes.c_uint32), ("wParamL", ctypes.c_uint16), ("wParamH", ctypes.c_uint16))


class _INPUTUNION(ctypes.Union):
    _fields_ = (("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT))


class _INPUT(ctypes.Structure):
    _fields_ = (("type", ctypes.c_uint32), ("u", _INPUTUNION))


def unicode_events(char):
    """The key events for one character: (UTF-16 code unit, flags), a press and a release per unit.
    Letters outside the basic plane (most emoji) are two units, a surrogate pair."""
    data = char.encode("utf-16-le")
    units = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    return [(unit, flags) for unit in units for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]


def send_unicode_char(char):
    """Type one character into the window in front (Windows only). Raises HandsError if Windows refused it."""
    events = unicode_events(char)
    batch = (_INPUT * len(events))()
    for item, (unit, flags) in zip(batch, events, strict=True):
        item.type = INPUT_KEYBOARD
        item.u.ki = _KEYBDINPUT(0, unit, flags, 0, 0)
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.SendInput.argtypes = (ctypes.c_uint, ctypes.POINTER(_INPUT), ctypes.c_int)
    user32.SendInput.restype = ctypes.c_uint
    sent = user32.SendInput(len(events), batch, ctypes.sizeof(_INPUT))
    if sent != len(events):
        raise HandsError(f"Windows did not accept the key events for {char!r} (sent {sent} of {len(events)})")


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
        type_char=None,
        sleep=time.sleep,
        area=None,
    ):
        # area: () -> monitors.Area, Teto's screen. Clicks and moves are in THAT screen's pixels and are shifted
        # onto it here (Dawid 2026-10-23: her workspace is screen 2). The real mouse uses monitors.current; a test
        # backend without an area keeps (0, 0) and its own size.
        if area is None and backend is None:
            area = monitors.current
        self._area = area
        if backend is None:
            if pyautogui is None:
                raise HandsError("pyautogui is not installed (pip install pyautogui)")
            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = pause
            backend = pyautogui
            if type_char is None and sys.platform == "win32":
                type_char = send_unicode_char  # the real keyboard: only with the real backend, never in tests
        self.backend = backend
        self._type_char = type_char  # types ONE non-ASCII-capable character, or None: ASCII only
        self._sleep = sleep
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

    def work_area(self):
        """Teto's screen (monitors.Area), or None when this backend has no area (tests)."""
        if self._area is None:
            return None
        try:
            return self._area()
        except monitors.MonitorError as exc:
            raise HandsError(f"I cannot read the monitors: {exc}") from exc

    def screen_size(self):
        area = self.work_area()
        if area is not None:
            return area.size
        width, height = self.backend.size()
        return int(width), int(height)

    def _desktop(self, x, y):
        """A point of Teto's screen in Windows desktop pixels (what the mouse needs)."""
        area = self.work_area()
        return area.to_global(x, y) if area is not None else (x, y)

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
            x, y = self._desktop(action.x, action.y)
            backend.moveTo(x, y, duration=0.2)
        elif action.kind == "click":
            clicks = 2 if action.double else 1
            x, y = self._desktop(action.x, action.y)
            backend.click(x=x, y=y, clicks=clicks, button=action.button, duration=0.2)
        elif action.kind == "type":
            if action.text.isascii():
                backend.write(action.text, interval=TYPE_INTERVAL)
            else:
                self._type_unicode(action.text)
        elif action.kind == "press":
            if len(action.keys) == 1:
                backend.press(action.keys[0])
            else:
                backend.hotkey(*action.keys)
        elif action.kind == "scroll":
            backend.scroll(action.amount)
        else:
            raise actions.ActionError(f"unsupported action '{action.kind}'")

    def _type_unicode(self, text):
        """Type text with letters pyautogui cannot type, one character at a time.

        Between characters the abort hotkey and the failsafe corner are checked, like pyautogui does per key.
        """
        if self._type_char is None:
            raise HandsError("this keyboard can only type plain ASCII text here (no Unicode typing on this system)")
        check = getattr(self.backend, "failSafeCheck", None)
        for char in text:
            if self._abort.is_set():
                raise Aborted("aborted while typing")
            if check is not None:
                check()  # raises the failsafe exception when the mouse is in the corner
            self._type_char(char)
            self._sleep(TYPE_INTERVAL)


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
