"""web.py - act on a web page through the debugging port: click, type, press keys, go to, scroll.

Everything is sent to the page itself (cdp.Session), so the real mouse and keyboard are never
touched and your other windows keep working. Coordinates are CSS pixels in the page's viewport,
the same ones webpage.read_page reports. Functions take an open cdp.Session.

Keys: only what makes sense INSIDE a page (Enter, Tab, arrows, Ctrl+A, Alt+Left/Right for history).
Keys that act on the browser window (Ctrl+T, Ctrl+L, Alt+Tab...) are refused with an explanation:
use go_to() instead of typing an address.
"""
import time
from urllib.parse import urlsplit

import cdp
import config


class UnsupportedKey(ValueError):
    """The key acts on the browser window, not on the page."""


# key name -> (key, code, windows virtual key code, text that the key types)
_KEYS = {
    "enter": ("Enter", "Enter", 13, "\r"),
    "tab": ("Tab", "Tab", 9, ""),
    "esc": ("Escape", "Escape", 27, ""),
    "backspace": ("Backspace", "Backspace", 8, ""),
    "space": (" ", "Space", 32, " "),
    "up": ("ArrowUp", "ArrowUp", 38, ""),
    "down": ("ArrowDown", "ArrowDown", 40, ""),
    "left": ("ArrowLeft", "ArrowLeft", 37, ""),
    "right": ("ArrowRight", "ArrowRight", 39, ""),
    "pageup": ("PageUp", "PageUp", 33, ""),
    "pagedown": ("PageDown", "PageDown", 34, ""),
    "home": ("Home", "Home", 36, ""),
    "end": ("End", "End", 35, ""),
}
SCROLL_PIXELS = 100  # one "notch" of the scroll wheel
_CTRL = 2  # CDP modifier bit
_NOT_ON_PAGES = (
    "{key} acts on the browser window, not on the page, so I can't press it here. "
    "To open an address use 'go to <site>'."
)

_FOCUSED_JS = r"""(() => {
  let e = document.activeElement;
  while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement;
  if (!e || e === document.body || e === document.documentElement) return null;
  const tag = e.tagName.toLowerCase();
  const type = (e.type || '').toLowerCase();
  const plain = ['button', 'submit', 'reset', 'image', 'checkbox', 'radio', 'file', 'range', 'color'];
  const editable = tag === 'textarea' || (tag === 'input' && !plain.includes(type)) ||
    e.isContentEditable === true;
  return {tag: tag, type: type, editable: editable,
          label: e.getAttribute('aria-label') || e.placeholder || e.name || ''};
})()"""


def check_key(keys):
    """Raise UnsupportedKey unless this key (or combination) can be pressed on a page."""
    combo = "+".join(keys)
    if combo in ("alt+left", "alt+right", "ctrl+a") or (len(keys) == 1 and keys[0] in _KEYS):
        return
    raise UnsupportedKey(_NOT_ON_PAGES.format(key=combo))


def prepare(session):
    """Make the page behave as if its window were in front, so focus and typing work."""
    try:
        session.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
    except cdp.CDPError:
        pass  # older browsers: clicking and typing usually still work


def wait_loaded(session, timeout=None):
    """Wait until the page says it has finished loading. Returns False on timeout."""
    limit = config.BROWSER_LOAD_TIMEOUT if timeout is None else timeout
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        try:
            if session.evaluate("document.readyState") == "complete":
                return True
        except cdp.CDPError:
            pass  # the page is being replaced right now
        time.sleep(0.15)
    return False


def page_id(session):
    """Identifies the current document: it changes whenever a new page replaces it."""
    try:
        return session.evaluate("performance.timeOrigin")
    except cdp.CDPError:
        return None  # the page is being replaced right now


