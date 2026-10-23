"""screen.py - sees Teto's screen (monitors.py): screenshot, UI Automation elements, overlays.

Order of preference for finding something to click:
  1. UI Automation: exact names and rectangles, nothing to guess.
  2. A vision model that is shown the numbered overlay and picks a NUMBER, never raw
     coordinates. Crops (crop_region) give it a zoomed view of one area.
Only Teto's own monitor is used (config.WORK_SCREEN, Dawid's second screen). Every position here is in THAT
monitor's pixels, (0, 0) = its top-left corner: UI Automation rectangles are moved there, and window_at / hands
add the monitor's place back. Her "active window" is the top window ON her screen, never the one you are using on
yours; the taskbar read is the one on her screen.

Manual test:
    python screen.py                      # active window + taskbar, writes overlay.png
    python screen.py --list               # titles of the visible windows
    python screen.py --title "Explorer"   # read a window by title, no focus needed
    python screen.py --delay 5            # wait first, then read the active window
    python screen.py --no-uia             # screenshot only
"""
import argparse
import base64
import ctypes
import logging
import os
import re
import sys
import time
import unicodedata
import warnings
from collections import deque
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFont

import config
import monitors

try:
    import mss
except ImportError:
    mss = None

try:
    from comtypes import COMError
except ImportError:
    COMError = OSError

with warnings.catch_warnings():
    # pywinauto prints a harmless "Revert to STA COM threading mode" warning on import.
    warnings.filterwarnings("ignore", message="Revert to STA COM threading mode")
    try:
        from pywinauto.uia_element_info import UIAElementInfo
    except ImportError:
        UIAElementInfo = None

_log = logging.getLogger(__name__)

INTERACTIVE_KINDS = (
    "Button", "SplitButton", "Edit", "ComboBox", "CheckBox", "RadioButton",
    "MenuItem", "TabItem", "ListItem", "TreeItem", "DataItem", "Hyperlink", "Slider",
)  # fmt: skip
MIN_SIDE = 6  # elements thinner than this many pixels are ignored
MAX_SCREEN_FRACTION = 0.9  # elements bigger than this share of the screen are panes
PALETTE = (
    (230, 25, 75), (60, 180, 75), (0, 130, 200),
    (245, 130, 48), (145, 30, 180), (0, 150, 150),
)  # fmt: skip


class ScreenError(RuntimeError):
    """Capturing or analysing the screen failed."""


@dataclass(frozen=True)
class Element:
    id: int
    name: str
    kind: str  # UI Automation control type, for example "Button"
    rect: tuple[int, int, int, int]  # left, top, right, bottom (pixels of Teto's screen)

    @property
    def center(self):
        left, top, right, bottom = self.rect
        return (left + right) // 2, (top + bottom) // 2


@dataclass
class Snapshot:
    image: Image.Image
    elements: list
    truncated: bool = False  # True if the UIA walk hit its time or node limit
    origin: tuple[int, int] = (0, 0)  # where Teto's screen sits on the Windows desktop

    @property
    def size(self):
        return self.image.size

    def element(self, element_id):
        for element in self.elements:
            if element.id == element_id:
                return element
        raise ScreenError(f"no element #{element_id} in this snapshot")

    def describe(self, limit=60):
        """Compact text list the model can pick from, for example: 12: Button 'Save'."""
        if not self.elements:
            return "(no elements found)"
        lines = [
            f"{e.id}: {e.kind} {(e.name[:50] or '(no name)')!r}"
            for e in self.elements[:limit]
        ]
        if len(self.elements) > limit:
            lines.append(f"... and {len(self.elements) - limit} more")
        return "\n".join(lines)

    def overlay(self):
        return draw_overlay(self.image, self.elements)


def pick_primary(monitors):
    """mss lists all screens combined first, then each screen. Primary sits at (0, 0)."""
    for monitor in monitors[1:]:
        if monitor["left"] == 0 and monitor["top"] == 0:
            return monitor
    raise ScreenError("no monitor at (0, 0); cannot find the primary screen")


