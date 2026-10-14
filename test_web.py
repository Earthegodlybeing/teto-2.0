"""test_web.py - page actions against a real headless Chromium (skipped when none is installed).

Run with:  python -m unittest -v
"""
import http.server
import threading
import time
import unittest

import cdp
import testbrowser
import web
import webpage

PAGE = """<!doctype html><title>Actions</title><body style="margin:0">
<input id="q" style="position:absolute;left:10px;top:10px;width:200px;height:30px" placeholder="Search">
<button id="go" style="position:absolute;left:10px;top:60px;width:100px;height:30px"
  onclick="document.title='clicked '+(window.n=(window.n||0)+1)">Go</button>
<div id="zone" style="position:absolute;left:10px;top:110px;width:100px;height:30px"
  ondblclick="document.title='double'" oncontextmenu="document.title='right';return false">Zone</div>
<input id="pw" type="password" style="position:absolute;left:10px;top:160px;width:200px;height:30px">
<form onsubmit="document.title='submitted:'+document.getElementById('f').value;return false">
<input id="f" style="position:absolute;left:10px;top:210px;width:200px;height:30px"></form>
<div style="height:3000px"></div></body>"""


COVERED = """<!doctype html><body style="margin:0">
<div style="position:relative;left:10px;top:10px;width:200px;height:30px">
 <div id="box" role="textbox" contenteditable="true" aria-label="Message" style="height:30px"></div>
 <div id="cover" style="position:absolute;top:0;left:0;width:100%;height:100%">Message...</div>
</div>
<button id="b" style="position:absolute;left:10px;top:80px;width:80px;height:30px">Go</button>
<script>document.getElementById('cover').addEventListener('mousedown', e => e.preventDefault());</script>
</body>"""


class AbortedNavigation:
    """A session whose Page.navigate reports ERR_ABORTED and whose tab ends up on `landed`.

    `landed` can be a list: the addresses the tab shows one after the other (the last one stays).
    """

    def __init__(self, landed):
        self.landed = list(landed) if isinstance(landed, list) else [landed]

    def call(self, method, params=None):
        return {"errorText": "net::ERR_ABORTED"}

    def evaluate(self, expression, timeout=None):
        if "readyState" in expression:
            return "complete"
        return self.landed.pop(0) if len(self.landed) > 1 else self.landed[0]


class SlowSite(http.server.BaseHTTPRequestHandler):
    """/new answers after a short delay, so the old page is still showing when the click returns."""

    def do_GET(self):
        if self.path == "/new":
            time.sleep(0.3)
        body = b"<title>New</title>new page"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def value(session, element_id):
    return session.evaluate(f"document.getElementById('{element_id}').value")


