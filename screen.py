"""screen.py - sees the primary monitor: screenshot, UI Automation elements, overlays.

Order of preference for finding something to click:
  1. UI Automation: exact names and rectangles, nothing to guess.
  2. A vision model that is shown the numbered overlay and picks a NUMBER, never raw
     coordinates. Crops (crop_region) give it a zoomed view of one area.
Only the primary monitor is used. Windows always places it at (0, 0).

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
import re
import sys
import time
import unicodedata
import warnings
from collections import deque
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFont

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
    rect: tuple[int, int, int, int]  # left, top, right, bottom (primary-screen pixels)

    @property
    def center(self):
        left, top, right, bottom = self.rect
        return (left + right) // 2, (top + bottom) // 2


@dataclass
class Snapshot:
    image: Image.Image
    elements: list
    truncated: bool = False  # True if the UIA walk hit its time or node limit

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


def grab(sct=None):
    """Screenshot of the primary monitor at native resolution (a PIL RGB image)."""
    if sct is None:
        if mss is None:
            raise ScreenError("mss is not installed (pip install mss)")
        with _open_mss() as owned:
            return grab(owned)
    shot = sct.grab(pick_primary(sct.monitors))
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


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


def window_at(x, y):
    """Handle of the top-level window under a screen point, or None (also off Windows)."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return None
    return user32.GetAncestor(hwnd, 2) or hwnd  # 2 = GA_ROOT: the top-level window


def foreground_title():
    """Title of the active window, or "" when there is none (or not on Windows)."""
    hwnd = _foreground_hwnd()
    if not hwnd:
        return ""
    length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    ctypes.windll.user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def collect_uia(hwnds, timeout=3.0, max_nodes=1500):
    """Walk each window's UI Automation tree. Returns (raw tuples, truncated)."""
    if UIAElementInfo is None:
        raise ScreenError("pywinauto is not available (pip install pywinauto, Windows only)")
    raw = []
    visited = 0
    truncated = False
    deadline = time.monotonic() + timeout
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
    return raw, truncated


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


def snapshot(max_elements=300, use_uia=True, timeout=3.0, hwnds=None):
    """Screenshot plus numbered elements.

    By default reads the active window and the taskbar; pass hwnds to read specific
    windows instead (UI Automation does not need them to be in front).
    """
    image = grab()
    if not use_uia:
        return Snapshot(image, [])
    if hwnds is None:
        hwnds = [h for h in (_foreground_hwnd(), _taskbar_hwnd()) if h]
    raw, truncated = collect_uia(hwnds, timeout=timeout)
    return Snapshot(image, filter_elements(raw, image.size, max_elements), truncated)


def _build_parser():
    parser = argparse.ArgumentParser(description="Look at the primary screen.")
    parser.add_argument("--no-uia", action="store_true", help="screenshot only")
    parser.add_argument("--title", help="read the window whose title matches this regex")
    parser.add_argument("--list", action="store_true", help="list visible window titles")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds to wait first")
    return parser


def _main(argv):
    args = _build_parser().parse_args(argv)
    if args.delay > 0:
        time.sleep(args.delay)
    started = time.perf_counter()
    try:
        if args.list:
            print("\n".join(list_windows()))
            return 0
        hwnds = None
        if args.title:
            found = find_windows(args.title)
            if not found:
                print(f"[error] no visible window matches {args.title!r}; try --list")
                return 1
            print("Window:", " | ".join(title for _, title in found))
            hwnds = [handle for handle, _ in found]
        snap = snapshot(use_uia=not args.no_uia, hwnds=hwnds)
    except ScreenError as exc:
        print(f"[error] {exc}")
        return 1
    note = " (UIA walk hit its limit)" if snap.truncated else ""
    width, height = snap.size
    print(f"Screen: {width}x{height}, {len(snap.elements)} elements, "
          f"{time.perf_counter() - started:.1f}s{note}")
    print(snap.describe())
    snap.overlay().save("overlay.png")
    print("Saved overlay.png")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