def _open_mss():
    # mss 10 renamed mss.mss() to mss.MSS(); support both.
    return (getattr(mss, "MSS", None) or mss.mss)()


def clean_name(name):
    """One line, no invisible formatting characters (UIA names contain both)."""
    visible = "".join(ch for ch in name if unicodedata.category(ch) != "Cf")
    return " ".join(visible.split())


def grab(sct=None, area=None):
    """Screenshot of Teto's screen (or `area`) at native resolution (a PIL RGB image)."""
    if sct is None:
        if mss is None:
            raise ScreenError("mss is not installed (pip install mss)")
        with _open_mss() as owned:
            return grab(owned, area)
    if area is None:
        try:
            area = monitors.choose(sct.monitors)
        except monitors.MonitorError as exc:
            raise ScreenError(str(exc)) from exc
    shot = sct.grab(area.grab_box())
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def work_area():
    """Teto's screen now (monitors.current), as a ScreenError when the monitors cannot be read."""
    try:
        return monitors.current()
    except monitors.MonitorError as exc:
        raise ScreenError(str(exc)) from exc


def localize(raw, area):
    """UI Automation rows with their rectangles moved into the pixels of Teto's screen."""
    dx, dy = area.origin
    return [(name, kind, (left - dx, top - dy, right - dx, bottom - dy), enabled, visible)
            for name, kind, (left, top, right, bottom), enabled, visible in raw]  # fmt: skip


def _reading_order(items, row_height=12):
    """Sort (name, kind, rect) items into rows (top to bottom), then left to right."""
    rows = []
    row_top = None
    for item in sorted(items, key=lambda it: it[2][1]):
        top = item[2][1]
        if row_top is None or top - row_top > row_height:
            rows.append([])
            row_top = top
        rows[-1].append(item)
    return [item for row in rows for item in sorted(row, key=lambda it: it[2][0])]


def filter_elements(raw, size, max_elements=80):
    """Turn raw (name, kind, rect, enabled, visible) tuples into numbered Elements."""
    width, height = size
    seen = set()
    kept = []
    for name, kind, rect, enabled, visible in raw:
        left, top, right, bottom = rect
        if not (enabled and visible) or kind not in INTERACTIVE_KINDS:
            continue
        if right - left < MIN_SIDE or bottom - top < MIN_SIDE:
            continue
        center_x, center_y = (left + right) // 2, (top + bottom) // 2
        if not (0 <= center_x < width and 0 <= center_y < height):
            continue
        if (right - left) * (bottom - top) > MAX_SCREEN_FRACTION * width * height:
            continue
        key = (name, kind, rect)
        if key in seen:
            continue
        seen.add(key)
        clipped = (max(left, 0), max(top, 0), min(right, width), min(bottom, height))
        kept.append((clean_name(name), kind, clipped))
    return [
        Element(number, name, kind, rect)
        for number, (name, kind, rect) in enumerate(
            _reading_order(kept)[:max_elements], start=1
        )
    ]


def _font(size=16):
    try:
        return ImageFont.truetype("arial.ttf", size)
    except OSError:
        return ImageFont.load_default()


def draw_overlay(image, elements):
    """Copy of the image with a numbered, coloured box on every element."""
    canvas = image.copy()
    draw = ImageDraw.Draw(canvas)
    font = _font()
    for element in elements:
        color = PALETTE[element.id % len(PALETTE)]
        left, top, right, bottom = element.rect
        draw.rectangle((left, top, right - 1, bottom - 1), outline=color, width=2)
        label = str(element.id)
        box = draw.textbbox((0, 0), label, font=font)
        width, height = box[2] - box[0] + 6, box[3] - box[1] + 4
        draw.rectangle((left, top, left + width, top + height), fill=color)
        draw.text((left + 3, top + 1), label, fill=(255, 255, 255), font=font)
    return canvas