def wait_after_action(session, before, timeout=None, grace=None):
    """After a click or key press: if it started loading a NEW page, wait until that has loaded.

    `before` is page_id() taken just before the action. A page that still reports "complete" may
    be the old one, so "loaded" alone is not enough. Pages that change without loading a new
    document (single-page sites) are not waited for; the caller looks again anyway.
    Returns True if a new page was seen.
    """
    limit = config.BROWSER_SETTLE_TIMEOUT if timeout is None else timeout
    wait = config.BROWSER_NAV_GRACE if grace is None else grace
    began = time.monotonic()
    while time.monotonic() - began < limit:
        try:
            replaced = session.evaluate("performance.timeOrigin") != before
        except cdp.CDPError:
            replaced = True  # the old page is gone and the new one is not ready yet
        if replaced:
            wait_loaded(session, max(0.2, limit - (time.monotonic() - began)))
            return True
        if time.monotonic() - began > wait:
            return False
        time.sleep(0.05)
    return False


def go_to(session, url, timeout=None):
    """Open an address in this tab. Raises CDPError if the address cannot be loaded."""
    result = session.call("Page.navigate", {"url": url})
    error = result.get("errorText")
    if error == "net::ERR_ABORTED" and _landed_on_same_site(session, url, timeout):
        return  # a redirect (instagram.com -> www.instagram.com) replaced the navigation: it worked
    if error:
        raise cdp.CDPError(f"could not load {url}: {error}")
    wait_loaded(session, timeout)


def _site(address):
    host = (urlsplit(str(address or "")).hostname or "").lower()
    return host.removeprefix("www.")


def _landed_on_same_site(session, url, timeout=None):
    """After an aborted navigation: did the tab still end up on the site that was asked for?

    Asked again until the time is up, not once: right after the abort the OLD page (a fresh Opera
    tab's start page, measured 2026-10-14) can still be in front and report "complete" while the
    redirect target is on its way (en.wikipedia.org -> en.wikipedia.org/wiki/Main_Page).
    """
    if not _site(url):
        return False
    limit = config.BROWSER_LOAD_TIMEOUT if timeout is None else timeout
    deadline = time.monotonic() + limit
    while True:
        wait_loaded(session, max(0.1, deadline - time.monotonic()))
        try:
            if _site(session.evaluate("location.href")) == _site(url):
                return True
        except cdp.CDPError:
            pass  # the page is being replaced right now
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


def zoom_factor(session):
    """How much the browser's own zoom (Ctrl +/-) magnifies the page: 1.0 at 100 %.

    Mouse positions sent through the debug port are in device-independent pixels, while the page
    (and read_page) works in CSS pixels; they differ by exactly this factor. Window size does not
    matter here: the page is always measured fresh, only zoom changes the scale.
    """
    try:
        metrics = session.call("Page.getLayoutMetrics")
        factor = metrics["layoutViewport"]["clientWidth"] / metrics["cssLayoutViewport"]["clientWidth"]
    except (cdp.CDPError, KeyError, TypeError, ZeroDivisionError):
        return 1.0
    return factor if 0.25 <= factor <= 5 else 1.0


def _device_point(session, x, y):
    """CSS pixel position -> the position the browser expects (differs only when zoomed)."""
    factor = zoom_factor(session)
    return round(x * factor), round(y * factor)


def click(session, x, y, *, button="left", double=False, lap=None):
    """A real mouse click at a viewport position (CSS pixels), delivered to the page.

    lap, if given, is called with "zoom", "move", "press" and "release" after each part, so a
    caller with a stopwatch can see which part was slow (a busy page answers input late).
    """
    lap = lap or (lambda name: None)
    bit = 2 if button == "right" else 1
    x, y = _device_point(session, x, y)
    lap("zoom")
    point = {"x": x, "y": y, "button": button}
    session.call("Input.dispatchMouseEvent", {**point, "type": "mouseMoved", "buttons": 0})
    lap("move")
    for count in (1, 2) if double else (1,):
        session.call(
            "Input.dispatchMouseEvent",
            {**point, "type": "mousePressed", "buttons": bit, "clickCount": count},
        )
        lap("press")
        session.call(
            "Input.dispatchMouseEvent",
            {**point, "type": "mouseReleased", "buttons": 0, "clickCount": count},
        )
        lap("release")


def focused_field(session):
    """What has keyboard focus: None, or {"editable": bool, "type": ..., "label": ...}."""
    return session.evaluate(_FOCUSED_JS)


