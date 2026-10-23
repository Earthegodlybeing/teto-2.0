"""monitors.py - which screen is Teto's: her work area (Dawid 2026-10-23: "make teto workspace in screen 2 always").

Teto sees, clicks and types on ONE monitor, config.WORK_SCREEN:
    "second"   the first monitor that is not the main one (Dawid's BenQ, left of his Odyssey); the main one when
               there is no other (a laptop, a monitor switched off)
    "primary"  the main monitor, the old behaviour
    "BNQ"      any other text: the monitor whose id or name contains it (mss lists ids like ...DISPLAY#BNQ7821#...)
    "2"        a number: that monitor in mss's list (1 = the first screen after the union of all of them)

Everything inside Teto works in that monitor's OWN pixels: (0, 0) is its top-left corner, whatever Windows' desktop
coordinates are (Dawid's BenQ starts at x = -1920, y = 357). Only the edges translate: the screenshot (screen.grab),
the UI Automation rectangles (screen.snapshot), the real mouse (hands.Hands) and the window under a point
(screen.window_at). current() reads the monitors at most every REFRESH seconds, so plugging one in or out is noticed.
"""
import time
from dataclasses import dataclass

try:
    import mss
except ImportError:
    mss = None

import config

REFRESH = 5.0  # seconds a reading of the monitors is trusted


class MonitorError(RuntimeError):
    """The monitors could not be read."""


@dataclass(frozen=True)
class Area:
    left: int  # Windows desktop pixels (can be negative: a screen left of or above the main one)
    top: int
    width: int
    height: int
    primary: bool = False
    name: str = ""
    note: str = ""  # why this one, when it is not what WORK_SCREEN asked for

    @property
    def origin(self):
        return self.left, self.top

    @property
    def size(self):
        return self.width, self.height

    def to_global(self, x, y):
        return x + self.left, y + self.top

    def to_local(self, x, y):
        return x - self.left, y - self.top

    def contains(self, x, y):
        """Is a point in Windows desktop pixels on this monitor?"""
        return self.left <= x < self.left + self.width and self.top <= y < self.top + self.height

    def holds(self, rect):
        """Is the middle of a (left, top, right, bottom) desktop rectangle on this monitor?"""
        left, top, right, bottom = rect
        return self.contains((left + right) // 2, (top + bottom) // 2)

    def grab_box(self):
        """The dict mss.grab wants."""
        return {"left": self.left, "top": self.top, "width": self.width, "height": self.height}


def _is_primary(monitor):
    if "is_primary" in monitor:
        return bool(monitor["is_primary"])
    return monitor.get("left") == 0 and monitor.get("top") == 0


def _area(monitor, note=""):
    name = str(monitor.get("unique_id") or monitor.get("name") or "")
    return Area(int(monitor["left"]), int(monitor["top"]), int(monitor["width"]), int(monitor["height"]),
                _is_primary(monitor), name, note)  # fmt: skip


def choose(monitors, wanted=None):
    """The Area for WORK_SCREEN among mss's monitors (index 0 is the union of all screens and is skipped)."""
    screens = [m for m in list(monitors)[1:] if m.get("width") and m.get("height")]
    if not screens:
        raise MonitorError("no monitor found")
    primary = next((m for m in screens if _is_primary(m)), screens[0])
    wanted = str(config.WORK_SCREEN if wanted is None else wanted).strip()
    key = wanted.lower()
    if key in ("", "primary", "main", "1st", "first"):
        return _area(primary)
    if key in ("second", "secondary", "other", "2nd"):
        other = next((m for m in screens if m is not primary), None)
        return _area(other) if other is not None else _area(primary, "only one monitor: Teto uses the main one")
    if key.isdigit():
        number = int(key)
        if 1 <= number <= len(screens):
            return _area(screens[number - 1])
        return _area(primary, f"there is no monitor {number}: Teto uses the main one")
    for monitor in screens:
        if key in f"{monitor.get('unique_id', '')} {monitor.get('name', '')}".lower():
            return _area(monitor)
    return _area(primary, f"no monitor matches {wanted!r}: Teto uses the main one")


def _open_mss():
    if mss is None:
        raise MonitorError("mss is not installed (pip install mss)")
    return (getattr(mss, "MSS", None) or mss.mss)()  # mss 10 renamed mss.mss() to mss.MSS()


_cache = {"at": None, "monitors": None}


def current(*, clock=time.monotonic, reader=None):
    """Teto's work area now. The monitor list is read again after REFRESH seconds."""
    now = clock()
    if _cache["monitors"] is None or _cache["at"] is None or now - _cache["at"] > REFRESH:
        if reader is None:
            with _open_mss() as sct:
                monitors = [dict(m) for m in sct.monitors]
        else:
            monitors = reader()
        _cache.update(at=now, monitors=monitors)
    return choose(_cache["monitors"])


def forget():
    """Read the monitors again next time (after the setting changed)."""
    _cache.update(at=None, monitors=None)