@unittest.skipUnless(testbrowser.CHROME, "no Chromium found (set TETO_TEST_CHROME)")
class ActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.browser = testbrowser.shared()

    def page(self, html=PAGE):
        session = testbrowser.open_page(self, html)
        web.prepare(session)
        return session

    def title(self, session):
        return session.evaluate("document.title")

    def test_a_click_reaches_the_button_under_it(self):
        session = self.page()
        web.click(session, 50, 75)
        self.assertEqual(self.title(session), "clicked 1")

    def test_a_click_reports_its_parts_to_a_stopwatch(self):
        session = self.page()
        laps = []
        web.click(session, 50, 75, lap=laps.append)
        self.assertEqual(laps, ["zoom", "move", "press", "release"])
        self.assertEqual(self.title(session), "clicked 1")

    def test_double_and_right_clicks(self):
        session = self.page()
        web.click(session, 50, 125, double=True)
        self.assertEqual(self.title(session), "double")
        web.click(session, 50, 125, button="right")
        self.assertEqual(self.title(session), "right")

    def test_nothing_is_focused_until_a_field_is_clicked(self):
        session = self.page()
        self.assertIsNone(web.focused_field(session))
        web.click(session, 50, 75)  # a button: focused but not editable
        self.assertFalse(web.focused_field(session)["editable"])
        web.click(session, 100, 25)
        field = web.focused_field(session)
        self.assertTrue(field["editable"])
        self.assertEqual(field["label"], "Search")

    def test_typing_goes_into_the_focused_field_and_any_unicode_works(self):
        session = self.page()
        web.click(session, 100, 25)
        web.insert_text(session, "lo-fi nhạc 日本語")
        self.assertEqual(value(session, "q"), "lo-fi nhạc 日本語")

    def test_a_password_field_is_reported_as_one(self):
        session = self.page()
        web.click(session, 100, 175)
        field = web.focused_field(session)
        self.assertEqual((field["type"], field["editable"]), ("password", True))

    def test_enter_submits_a_form(self):
        session = self.page()
        web.click(session, 100, 225)
        web.insert_text(session, "abc")
        self.assertTrue(web.press(session, ("enter",)))
        self.assertEqual(self.title(session), "submitted:abc")

    def test_backspace_and_select_all(self):
        session = self.page()
        web.click(session, 100, 25)
        web.insert_text(session, "hello")
        web.press(session, ("backspace",))
        self.assertEqual(value(session, "q"), "hell")
        web.press(session, ("ctrl", "a"))
        self.assertEqual(session.evaluate("[q.selectionStart, q.selectionEnd]"), [0, 4])

    def test_scrolling_moves_the_page_like_a_wheel(self):
        session = self.page()
        web.scroll(session, -5)
        time.sleep(0.3)
        self.assertEqual(session.evaluate("Math.round(window.scrollY)"), 500)
        web.scroll(session, 2)
        time.sleep(0.3)
        self.assertEqual(session.evaluate("Math.round(window.scrollY)"), 300)

    def test_go_to_loads_the_address_and_waits(self):
        session = self.page("<title>Start</title>")
        web.go_to(session, testbrowser.data_url("<title>Arrived</title><p>hi"))
        self.assertEqual(self.title(session), "Arrived")

    def test_go_to_an_unreachable_address_is_an_error(self):
        session = self.page("<title>Start</title>")
        with self.assertRaisesRegex(cdp.CDPError, "could not load"):
            web.go_to(session, "http://127.0.0.1:1/")

    def test_back_and_forward_through_history(self):
        session = self.page("<title>First</title>")
        web.go_to(session, testbrowser.data_url("<title>Second</title>"))
        self.assertTrue(web.press(session, ("alt", "left")))
        self.assertEqual(self.title(session), "First")
        self.assertTrue(web.press(session, ("alt", "right")))
        self.assertEqual(self.title(session), "Second")

    def test_back_with_no_earlier_page_says_so(self):
        tab = self.browser.new_tab("about:blank")  # a brand-new tab has no history at all
        self.addCleanup(self.browser.close_tab, tab)
        with self.browser.open(tab) as session:
            self.assertFalse(web.press(session, ("alt", "left")))

    def test_window_level_keys_are_refused_with_the_alternative(self):
        for keys in (("ctrl", "t"), ("ctrl", "l"), ("alt", "tab"), ("win",), ("ctrl", "f")):
            with self.assertRaisesRegex(web.UnsupportedKey, "go to <site>"):
                web.check_key(keys)
        for keys in (("enter",), ("tab",), ("esc",), ("ctrl", "a"), ("alt", "left"), ("pagedown",)):
            web.check_key(keys)  # no error

    def test_waiting_after_an_action_catches_a_new_page_not_the_old_one(self):
        server = testbrowser.QuietServer(("127.0.0.1", 0), SlowSite)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        # (a link to a data: address would be blocked by the browser, so use a real local page)
        session = self.page(f"""<title>Old</title><a href="http://127.0.0.1:{server.server_port}/new"
            style="position:absolute;left:10px;top:10px;width:100px;height:30px">go</a>""")
        before = web.page_id(session)
        web.click(session, 50, 25)
        self.assertTrue(web.wait_after_action(session, before))
        self.assertEqual(self.title(session), "New")  # not the "Old" page that still said "complete"
        self.assertNotEqual(web.page_id(session), before)

    def test_waiting_after_an_action_that_loads_nothing_returns_quickly(self):
        session = self.page()
        before = web.page_id(session)
        web.click(session, 50, 75)  # a button that only changes the title
        began = time.monotonic()
        self.assertFalse(web.wait_after_action(session, before, grace=0.3))
        self.assertLess(time.monotonic() - began, 1.5)

    def test_clicks_land_correctly_at_any_window_size(self):
        for width, height in ((360, 640), (800, 500), (1280, 720), (2560, 1440)):
            with self.subTest(size=(width, height)):
                session = self.page("""<title>Size</title><body style="margin:0">
                    <button style="position:absolute;right:20px;bottom:20px;width:80px;height:40px"
                    onclick="document.title='hit'">Go</button></body>""")
                session.call("Emulation.setDeviceMetricsOverride",
                             {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})
                self.assertEqual(session.evaluate("[innerWidth, innerHeight]"), [width, height])
                found = webpage.read_page(session)
                self.assertEqual(found.size, (width, height))
                button = next(e for e in found.elements if e.name == "Go")
                self.assertEqual(button.center, (width - 60, height - 40))  # read at THIS size
                web.click(session, *button.center)
                self.assertEqual(self.title(session), "hit")

    def test_zoom_factor_is_one_at_normal_size_and_scales_when_zoomed(self):
        self.assertEqual(web.zoom_factor(self.page()), 1.0)

        class Zoomed:
            def __init__(self):
                self.sent = []

            def call(self, method, params=None):
                if method == "Page.getLayoutMetrics":
                    return {"layoutViewport": {"clientWidth": 1920}, "cssLayoutViewport": {"clientWidth": 1280}}
                self.sent.append(params)
                return {}

        zoomed = Zoomed()
        self.assertEqual(web.zoom_factor(zoomed), 1.5)
        web.click(zoomed, 100, 40)
        self.assertTrue(all((p["x"], p["y"]) == (150, 60) for p in zoomed.sent))

        class Broken:
            def call(self, method, params=None):
                raise cdp.CDPError("gone")

        self.assertEqual(web.zoom_factor(Broken()), 1.0)

    def test_an_aborted_navigation_that_ended_on_the_same_site_is_fine(self):
        for landed in ("https://www.instagram.com/", "https://instagram.com/accounts/login/"):
            web.go_to(AbortedNavigation(landed), "https://instagram.com", timeout=1)

    def test_an_aborted_navigation_that_stayed_elsewhere_is_still_an_error(self):
        for landed in ("https://www.youtube.com/", "about:blank", ""):
            with self.assertRaises(cdp.CDPError, msg=landed):
                web.go_to(AbortedNavigation(landed), "https://instagram.com", timeout=0.3)

    def test_an_aborted_navigation_is_waited_for_while_the_old_page_is_still_in_front(self):
        # a fresh Opera tab: its start page reports "complete" before Wikipedia's redirect arrives
        tab = AbortedNavigation(["opera://startpage/", "opera://startpage/", "https://en.wikipedia.org/wiki/Main_Page"])
        web.go_to(tab, "https://en.wikipedia.org", timeout=3)

    def test_wait_loaded(self):
        self.assertTrue(web.wait_loaded(self.page("<title>x</title>")))

    def test_a_click_on_a_placeholder_can_leave_the_box_without_focus_and_focus_editable_at_fixes_it(self):
        session = self.page(COVERED)
        web.click(session, 100, 25)
        self.assertIsNone(web.focused_field(session))
        self.assertTrue(web.focus_editable_at(session, 100, 25))
        self.assertTrue(web.focused_field(session)["editable"])

    def test_focus_editable_at_does_nothing_where_there_is_no_text_box(self):
        session = self.page(COVERED)
        self.assertFalse(web.focus_editable_at(session, 50, 95))
        self.assertIsNone(web.focused_field(session))


if __name__ == "__main__":
    unittest.main()
