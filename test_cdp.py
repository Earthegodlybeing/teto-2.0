"""test_cdp.py - a fake browser on a loopback socket: no real browser needed.

Run with:  python -m unittest -v
"""
import base64
import hashlib
import json
import socket
import socketserver
import struct
import sys
import threading
import unittest
from typing import ClassVar
from unittest import mock

import cdp
import testbrowser

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def frame(opcode, payload=b"", fin=True):
    """A frame as a server sends it (never masked)."""
    head = bytearray([(0x80 if fin else 0) | opcode])
    if len(payload) < 126:
        head.append(len(payload))
    elif len(payload) < 65536:
        head += bytes([126]) + struct.pack(">H", len(payload))
    else:
        head += bytes([127]) + struct.pack(">Q", len(payload))
    return bytes(head) + payload


def read_exact(sock, count):
    data = b""
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError
        data += chunk
    return data


def read_client_frame(sock):
    first, second = read_exact(sock, 2)
    size = second & 0x7F
    if size == 126:
        size = struct.unpack(">H", read_exact(sock, 2))[0]
    elif size == 127:
        size = struct.unpack(">Q", read_exact(sock, 8))[0]
    assert second & 0x80, "a client frame must be masked"
    mask = read_exact(sock, 4)
    payload = bytes(b ^ mask[i % 4] for i, b in enumerate(read_exact(sock, size)))
    return first & 0x0F, payload