def to_jpeg_b64(image, max_side=1280, quality=85):
    """Base64 JPEG for the vision model, shrunk so its longest side is max_side."""
    scale = max_side / max(image.size)
    if scale < 1:
        new_size = (round(image.width * scale), round(image.height * scale))
        image = image.resize(new_size, Image.Resampling.LANCZOS)
    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@dataclass(frozen=True)
class Crop:
    image: Image.Image
    origin: tuple[int, int]  # top-left of the crop on the screen
    scale: float  # how much the crop was enlarged

    def to_screen(self, x, y):
        """Map a point on the (zoomed) crop back to screen pixels."""
        return round(self.origin[0] + x / self.scale), round(self.origin[1] + y / self.scale)


def crop_region(image, rect, pad=60, min_side=512, max_zoom=3):
    """Zoomed crop around rect, so a vision model sees small text and icons clearly."""
    left, top, right, bottom = rect
    box = (
        max(0, left - pad),
        max(0, top - pad),
        min(image.width, right + pad),
        min(image.height, bottom + pad),
    )
    if box[2] <= box[0] or box[3] <= box[1]:
        raise ScreenError("crop region is empty or outside the screen")
    piece = image.crop(box)
    scale = min(max_zoom, max(1.0, min_side / min(piece.size)))
    if scale > 1:
        new_size = (round(piece.width * scale), round(piece.height * scale))
        piece = piece.resize(new_size, Image.Resampling.LANCZOS)
    return Crop(piece, (box[0], box[1]), scale)


