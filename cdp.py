"""cdp.py - talk to a Chromium-based browser (Opera, Chrome, Edge...) through its debugging port.

stdlib only. The browser must be started with --remote-debugging-port and its own
--user-data-dir (see tools/make_teto_browser_shortcut.ps1); since Chrome 136 the port is ignored
for the default profile folder. The port listens on 127.0.0.1 only, but ANY program on this PC
can use it to control that browser, which is why Teto gets a separate profile with no personal
logins instead of your everyday one.

    Browser(port).tabs()            list the open tabs
    Browser(port).open(tab)         a Session on one tab: session.call("Page.navigate", {...})
    session.evaluate("document.title")

Manual test:  python cdp.py        (prints the browser version, tabs and the first tab's title)
"""
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

import config

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # fixed by the WebSocket standard (RFC 6455)
_MAX_MESSAGE = 64 * 1024 * 1024
HOST = "127.0.0.1"
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy


class CDPError(RuntimeError):
    """The browser could not be reached or answered with an error."""


class CDPTimeout(CDPError):
    """The browser did not answer in time. The connection may be out of step: open a new one."""


class WebSocket:
    """A minimal client for ws://host:port/path: text messages only."""

    def __init__(self, url, timeout=None):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "ws" or not parts.hostname:
            raise CDPError(f"not a ws:// address: {url}")
        self.timeout = config.BROWSER_TIMEOUT if timeout is None else timeout
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        try:
            self._sock = socket.create_connection((parts.hostname, parts.port or 80), self.timeout)
        except OSError as exc:
            raise CDPError(f"cannot connect to {url}: {exc}") from exc
        try:
            self._handshake(parts.hostname, parts.port or 80, path)
        except BaseException:  # a refused or broken handshake must not leave the socket open
            self._sock.close()
            raise

    def _handshake(self, host, port, path):
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(request.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self._sock.recv(1)  # byte by byte: never read into the first frame
            if not chunk:
                raise CDPError("the browser closed the connection during the handshake")
            head += chunk
            if len(head) > 16384:
                raise CDPError("the browser's handshake answer was too long")
        lines = head.decode("latin-1").split("\r\n")
        if " 101 " not in lines[0] + " ":
            raise CDPError(f"the browser refused the connection: {lines[0]}")
        accept = base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode()
        headers = {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:])}
        if headers.get("sec-websocket-accept") != accept:
            raise CDPError("the browser's handshake answer was wrong")

    def _read_exact(self, count):
        data = b""
        while len(data) < count:
            try:
                chunk = self._sock.recv(count - len(data))
            except TimeoutError as exc:
                raise CDPTimeout("the browser did not answer in time") from exc
            except OSError as exc:
                raise CDPError(f"connection lost: {exc}") from exc
            if not chunk:
                raise CDPError("the browser closed the connection")
            data += chunk
        return data

    def _send_frame(self, opcode, payload):
        header = bytearray([0x80 | opcode])
        size = len(payload)
        if size < 126:
            header.append(0x80 | size)
        elif size < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", size)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", size)
        mask = os.urandom(4)  # a client must mask what it sends
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        try:
            self._sock.sendall(bytes(header) + mask + masked)
        except OSError as exc:
            raise CDPError(f"connection lost: {exc}") from exc

    def send(self, text):
        self._send_frame(0x1, text.encode("utf-8"))

    def recv(self, timeout=None):
        """The next text message. Answers pings, raises CDPError when the browser hangs up."""
        self._sock.settimeout(self.timeout if timeout is None else timeout)
        parts = []
        while True:
            first, second = self._read_exact(2)
            fin, opcode, size = first & 0x80, first & 0x0F, second & 0x7F
            if size == 126:
                size = struct.unpack(">H", self._read_exact(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._read_exact(8))[0]
            if size > _MAX_MESSAGE:
                raise CDPError("the browser sent a message that is too large")
            mask = self._read_exact(4) if second & 0x80 else b""
            payload = self._read_exact(size)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise CDPError("the browser closed the connection")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            parts.append(payload)
            if fin:
                return b"".join(parts).decode("utf-8", errors="replace")

    def close(self):
        try:
            self._sock.close()
        except OSError:
            pass


class Session:
    """One tab's DevTools connection. call() sends a command and waits for ITS answer."""

    def __init__(self, ws_url, *, timeout=None, connect=WebSocket):
        self.timeout = config.BROWSER_TIMEOUT if timeout is None else timeout
        self._ws = connect(ws_url, self.timeout)
        self._next = 0
        self.events = deque(maxlen=200)  # things the page announced while we waited

    def call(self, method, params=None, timeout=None):
        self._next += 1
        number = self._next
        self._ws.send(json.dumps({"id": number, "method": method, "params": params or {}}))
        wait = self.timeout if timeout is None else timeout
        deadline = time.monotonic() + wait
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise CDPError(f"{method}: no answer within {wait:g} s")
            try:
                message = json.loads(self._ws.recv(left))
            except CDPTimeout as exc:
                raise CDPTimeout(f"{method}: no answer within {wait:g} s") from exc
            except json.JSONDecodeError as exc:
                raise CDPError(f"{method}: the browser sent something that is not JSON") from exc
            if message.get("id") != number:
                self.events.append(message)  # an event, or an answer we no longer wait for
                continue
            if "error" in message:
                raise CDPError(f"{method}: {message['error'].get('message', message['error'])}")
            return message.get("result", {})

    def evaluate(self, expression, timeout=None):
        """Run JavaScript in the page and return its value (JSON-able things only)."""
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
            timeout,
        )
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            text = details.get("exception", {}).get("description") or details.get("text", "error")
            raise CDPError(f"the page script failed: {text}")
        return result.get("result", {}).get("value")

    def close(self):
        self._ws.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()