class FakeBrowser(socketserver.BaseRequestHandler):
    bad_accept = False
    refuse = False

    def handle(self):
        sock = self.request
        head = b""
        while b"\r\n\r\n" not in head:
            head += sock.recv(1)
        if self.refuse:
            sock.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        key = next(
            line.split(":", 1)[1].strip()
            for line in head.decode().split("\r\n")
            if line.lower().startswith("sec-websocket-key")
        )
        accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if self.bad_accept:
            accept = "nonsense"
        sock.sendall(
            ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
             f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode()
        )  # fmt: skip
        try:
            while True:
                opcode, payload = read_client_frame(sock)
                if opcode == 0x8:
                    return
                if opcode in (0x9, 0xA):  # ping / pong (the client answers our ping): not a request
                    continue
                self.answer(sock, json.loads(payload))
        except (ConnectionError, OSError):
            return

    def answer(self, sock, message):
        number, method, params = message["id"], message["method"], message["params"]
        reply = lambda body: sock.sendall(frame(0x1, json.dumps(body).encode()))
        if method == "Test.event_first":
            reply({"method": "Page.loadEventFired", "params": {}})
            reply({"id": number + 99, "result": {}})  # somebody else's answer
            reply({"id": number, "result": {"ok": True}})
        elif method == "Test.fail":
            reply({"id": number, "error": {"code": -32000, "message": "no such thing"}})
        elif method == "Test.big":
            body = json.dumps({"id": number, "result": {"text": "x" * 70000}}).encode()
            half = len(body) // 2
            sock.sendall(frame(0x1, body[:half], fin=False) + frame(0x0, body[half:]))
        elif method == "Test.ping":
            sock.sendall(frame(0x9, b"hi"))
            reply({"id": number, "result": {"ok": True}})
        elif method == "Test.close":
            sock.sendall(frame(0x8, b""))
        elif method == "Test.silent":
            pass
        elif method == "Test.length":
            reply({"id": number, "result": {"length": len(params["text"])}})
        elif method == "Runtime.evaluate":
            expression = params["expression"]
            if expression == "boom":
                reply({"id": number, "result": {"exceptionDetails": {
                    "text": "Uncaught", "exception": {"description": "ReferenceError: boom"}}}})  # fmt: skip
            else:
                reply({"id": number, "result": {"result": {"type": "string", "value": expression.upper()}}})
        else:
            reply({"id": number, "result": {}})


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):  # a client hanging up is part of the tests
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class ClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(("127.0.0.1", 0), FakeBrowser)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"ws://127.0.0.1:{cls.server.server_address[1]}/devtools/page/1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeBrowser.bad_accept = False
        FakeBrowser.refuse = False

    def session(self, **kwargs):
        session = cdp.Session(self.url, **kwargs)
        self.addCleanup(session.close)
        return session

    def test_an_answer_comes_back_and_events_are_kept_aside(self):
        session = self.session()
        self.assertEqual(session.call("Test.event_first"), {"ok": True})
        self.assertEqual(len(session.events), 2)  # the page event and the stranger's answer

    def test_ids_increase_so_answers_are_matched(self):
        session = self.session()
        self.assertEqual(session.call("Test.length", {"text": "abc"}), {"length": 3})
        self.assertEqual(session.call("Test.length", {"text": "abcd"}), {"length": 4})

    def test_a_browser_error_becomes_cdperror(self):
        with self.assertRaisesRegex(cdp.CDPError, "Test.fail: no such thing"):
            self.session().call("Test.fail")

    def test_a_big_answer_in_two_fragments(self):
        self.assertEqual(len(self.session().call("Test.big")["text"]), 70000)

    def test_a_big_request_uses_the_long_length_field(self):
        text = "y" * 70000
        self.assertEqual(self.session().call("Test.length", {"text": text}), {"length": 70000})

    def test_a_ping_is_answered_and_skipped(self):
        self.assertEqual(self.session().call("Test.ping"), {"ok": True})

    def test_the_browser_hanging_up_is_an_error(self):
        with self.assertRaisesRegex(cdp.CDPError, "closed"):
            self.session().call("Test.close")

    def test_no_answer_in_time_is_an_error(self):
        with self.assertRaisesRegex(cdp.CDPError, "no answer within"):
            self.session().call("Test.silent", timeout=0.3)

    def test_evaluate_returns_the_value(self):
        self.assertEqual(self.session().evaluate("hello"), "HELLO")

    def test_evaluate_reports_a_page_error(self):
        with self.assertRaisesRegex(cdp.CDPError, "ReferenceError: boom"):
            self.session().evaluate("boom")

    def test_a_wrong_handshake_answer_is_refused(self):
        FakeBrowser.bad_accept = True
        with self.assertRaisesRegex(cdp.CDPError, "handshake answer was wrong"):
            cdp.Session(self.url)

    def test_a_refused_upgrade_is_an_error(self):
        FakeBrowser.refuse = True
        with self.assertRaisesRegex(cdp.CDPError, "refused"):
            cdp.Session(self.url)

    def test_a_failed_handshake_closes_the_socket(self):
        FakeBrowser.refuse = True
        opened = []
        real = socket.create_connection

        def remember(*args, **kwargs):
            opened.append(real(*args, **kwargs))
            return opened[-1]

        with mock.patch.object(socket, "create_connection", remember), self.assertRaises(cdp.CDPError):
            cdp.Session(self.url)
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0].fileno(), -1)  # closed

    def test_a_dead_port_is_an_error(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with self.assertRaises(cdp.CDPError):
            cdp.WebSocket(f"ws://127.0.0.1:{port}/x", timeout=1)

    def test_only_ws_addresses(self):
        with self.assertRaises(cdp.CDPError):
            cdp.WebSocket("http://127.0.0.1:1/x")

    def test_the_context_manager_closes(self):
        with cdp.Session(self.url) as session:
            self.assertEqual(session.evaluate("a"), "A")
        with self.assertRaises(cdp.CDPError):
            session.call("Test.length", {"text": "x"})


class FakeHttp:
    def __init__(self, tabs=None):
        self.calls = []
        self.tabs = tabs or []

    def __call__(self, port, path, method="GET", timeout=3.0, host="127.0.0.1"):
        self.calls.append((method, path))
        if path == "/json/list":
            return self.tabs
        if path == "/json/version":
            return {"Browser": "Opera/136"}
        return {"id": "NEW", "webSocketDebuggerUrl": "ws://x/y"}


def tab(tab_id, url="https://example.com", kind="page", ws=True):
    info = {"id": tab_id, "type": kind, "url": url, "title": tab_id}
    if ws:
        info["webSocketDebuggerUrl"] = f"ws://127.0.0.1:1/{tab_id}"
    return info


class BrowserTests(unittest.TestCase):
    def test_tabs_keeps_only_real_pages(self):
        http = FakeHttp([
            tab("a"), tab("b", kind="service_worker"), tab("c", url="devtools://devtools/x"),
            tab("d", url="chrome-extension://abc/page.html"), tab("e", ws=False), tab("f"),
        ])  # fmt: skip
        self.assertEqual([t["id"] for t in cdp.Browser(1, http=http).tabs()], ["a", "f"])

    def test_new_tab_activate_and_close_use_the_right_requests(self):
        http = FakeHttp()
        browser = cdp.Browser(1, http=http)
        browser.new_tab("https://www.youtube.com/results?search_query=lo fi")
        browser.activate({"id": "T1"})
        browser.close_tab({"id": "T1"})
        self.assertEqual(http.calls, [
            ("PUT", "/json/new?https://www.youtube.com/results?search_query=lo%20fi"),
            ("GET", "/json/activate/T1"),
            ("GET", "/json/close/T1"),
        ])  # fmt: skip

    def test_is_up(self):
        self.assertTrue(cdp.Browser(1, http=FakeHttp()).is_up())

        def down(*args, **kwargs):
            raise cdp.CDPError("nope")

        self.assertFalse(cdp.Browser(1, http=down).is_up())

    def test_the_active_tab_is_the_visible_one(self):
        class Sessions(cdp.Browser):
            states: ClassVar[dict] = {"a": "hidden", "b": "visible", "c": "visible"}

            def open(self, tab):
                states = self.states

                class Fake:
                    def __enter__(self_inner):
                        return self_inner

                    def __exit__(self_inner, *exc_info):
                        return False

                    def evaluate(self_inner, expression):
                        return states[tab["id"]]

                return Fake()

        browser = Sessions(1, http=FakeHttp([tab("a"), tab("b"), tab("c")]))
        self.assertEqual(browser.active_tab()["id"], "b")

    def test_no_tabs_is_an_error(self):
        with self.assertRaisesRegex(cdp.CDPError, "no open tab"):
            cdp.Browser(1, http=FakeHttp([])).active_tab()

    def test_a_dead_port_says_how_to_start_the_browser(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with self.assertRaisesRegex(cdp.CDPError, "Start it from its desktop shortcut"):
            cdp.Browser(port).version()


class WindowlessTabTests(unittest.TestCase):
    """Opera lists pages that sit in no browser window (sidebar messengers): they must not count as the front tab
    (Dawid 2026-10-26: "the front tab of the Teto browser is not discord.com" with Discord open and in front)."""

    class Socket:
        def __init__(self, windowless):
            self.windowless, self.asked, self._answers = windowless, [], []

        def send(self, text):
            message = json.loads(text)
            if message["method"] != "Browser.getWindowForTarget":
                self._answers.append(json.dumps({"id": message["id"], "result": {}}))
                return
            target = message["params"]["targetId"]
            self.asked.append(target)
            if target in self.windowless:
                self._answers.append(json.dumps({"id": message["id"], "error": {"message": "Browser window not found"}}))
            else:
                self._answers.append(json.dumps({"id": message["id"], "result": {"windowId": 7, "bounds": {}}}))

        def recv(self, timeout=None):
            return self._answers.pop(0)

        def close(self):
            pass

    def browser(self, tabs, windowless, states):
        sock = self.Socket(windowless)
        http = FakeHttp(tabs)
        plain = http.__call__

        def calls(port, path, *args, **kwargs):
            if path == "/json/version":
                return {"Browser": "Opera", "webSocketDebuggerUrl": "ws://127.0.0.1:1/browser"}
            return plain(port, path, *args, **kwargs)

        class Sessions(cdp.Browser):
            def open(self, tab):
                class Fake:
                    def __enter__(self_inner):
                        return self_inner

                    def __exit__(self_inner, *exc_info):
                        return False

                    def evaluate(self_inner, expression):
                        return states[tab["id"]]

                return Fake()

        return Sessions(1, http=calls, connect=lambda url, timeout: sock), sock

    def test_a_visible_page_without_a_window_is_not_the_front_tab(self):
        browser, _ = self.browser([tab("side"), tab("real")], {"side"}, {"side": "visible", "real": "visible"})
        self.assertEqual(browser.active_tab()["id"], "real")

    def test_when_nothing_can_be_asked_every_tab_stays(self):
        browser, _ = self.browser([tab("a"), tab("b")], {"a", "b"}, {"a": "hidden", "b": "visible"})
        self.assertEqual(browser.active_tab()["id"], "b")

    def test_the_report_marks_pages_without_a_window(self):
        browser, _ = self.browser([tab("side"), tab("real", url="https://discord.com/channels/@me")], {"side"},
                                  {"side": "visible", "real": "visible"})  # fmt: skip
        lines = browser.tab_report()
        self.assertIn("NO window", lines[0])
        self.assertIn("[window, visible]", lines[1])
        self.assertIn("discord.com", lines[1])

    def test_place_window_skips_a_first_page_without_a_window(self):
        import monitors

        browser, sock = self.browser([tab("side"), tab("real")], {"side"}, {})
        self.assertTrue(browser.place_window(monitors.Area(-1920, 357, 1920, 1080)))
        self.assertEqual(sock.asked[:2], ["side", "real"])


class RealHttpTests(unittest.TestCase):
    """cdp._http against a tiny local web server."""

    @classmethod
    def setUpClass(cls):
        from http.server import BaseHTTPRequestHandler

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self):
                if self.path == "/json/version":
                    body, code = b'{"Browser": "Test/1"}', 200
                elif self.path.startswith("/json/activate"):
                    body, code = b"Target activated", 200
                else:
                    body, code = b"nope", 404
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_PUT = _answer

        cls.server = testbrowser.QuietServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_json_text_and_errors(self):
        self.assertEqual(cdp._http(self.port, "/json/version"), {"Browser": "Test/1"})
        self.assertEqual(cdp._http(self.port, "/json/activate/x"), "Target activated")
        with self.assertRaisesRegex(cdp.CDPError, "HTTP 404"):
            cdp._http(self.port, "/missing")


if __name__ == "__main__":
    unittest.main()


class PlaceWindowTests(unittest.TestCase):
    """The Teto browser goes to Teto's screen (Dawid 2026-10-23: her workspace is screen 2)."""

    class Socket:
        def __init__(self, bounds):
            self.bounds, self.sent, self._answers = bounds, [], []

        def send(self, text):
            message = json.loads(text)
            self.sent.append((message["method"], message["params"]))
            result = {"windowId": 7, "bounds": self.bounds} if message["method"] == "Browser.getWindowForTarget" else {}
            self._answers.append(json.dumps({"id": message["id"], "result": result}))

        def recv(self, timeout=None):
            return self._answers.pop(0)

        def close(self):
            pass

    def place(self, bounds):
        import monitors

        sock = self.Socket(bounds)
        http = FakeHttp([tab("a")])
        http_version = http.__call__

        def calls(port, path, *args, **kwargs):
            if path == "/json/version":
                return {"Browser": "Opera", "webSocketDebuggerUrl": "ws://127.0.0.1:1/browser"}
            return http_version(port, path, *args, **kwargs)

        browser = cdp.Browser(1, http=calls, connect=lambda url, timeout: sock)
        moved = browser.place_window(monitors.Area(-1920, 357, 1920, 1080))
        return moved, sock.sent

    def test_a_window_on_the_main_screen_is_moved_and_maximised(self):
        moved, sent = self.place({"left": 100, "top": 50, "width": 1600, "height": 900, "windowState": "maximized"})
        self.assertTrue(moved)
        self.assertEqual(sent[0], ("Browser.getWindowForTarget", {"targetId": "a"}))
        self.assertEqual([p["bounds"] for _, p in sent[1:]], [
            {"windowState": "normal"},
            {"left": -1880, "top": 397, "width": 1840, "height": 1000},
            {"windowState": "maximized"},
        ])  # fmt: skip

    def test_a_window_already_there_is_left_alone(self):
        moved, sent = self.place({"left": -1920, "top": 357, "width": 1920, "height": 1040, "windowState": "maximized"})
        self.assertFalse(moved)
        self.assertEqual([m for m, _ in sent], ["Browser.getWindowForTarget"])
