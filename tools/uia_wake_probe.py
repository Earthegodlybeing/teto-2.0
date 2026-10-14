"""uia_wake_probe.py - does Opera show its content once a program is "listening" like a screen reader?

Chromium browsers can hide their pages and toolbars from Windows UI Automation until an
assistive program has registered for UI Automation events. This probe registers a few do-nothing
listeners, then reads the browser window every 2 seconds and prints how many UI nodes it sees.

Run (Windows, Opera open on any page):  python tools\\uia_wake_probe.py opera
Read the result: the node count at t=0 is "before"; if it jumps later, listening is the key.
"""
import sys
import time
from pathlib import Path
from typing import ClassVar

TREE_SCOPE_SUBTREE = 7
WINDOW_OPENED = 20016  # UIA_Window_WindowOpenedEventId


def _register(iuia, uia_dll, hwnd):
    """Register the listeners. Returns (handlers to keep alive, list of what worked)."""
    import comtypes

    class Focus(comtypes.COMObject):
        _com_interfaces_: ClassVar[list] = [uia_dll.IUIAutomationFocusChangedEventHandler]

        def HandleFocusChangedEvent(self, sender):
            return 0

    class Automation(comtypes.COMObject):
        _com_interfaces_: ClassVar[list] = [uia_dll.IUIAutomationEventHandler]

        def HandleAutomationEvent(self, sender, event_id):
            return 0

    class Structure(comtypes.COMObject):
        _com_interfaces_: ClassVar[list] = [uia_dll.IUIAutomationStructureChangedEventHandler]

        def HandleStructureChangedEvent(self, sender, change_type, runtime_id):
            return 0

    errors = (OSError, AttributeError, TypeError, comtypes.COMError)
    keep, worked = [], []
    root = iuia.GetRootElement()
    window = iuia.ElementFromHandle(hwnd)
    attempts = [
        ("focus changed", lambda h: iuia.AddFocusChangedEventHandler(None, h), Focus),
        ("window opened (desktop)",
         lambda h: iuia.AddAutomationEventHandler(WINDOW_OPENED, root, TREE_SCOPE_SUBTREE, None, h),
         Automation),
        ("structure changed (browser window)",
         lambda h: iuia.AddStructureChangedEventHandler(window, TREE_SCOPE_SUBTREE, None, h),
         Structure),
    ]  # fmt: skip
    for label, register, make in attempts:
        handler = make()
        try:
            register(handler)
        except errors as exc:
            print(f"  could not register '{label}': {type(exc).__name__}: {exc}")
            continue
        keep.append(handler)  # COM drops a listener when its object is garbage collected
        worked.append(label)
    return keep, worked


def main(argv):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import comtypes.client
    from pywinauto.uia_defines import IUIA

    import screen

    pattern = argv[0] if argv else "opera"
    seconds = float(argv[1]) if len(argv) > 1 else 20.0
    found = screen.find_windows(pattern)
    if not found:
        print(f"[error] no visible window matches {pattern!r}")
        return 1
    hwnd, title = found[0]

    def read(label):
        stats = {}
        snap = screen.snapshot(hwnds=[hwnd], stats=stats)
        print(f"{label:>8}  {title!r}: {stats['nodes']} nodes, {len(snap.elements)} elements")
        return stats["nodes"]

    before = read("before")
    ui = IUIA()
    keep, worked = _register(ui.iuia, ui.UIA_dll, hwnd)
    print(f"registered: {', '.join(worked) or 'nothing'}")
    if not worked:
        return 1
    began = time.monotonic()
    best = before
    while time.monotonic() - began < seconds:
        comtypes.client.PumpEvents(2.0)  # lets Windows deliver the events we asked for
        best = max(best, read(f"t={time.monotonic() - began:4.1f}s"))
    del keep
    print("RESULT:", "woke up (listening matters)" if best > max(before * 3, 40) else "no change")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