def _http(port, path, method="GET", timeout=3.0, host=HOST):
    url = f"http://{host}:{port}{path}"
    request = urllib.request.Request(url, method=method)
    try:
        with _NO_PROXY.open(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        with exc:
            raise CDPError(f"{method} {path}: HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CDPError(
            f"Cannot reach the Teto browser on {host}:{port}. Start it from its desktop shortcut "
            "(tools/make_teto_browser_shortcut.ps1 creates it) and try again."
        ) from exc
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return body  # some endpoints (activate, close) answer with plain text


class Browser:
    def __init__(self, port=None, *, host=HOST, http=_http, connect=WebSocket):
        self.port = config.BROWSER_PORT if port is None else port
        self.host = host
        self._http = http
        self._connect = connect

    def version(self):
        return self._http(self.port, "/json/version", host=self.host)

    def is_up(self):
        try:
            self.version()
        except CDPError:
            return False
        return True

    def tabs(self):
        """Open page tabs (not extensions, DevTools or background pages)."""
        listing = self._http(self.port, "/json/list", host=self.host)
        return [
            tab
            for tab in listing
            if tab.get("type") == "page"
            and not tab.get("url", "").startswith(("devtools://", "chrome-extension://"))
            and tab.get("webSocketDebuggerUrl")
        ]

    def new_tab(self, url="about:blank"):
        return self._http(
            self.port, "/json/new?" + urllib.parse.quote(url, safe=":/?&=#%"), "PUT", host=self.host
        )

    def activate(self, tab):
        self._http(self.port, f"/json/activate/{tab['id']}", host=self.host)

    def close_tab(self, tab):
        self._http(self.port, f"/json/close/{tab['id']}", host=self.host)

    def open(self, tab):
        return Session(tab["webSocketDebuggerUrl"], connect=self._connect)

    def _with_window(self, tabs):
        """The tabs that sit in a browser window. Opera also lists pages that have none (its sidebar messengers, pages
        kept in the background): asking for their window fails ("Browser window not found"), and they are not what the
        person sees, so they must never count as "the front tab". When nothing can be asked, every tab stays."""
        try:
            url = self.version().get("webSocketDebuggerUrl")
        except CDPError:
            return tabs
        if not url:
            return tabs
        found = []
        try:
            with Session(url, connect=self._connect) as session:
                for tab in tabs:
                    try:
                        session.call("Browser.getWindowForTarget", {"targetId": tab["id"]})
                    except CDPError:
                        continue
                    found.append(tab)
        except (CDPError, OSError):
            return tabs
        return found or tabs

    def active_tab(self, limit=12):
        """The tab the person would see: the first one in a window whose page is visible (else the first)."""
        tabs = self._with_window(self.tabs())
        for tab in tabs[:limit]:
            try:
                with self.open(tab) as session:
                    if session.evaluate("document.visibilityState") == "visible":
                        return tab
            except CDPError:
                continue
        if not tabs:
            raise CDPError("The Teto browser has no open tab.")
        return tabs[0]

    def tab_report(self, limit=12):
        """One line per tab the browser lists: its title, address, whether it sits in a window and whether it is
        visible. For error messages ("the front tab is not discord.com": which tabs did Teto see?)."""
        tabs = self.tabs()
        windowed = {tab["id"] for tab in self._with_window(tabs)}
        lines = []
        for tab in tabs[:limit]:
            try:
                with self.open(tab) as session:
                    state = session.evaluate("document.visibilityState")
            except CDPError:
                state = "?"
            window = "window" if tab["id"] in windowed else "NO window"
            lines.append(f"{tab.get('title', '')[:40]!r} {tab.get('url', '')[:70]} [{window}, {state}]")
        return lines

    def place_window(self, area, tab=None):
        """Put the browser window on Teto's screen (a monitors.Area), maximised, through the browser's own
        DevTools commands (Browser.getWindowForTarget / setWindowBounds; no clicks). Returns True when it was moved,
        False when it already was there. Raises CDPError when the browser cannot do it."""
        candidates = [tab] if tab is not None else self.tabs()
        if not candidates:
            raise CDPError("The Teto browser has no open tab.")
        url = self.version().get("webSocketDebuggerUrl")
        if not url:
            raise CDPError("the browser did not say where its own DevTools connection is")
        with Session(url, connect=self._connect) as session:
            for candidate in candidates:  # pages without a window (Opera's sidebar messengers) are skipped
                try:
                    got = session.call("Browser.getWindowForTarget", {"targetId": candidate["id"]})
                    break
                except CDPError:
                    if candidate is candidates[-1]:
                        raise
            window, bounds = got.get("windowId"), got.get("bounds", {})
            if window is None:
                raise CDPError("the browser did not say which window the tab is in")
            if bounds.get("windowState") == "minimized":
                bounds = {}  # where a minimised window sits says nothing
            middle = (bounds.get("left", 0) + bounds.get("width", 0) // 2, bounds.get("top", 0) + bounds.get("height", 0) // 2)
            if bounds and area.contains(*middle):
                return False
            if bounds.get("windowState", "normal") != "normal":
                session.call("Browser.setWindowBounds", {"windowId": window, "bounds": {"windowState": "normal"}})
            session.call("Browser.setWindowBounds", {"windowId": window, "bounds": {
                "left": area.left + 40, "top": area.top + 40, "width": max(400, area.width - 80),
                "height": max(300, area.height - 80)}})  # fmt: skip
            session.call("Browser.setWindowBounds", {"windowId": window, "bounds": {"windowState": "maximized"}})
        return True


def _main(argv):
    port = int(argv[0]) if argv else None
    browser = Browser(port)
    try:
        version = browser.version()
        print("Browser:", version.get("Browser", "?"))
        tabs = browser.tabs()
        for number, tab in enumerate(tabs, 1):
            print(f"{number}. {tab.get('title', '')[:60]!r}  {tab.get('url', '')[:80]}")
        if tabs:
            tab = browser.active_tab()
            with browser.open(tab) as session:
                print("Active tab title via the page itself:", repr(session.evaluate("document.title")))
    except CDPError as exc:
        print(f"[error] {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