_FOCUS_AT_JS = r"""((x, y) => {
  const SEL = 'textarea, input:not([type="hidden"]), [contenteditable=""], [contenteditable="true"], ' +
    '[role="textbox"], [role="searchbox"]';
  const hit = document.elementFromPoint(x, y);
  if (!hit) return false;
  const under = b => { const r = b.getBoundingClientRect(); return x >= r.left && x < r.right && y >= r.top && y < r.bottom; };
  const box = hit.closest(SEL) ||
    (hit.parentElement && [...hit.parentElement.querySelectorAll(SEL)].find(under));  // drawn over it
  if (!box) return false;
  box.focus();
  return box === document.activeElement || box.contains(document.activeElement);
})(%(x)d, %(y)d)"""


def focus_editable_at(session, x, y):
    """Give focus to the text box at (or right next to) a viewport point. True when it has it.

    A click can land on a placeholder drawn over the real text box ("Message...") and leave the
    focus nowhere; this is the second try. It never clicks, so it cannot press anything.
    """
    return bool(session.evaluate(_FOCUS_AT_JS % {"x": round(x), "y": round(y)}))


_SELECT_ALL_JS = r"""(() => {
  let e = document.activeElement;
  while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement;
  if (!e) return false;
  if (e.tagName === 'INPUT' || e.tagName === 'TEXTAREA') { e.select(); return true; }
  if (e.isContentEditable) { document.execCommand('selectAll'); return true; }
  return false;
})()"""


def select_all_in_field(session):
    """Select the text in the focused box, so the next insert_text replaces it. False if no box."""
    try:
        return bool(session.evaluate(_SELECT_ALL_JS))
    except cdp.CDPError:
        return False


def insert_text(session, text):
    """Insert text into the focused field without synthesizing key presses; newline characters stay in the text."""
    session.call("Input.insertText", {"text": text})


def press(session, keys):
    """Press a key or a supported combination (a tuple like ("enter",) or ("ctrl", "a")).

    Returns True when it was pressed; False only for Alt+Left/Right with no page to go to.
    """
    check_key(keys)
    combo = "+".join(keys)
    if combo in ("alt+left", "alt+right"):
        return _history(session, -1 if combo == "alt+left" else 1)
    if combo == "ctrl+a":
        _key(session, "a", "KeyA", 65, "", _CTRL, commands=["selectAll"])
        return True
    _key(session, *_KEYS[keys[0]])
    return True


def _key(session, key, code, virtual, text, modifiers=0, commands=None):
    down = {
        "type": "keyDown" if text else "rawKeyDown",
        "key": key,
        "code": code,
        "windowsVirtualKeyCode": virtual,
        "nativeVirtualKeyCode": virtual,
        "modifiers": modifiers,
    }
    if text:
        down["text"] = text
    if commands:
        down["commands"] = commands
    session.call("Input.dispatchKeyEvent", down)
    session.call(
        "Input.dispatchKeyEvent",
        {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": virtual,
         "nativeVirtualKeyCode": virtual, "modifiers": modifiers},
    )  # fmt: skip


def _history(session, step):
    """Back (-1) or forward (+1) one page. Returns False when there is nowhere to go."""
    history = session.call("Page.getNavigationHistory")
    index = history["currentIndex"] + step
    if not 0 <= index < len(history["entries"]):
        return False
    session.call("Page.navigateToHistoryEntry", {"entryId": history["entries"][index]["id"]})
    wait_loaded(session)
    return True


def scroll(session, amount, x=None, y=None):
    """Scroll like a mouse wheel at the middle of the page (or x, y). Positive = up, negative = down."""
    if x is None or y is None:
        width, height = session.evaluate("[window.innerWidth, window.innerHeight]")
        x, y = width // 2, height // 2
    x, y = _device_point(session, x, y)
    session.call(
        "Input.dispatchMouseEvent",
        {"type": "mouseWheel", "x": x, "y": y, "deltaX": 0,
         "deltaY": -int(amount) * SCROLL_PIXELS},
    )  # fmt: skip