def diff_ratio(before, after, rect=None, threshold=24):
    """Fraction of pixels that changed between two screenshots (0.0 to 1.0).

    A cheap check for "did my action do anything?" before asking a model to look.
    """
    if before.size != after.size:
        raise ScreenError("screenshots must have the same size to compare")
    if rect is not None:
        before, after = before.crop(rect), after.crop(rect)
    small = (max(1, before.width // 4), max(1, before.height // 4))
    first = before.convert("L").resize(small)
    second = after.convert("L").resize(small)
    histogram = ImageChops.difference(first, second).histogram()
    return sum(histogram[threshold:]) / (small[0] * small[1])


def _foreground_hwnd():
    if sys.platform != "win32":
        return None
    return ctypes.windll.user32.GetForegroundWindow() or None


def _taskbar_hwnd():
    if sys.platform != "win32":
        return None
    return ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None) or None


def window_at(x, y, area=None):
    """Handle of the top-level window under a point of Teto's screen, or None (also off Windows)."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    x, y = (area or work_area()).to_global(x, y)

    user32 = ctypes.windll.user32
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return None
    return user32.GetAncestor(hwnd, 2) or hwnd  # 2 = GA_ROOT: the top-level window


_TASKBARS = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")
_DESKTOP = ("Progman", "WorkerW", *_TASKBARS)


def _user32():
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_uint]  # fmt: skip
    return user32


def window_rect(hwnd):
    """(left, top, right, bottom) of a window in Windows desktop pixels, or None."""
    if sys.platform != "win32" or not hwnd:
        return None
    from ctypes import wintypes

    rect = wintypes.RECT()
    if not _user32().GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def _class_name(hwnd):
    buffer = ctypes.create_unicode_buffer(256)
    _user32().GetClassNameW(hwnd, buffer, 256)
    return buffer.value


def _cloaked(hwnd):
    """True for windows Windows hides without telling (suspended Store apps, other virtual desktops)."""
    from ctypes import wintypes

    value = ctypes.c_int(0)
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(value), ctypes.sizeof(value))
    except OSError:
        return False
    return bool(value.value)


def is_own_title(title):
    """A title of Teto's own window (her control panel, config.OWN_WINDOW_TITLES: "Teto 2.0", "Teto 2.0 · LIVE")."""
    title = (title or "").lower()
    return any(own.lower() in title for own in config.OWN_WINDOW_TITLES)


def is_own_window(hwnd):
    """Teto's control panel (Dawid 2026-10-23: "she ignore her control panel"): a window of this very process, or
    one titled like it (the window runs in another process than a job)."""
    if sys.platform != "win32" or not hwnd:
        return False
    from ctypes import wintypes

    user32 = _user32()
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == os.getpid():
        return True
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return is_own_title(buffer.value)


def work_window(area=None):
    """The top window on Teto's screen (her "active window"), or None. Windows lists windows top first. Her own
    control panel is skipped."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    area = area or work_area()
    user32 = _user32()
    found = []

    def each(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or not user32.GetWindowTextLengthW(hwnd):
            return True
        if user32.GetWindowLongW(hwnd, -20) & 0x80 or _class_name(hwnd) in _DESKTOP or _cloaked(hwnd):
            return True  # -20 = GWL_EXSTYLE, 0x80 = WS_EX_TOOLWINDOW (floating toolbars, tray popups)
        if is_own_window(hwnd):
            return True  # her control panel is never her "active window", even on her screen
        rect = window_rect(hwnd)
        if rect and area.holds(rect):
            found.append(hwnd)
            return False  # the first one is the top one
        return True

    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each)
    user32.EnumWindows(callback, 0)
    return found[0] if found else None


def work_taskbar(area=None):
    """The taskbar on Teto's screen (Windows draws one per monitor when "show on all displays" is on), or None."""
    if sys.platform != "win32":
        return None
    area = area or work_area()
    user32 = _user32()
    for name in _TASKBARS:
        hwnd = None
        while True:
            hwnd = user32.FindWindowExW(None, hwnd, name, None)
            if not hwnd:
                break
            rect = window_rect(hwnd)
            if rect and area.holds(rect):
                return hwnd
    return None


def move_to_work_area(hwnd, area=None, maximize=True):
    """Put a window on Teto's screen (maximised). True when it is there now; a window already there is left alone."""
    if sys.platform != "win32" or not hwnd:
        return False
    area = area or work_area()
    rect = window_rect(hwnd)
    if rect is None:
        return False
    if area.holds(rect):
        return True
    user32 = _user32()
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE: a maximised window cannot be moved
    width = max(200, min(rect[2] - rect[0], area.width - 80))
    height = max(150, min(rect[3] - rect[1], area.height - 80))
    user32.SetWindowPos(hwnd, None, area.left + 40, area.top + 40, width, height, 0x0004 | 0x0010)  # no z-order, no focus
    if maximize:
        user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE: on the monitor it now sits on
    moved = window_rect(hwnd)
    return bool(moved and area.holds(moved))  # an administrator's window refuses to move: False


def place_named_windows(pattern, area=None):
    """Move every visible window whose title matches the regex to Teto's screen. Returns how many are there."""
    try:
        found = find_windows(pattern)
    except ScreenError:
        return 0
    return sum(move_to_work_area(handle, area) for handle, _ in found)


def foreground_title():
    """Title of the active window, or "" when there is none (or not on Windows)."""
    hwnd = _foreground_hwnd()
    if not hwnd:
        return ""
    length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    ctypes.windll.user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def collect_uia(hwnds, timeout=3.0, max_nodes=1500, stats=None):
    """Walk each window's UI Automation tree. Returns (raw tuples, truncated).

    stats (a dict, optional) is filled with what the walk saw: nodes read, errors skipped,
    the first error's text and how long it took. An empty result means little without it:
    "the window has no elements" and "every read failed" look the same otherwise.
    """
    if UIAElementInfo is None:
        raise ScreenError("pywinauto is not available (pip install pywinauto, Windows only)")
    raw = []
    visited = 0
    errors = 0
    first_error = ""
    truncated = False
    began = time.monotonic()
    deadline = began + timeout
    for hwnd in hwnds:
        queue = deque([UIAElementInfo(hwnd)])
        while queue:
            if visited >= max_nodes or time.monotonic() > deadline:
                truncated = True
                break
            info = queue.popleft()  # breadth first: shallow elements come first
            visited += 1
            try:
                rect = info.rectangle
                visible = bool(info.visible)
                raw.append((
                    info.name or "",
                    info.control_type or "",
                    (rect.left, rect.top, rect.right, rect.bottom),
                    bool(info.enabled),
                    visible,
                ))
                if visible:  # no point walking inside hidden containers
                    queue.extend(info.children())
            except (COMError, OSError, AttributeError) as exc:
                _log.debug("skipping UIA element: %s", exc)
                errors += 1
                first_error = first_error or f"{type(exc).__name__}: {exc}"[:120]
    if stats is not None:
        stats.update(
            nodes=visited,
            errors=errors,
            first_error=first_error,
            seconds=round(time.monotonic() - began, 1),
        )
    return raw, truncated


def dump_tree(hwnd, max_depth=6, max_lines=250, *, factory=None):
    """Text lines showing the raw UI tree under a window, hidden branches included.

    The normal walk skips what reports itself as not visible. If a browser reports its main
    pane that way, the walk sees only the window frame; this dump shows what is really there
    and marks the parts a normal walk would never enter.
    """
    factory = factory or UIAElementInfo
    if factory is None:
        raise ScreenError("pywinauto is not available (pip install pywinauto, Windows only)")
    lines = []
    hidden_below = 0  # nodes that sit under a not-visible parent (a normal walk misses them)
    stack = [(factory(hwnd), 0, False)]
    total = 0
    while stack:
        info, depth, under_hidden = stack.pop()
        total += 1
        try:
            visible = bool(info.visible)
            label = (
                f"{info.control_type or '?'} {clean_name(info.name or '')[:40]!r} "
                f"visible={visible} enabled={bool(info.enabled)}"
            )
            kids = info.children() if depth < max_depth else []
        except (COMError, OSError, AttributeError) as exc:
            visible, kids = True, []
            label = f"<unreadable: {type(exc).__name__}: {exc}>"
        if under_hidden:
            hidden_below += 1
        if len(lines) < max_lines:
            lines.append("  " * depth + label + ("  <-- children skipped by the normal walk" if kids and not visible else ""))
        stack.extend((kid, depth + 1, under_hidden or not visible) for kid in reversed(kids))
    lines.append(f"-- {total} nodes down to depth {max_depth}; {hidden_below} of them sit under a not-visible parent")
    if total > max_lines:
        lines.append(f"-- only the first {max_lines} lines are shown")
    return lines


def _top_level_windows():
    """(handle, title) of every visible, titled top-level window."""
    if UIAElementInfo is None:
        raise ScreenError("pywinauto is not available (pip install pywinauto, Windows only)")
    windows = []
    for info in UIAElementInfo().children():
        try:
            title = info.name or ""
            if title and info.visible and info.handle:
                windows.append((info.handle, title))
        except (COMError, OSError, AttributeError) as exc:
            _log.debug("skipping window: %s", exc)
    return windows


def list_windows():
    return [title for _, title in _top_level_windows()]


def find_windows(pattern, limit=5):
    """(handle, title) of visible windows whose title matches the regex (any case)."""
    try:
        wanted = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise ScreenError(f"bad title pattern {pattern!r}: {exc}") from exc
    return [(h, t) for h, t in _top_level_windows() if wanted.search(t)][:limit]


def snapshot(max_elements=300, use_uia=True, timeout=3.0, hwnds=None, max_nodes=1500, stats=None):
    """Screenshot of Teto's screen plus numbered elements (in that screen's pixels).

    By default reads the top window on her screen and the taskbar there; pass hwnds to read specific
    windows instead (UI Automation does not need them to be in front). Parts of a window that hang over
    onto another monitor are left out.
    """
    area = work_area()
    image = grab(area=area)
    if not use_uia:
        return Snapshot(image, [], origin=area.origin)
    if hwnds is None:
        hwnds = [h for h in (work_window(area), work_taskbar(area)) if h]
    raw, truncated = collect_uia(hwnds, timeout=timeout, max_nodes=max_nodes, stats=stats)
    return Snapshot(image, filter_elements(localize(raw, area), image.size, max_elements), truncated, area.origin)


def _build_parser():
    parser = argparse.ArgumentParser(description="Look at Teto's screen (config.WORK_SCREEN).")
    parser.add_argument("--no-uia", action="store_true", help="screenshot only")
    parser.add_argument("--title", help="read the window whose title matches this regex")
    parser.add_argument("--list", action="store_true", help="list visible window titles")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds to wait first")
    parser.add_argument(
        "--watch", type=float, default=0.0, metavar="SECONDS",
        help="with --title: read the window again and again for this long and print node counts",
    )  # fmt: skip
    parser.add_argument("--every", type=float, default=2.0, help="seconds between --watch reads")
    parser.add_argument("--dump", action="store_true", help="with --title: print the raw UI tree")
    parser.add_argument("--depth", type=int, default=6, help="how deep --dump goes")
    return parser


def watch(
    pattern, seconds, every, *, out=print, sleep=time.sleep, clock=time.monotonic, foreground=None
):
    """Read a window repeatedly and print how many UI nodes each read saw.

    Tells "this window never exposes its elements" (the count stays tiny) from "it wakes up
    after being asked" (the count grows). Chromium browsers can hide their page and toolbars
    from Windows until accessibility is switched on.
    """
    foreground = foreground or foreground_title
    began = clock()
    out(f"Reading windows matching {pattern!r} every {every:g}s for {seconds:g}s. Leave them alone.")
    while True:
        elapsed = clock() - began
        found = find_windows(pattern)
        if found:
            stats = {}
            snap = snapshot(hwnds=[handle for handle, _ in found], stats=stats)
            out(
                f"t={elapsed:4.1f}s  {found[0][1]!r}: {stats['nodes']} nodes, "
                f"{stats['errors']} errors, {len(snap.elements)} elements   [in front: {foreground()!r}]"
            )
        else:
            out(f"t={elapsed:4.1f}s  no window matches {pattern!r}")
        if elapsed >= seconds:
            return
        sleep(every)


def _main(argv):
    args = _build_parser().parse_args(argv)
    if args.delay > 0:
        time.sleep(args.delay)
    started = time.perf_counter()
    try:
        if args.list:
            print("\n".join(list_windows()))
            return 0
        if args.dump:
            if not args.title:
                print("[error] --dump needs --title, for example --title opera")
                return 1
            found = find_windows(args.title)
            if not found:
                print(f"[error] no visible window matches {args.title!r}; try --list")
                return 1
            print("Window:", found[0][1])
            print("\n".join(dump_tree(found[0][0], max_depth=args.depth)))
            return 0
        if args.watch:
            if not args.title:
                print("[error] --watch needs --title, for example --title opera")
                return 1
            watch(args.title, args.watch, args.every)
            return 0
        hwnds = None
        if args.title:
            found = find_windows(args.title)
            if not found:
                print(f"[error] no visible window matches {args.title!r}; try --list")
                return 1
            print("Window:", " | ".join(title for _, title in found))
            hwnds = [handle for handle, _ in found]
        stats = {}
        snap = snapshot(use_uia=not args.no_uia, hwnds=hwnds, stats=stats)
    except ScreenError as exc:
        print(f"[error] {exc}")
        return 1
    note = " (UIA walk hit its limit)" if snap.truncated else ""
    width, height = snap.size
    print(f"Screen: {width}x{height}, {len(snap.elements)} elements, "
          f"{time.perf_counter() - started:.1f}s{note}")
    if stats:
        print(
            f"UIA walk: {stats['nodes']} nodes read, {stats['errors']} errors, {stats['seconds']}s"
            + (f" (first error: {stats['first_error']})" if stats["errors"] else "")
        )
    print(snap.describe())
    snap.overlay().save("overlay.png")
    print("Saved overlay.png")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
