"""test_intents.py - pure parsing logic.

Run with:  python -m unittest -v
"""
import unittest

import actions
import intents
from intents import Intent, parse, to_url
from router import route

SITES = {"youtube": "https://www.youtube.com", "soundcloud": "https://soundcloud.com"}


class NormalizeTests(unittest.TestCase):
    def test_politeness_and_filler_are_removed(self):
        cases = {
            "Hey Teto, can you please open File Explorer for me?": "open File Explorer",
            "could you click Start?": "click Start",
            "teto open discord now": "open discord",
            "  scroll down  ": "scroll down",
            "open spotify, please!": "open spotify",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(intents.normalize(raw), expected)


class ParseTests(unittest.TestCase):
    def test_open_variants(self):
        for text, target in {
            "open File Explorer": "File Explorer",
            "launch the Discord app": "Discord",
            "can you open my downloads?": "downloads",
            'open "LM Studio"': "LM Studio",
        }.items():
            with self.subTest(text=text):
                self.assertEqual(parse(text), Intent("open", target=target))

    def test_click_variants(self):
        self.assertEqual(parse("click on the Start button"), Intent("click", target="Start"))
        self.assertEqual(
            parse("double click Downloads"), Intent("click", target="Downloads", double=True)
        )
        self.assertEqual(
            parse("right-click 'Recycle Bin'"),
            Intent("click", target="Recycle Bin", button="right"),
        )

    def test_type_takes_quotes_and_brackets_or_the_rest(self):
        self.assertEqual(parse("type hello world"), Intent("type", text="hello world"))
        self.assertEqual(
            parse("can you type (33887318) on my pc?"), Intent("type", text="33887318")
        )
        self.assertEqual(parse('type "hello" in the search box'), Intent("type", text="hello"))
        self.assertEqual(parse("type").kind, "unknown")

    def test_press_a_key_or_click_a_thing(self):
        self.assertEqual(parse("press enter"), Intent("press", text="enter"))
        self.assertEqual(parse("hit ctrl+l"), Intent("press", text="ctrl+l"))
        self.assertEqual(parse("press the start button"), Intent("click", target="start"))
        self.assertEqual(parse("press alt+f4").kind, "click")  # not a key we allow

    def test_scroll(self):
        self.assertEqual(parse("scroll down"), Intent("scroll", amount=-5))
        self.assertEqual(parse("scroll up 3"), Intent("scroll", amount=3))
        self.assertEqual(
            parse("scroll down by 50"), Intent("scroll", amount=-actions.MAX_SCROLL)
        )
        for text in ("scroll", "scroll sideways", "scroll up 0"):
            with self.subTest(text=text):
                self.assertEqual(parse(text).kind, "unknown")

    def test_goto(self):
        self.assertEqual(parse("go to youtube"), Intent("goto", target="youtube"))
        self.assertEqual(parse("please visit github.com"), Intent("goto", target="github.com"))

    def test_unknown_keeps_the_text(self):
        self.assertEqual(
            parse("what is the weather?"), Intent("unknown", text="what is the weather")
        )
        self.assertEqual(parse("").kind, "unknown")
        self.assertEqual(parse("open").kind, "unknown")


class WindowScopeTests(unittest.TestCase):
    def test_in_window_prefix(self):
        self.assertEqual(
            parse("in opera, click the search box"),
            Intent("click", target="search box", window="opera"),
        )
        self.assertEqual(
            parse("hey teto, can you please in the browser: open youtube?"),
            Intent("open", target="youtube", window="browser"),
        )
        self.assertEqual(parse("on vs code, click source control").window, "vs code")

    def test_typing_and_keys_cannot_be_scoped(self):
        for text in ("in opera, type hello", "in opera, press enter", "in opera, go to youtube"):
            with self.subTest(text=text):
                self.assertEqual(parse(text).kind, "unknown")

    def test_my_pc_is_not_a_window(self):
        self.assertEqual(parse("on my pc, open file explorer"), Intent("open", target="file explorer"))

    def test_plain_requests_have_no_window(self):
        self.assertEqual(parse("click start").window, "")
        self.assertEqual(parse("in opera click start").kind, "unknown")  # needs the comma


class UrlTests(unittest.TestCase):
    def test_known_sites_and_domains(self):
        self.assertEqual(to_url("YouTube", SITES), "https://www.youtube.com")
        self.assertEqual(to_url("github.com/foo", SITES), "https://github.com/foo")
        self.assertEqual(to_url("http://example.org", SITES), "http://example.org")

    def test_everything_else_is_refused(self):
        refused = ("javascript:alert(1)", "file:///c:/windows", "notasite", "two words.com")
        for target in (*refused, ""):
            with self.subTest(target=target):
                self.assertIsNone(to_url(target, SITES))


class RouterAgreementTests(unittest.TestCase):
    def test_requests_the_router_sends_to_control_are_understood(self):
        for text in (
            "open file explorer",
            "can you click start?",
            "hey teto, could you scroll down",
            "please go to youtube",
            "can you type (33887318) on my pc?",
            "visit github.com",
            "tap the search button",
        ):
            with self.subTest(text=text):
                self.assertEqual(route(text).mode, "control")
                self.assertNotEqual(parse(text).kind, "unknown")

    def test_chat_stays_chat(self):
        texts = ("can you explain recursion?", "how are you", "could you help me plan my week")
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(route(text).mode, "chat")


if __name__ == "__main__":
    unittest.main()
