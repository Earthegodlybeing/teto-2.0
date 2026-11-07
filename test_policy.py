"""test_policy.py - pure rules, no screen, no model.

Run with:  python -m unittest -v
"""
import unittest
from unittest import mock

import config
import policy


class ClickTests(unittest.TestCase):
    def test_plain_click_is_automatic(self):
        decision = policy.click_risk(risky=False, ai_pick=False, kind="Button")
        self.assertEqual(decision.level, policy.AUTO)

    def test_risky_name_asks_and_says_why(self):
        decision = policy.click_risk(risky=True, ai_pick=False, kind="Button")
        self.assertEqual(decision.level, policy.ASK)
        self.assertIn("close or delete", decision.reasons[0])

    def test_a_plain_close_may_be_answered_by_voice_but_losing_work_needs_a_click(self):
        import voice_core

        def question(name):  # worded like control.py asks
            decision = policy.click_risk(risky=True, ai_pick=False, kind="Button", name=name)
            self.assertEqual(decision.level, policy.ASK)  # closing still ASKS: only the answer may be spoken
            return f"click '{name}' ({'; '.join(decision.reasons)})"

        for name in ("Close", "Close Tab", "Exit", "Quit"):  # Dawid 2026-11-07: "close should accept a spoken yes"
            self.assertIn("closes a window or an app", question(name))
            self.assertFalse(voice_core.risky_for_voice(question(name)), name)
        for name in ("Close without saving", "Quit and delete", "Delete", "Sign out", "Discard and close", "Reset"):
            self.assertTrue(voice_core.risky_for_voice(question(name)), name)

    def test_ai_pick_of_a_button_asks_but_a_text_field_does_not(self):
        self.assertEqual(policy.click_risk(risky=False, ai_pick=True, kind="Button").level, "ask")
        self.assertEqual(policy.click_risk(risky=False, ai_pick=True, kind="Edit").level, "auto")
        self.assertEqual(policy.click_risk(risky=False, ai_pick=True, kind="ComboBox").level, "auto")

    def test_ai_pick_confirmation_can_be_switched_off(self):
        with mock.patch.object(config, "CONFIRM_AI_PICKS", False):
            self.assertEqual(policy.click_risk(risky=False, ai_pick=True, kind="Button").level, "auto")

    def test_sensitive_windows_ask(self):
        for title in (
            "mBank - Opera", "PayPal: Log in", "Bitwarden", "Checkout - Shop",
            "Instagram • Messages - Opera", "WhatsApp", "Inbox (3) - Gmail",
        ):  # fmt: skip
            with self.subTest(title=title):
                decision = policy.click_risk(risky=False, ai_pick=False, kind="Button", window_title=title)
                self.assertEqual(decision.level, policy.ASK)


class TypeTests(unittest.TestCase):
    def test_short_text_into_a_search_box_is_automatic(self):
        for field in ("Search", "Tìm kiếm", "Szukaj w Google", "Address and search bar"):
            with self.subTest(field=field):
                self.assertEqual(policy.type_risk("lo-fi", field).level, policy.AUTO)

    def test_everything_else_asks(self):
        cases = {
            "unknown field": ("hello", None),
            "not a search box": ("hello", "Message"),
            "secret": ("hunter2", "Password"),
            "secret 2": ("1234", "Hasło"),
            "multi-line": ("a\nb", "Search"),
            "too long": ("x" * 121, "Search"),
        }
        for name, (text, field) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(policy.type_risk(text, field).level, policy.ASK)

    def test_secret_wins_over_search_words(self):
        self.assertEqual(policy.type_risk("x", "Search password").level, "ask")

    def test_sensitive_window_asks_even_for_search(self):
        self.assertEqual(policy.type_risk("x", "Search", "Sign in - Bank").level, "ask")

    def test_switch_off(self):
        with mock.patch.object(config, "AUTO_APPROVE_SAFE", False):
            self.assertEqual(policy.type_risk("x", "Search").level, "ask")
            self.assertEqual(policy.press_risk("tab", after_search_type=False).level, "ask")
            self.assertEqual(policy.url_risk("u", {"u"}).level, "ask")


class PressTests(unittest.TestCase):
    def test_navigation_keys_are_automatic(self):
        for key in ("tab", "ESC", "pagedown", "ctrl+f", "ctrl+l", "alt+left"):
            with self.subTest(key=key):
                self.assertEqual(policy.press_risk(key, after_search_type=False).level, "auto")

    def test_enter_is_automatic_only_right_after_a_search_type(self):
        self.assertEqual(policy.press_risk("enter", after_search_type=True).level, "auto")
        self.assertEqual(policy.press_risk("enter", after_search_type=False).level, "ask")

    def test_other_keys_ask(self):
        for key in ("backspace", "space", "ctrl+v", "ctrl+x", "ctrl+s", "win", "ctrl+a"):
            with self.subTest(key=key):
                self.assertEqual(policy.press_risk(key, after_search_type=True).level, "ask")

    def test_sensitive_window_asks_even_for_navigation(self):
        self.assertEqual(policy.press_risk("tab", after_search_type=False, window_title="Login").level, "ask")


class UrlTests(unittest.TestCase):
    def test_known_sites_only(self):
        known = {"https://www.youtube.com"}
        self.assertEqual(policy.url_risk("https://www.youtube.com", known).level, "auto")
        self.assertEqual(policy.url_risk("https://evil.example", known).level, "ask")



class AddressBarTests(unittest.TestCase):
    """2026-10-14 review: typing an address into the address bar + Enter ran without asking."""

    BAR = "Address and search bar"

    def test_an_address_typed_into_the_address_bar_asks(self):
        for text in ("evil.com/steal?x=1", "https://example.org", "javascript:alert(1)", "www.example.com",
                     "file:///C:/Users", "example.com"):  # fmt: skip
            with self.subTest(text=text):
                decision = policy.type_risk(text, self.BAR, "New Tab - Opera")
                self.assertEqual(decision.level, policy.ASK)
                self.assertIn("go to", decision.reasons[0])

    def test_a_search_in_the_address_bar_or_an_address_in_a_search_box_is_fine(self):
        for text in ("lo-fi beats", "python 3.13 release notes", "what is 2.5 kg in lb"):
            with self.subTest(text=text):
                self.assertEqual(policy.type_risk(text, self.BAR, "New Tab - Opera").level, policy.AUTO)
        self.assertEqual(policy.type_risk("example.com", "Search videos", "YouTube - Opera").level, policy.AUTO)

if __name__ == "__main__":
    unittest.main()


DM = "Instagram • Messages https://www.instagram.com/direct/t/100000000000001/"
WATCH = "lo-fi - YouTube https://www.youtube.com/watch?v=abc"


class TrustedSiteTests(unittest.TestCase):
    """Instagram and YouTube: you allowed messaging without popups. Sending still asks."""

    def test_only_the_real_address_counts(self):
        for title in (DM, WATCH, "x https://instagram.com/", "x https://m.youtube.com/feed"):
            with self.subTest(title=title):
                self.assertTrue(policy.trusted_site(title))
        for title in (
            "Instagram • Messages - Opera",  # a desktop window title has no address
            "Instagram https://instagram.com.evil.io/direct",
            "Instagram https://evil.io/instagram.com",
            "Instagram https://notinstagram.com/",
            "Instagram",
            # a page can write anything into its own title; the real address comes last
            "https://www.instagram.com/ https://evil.io/form",
            "Log in https://www.youtube.com/watch https://evil.io/",
            "https://www.instagram.com/direct/ - Opera",  # a desktop title that shows an address
        ):  # fmt: skip
            with self.subTest(title=title):
                self.assertFalse(policy.trusted_site(title))

    def test_opening_a_chat_and_clicking_the_box_do_not_ask(self):
        for name, kind in (("knoxy :3 You: send me the link · 2h", "Button"), ("Message...", "Edit")):
            with self.subTest(name=name):
                decision = policy.click_risk(risky=False, ai_pick=False, kind=kind, window_title=DM, name=name)
                self.assertEqual(decision.level, policy.AUTO)

    def test_typing_a_message_does_not_ask(self):
        self.assertEqual(policy.type_risk("i love you", "Message...", DM).level, policy.AUTO)
        self.assertEqual(policy.type_risk("nice song", "Add a comment...", WATCH).level, policy.AUTO)

    def test_what_still_asks_there(self):
        self.assertEqual(policy.type_risk("hunter2", "Password", DM).level, "ask")
        self.assertEqual(policy.type_risk("x" * 121, "Message...", DM).level, "ask")
        self.assertEqual(policy.type_risk("a\nb", "Message...", DM).level, "ask")
        login = "Login • Instagram https://www.instagram.com/accounts/login/"
        self.assertEqual(policy.type_risk("dawid", "Phone number, username, or email", login).level, "ask")
        enter = policy.press_risk("enter", after_search_type=False, window_title=DM)
        self.assertEqual(enter.level, "ask")
        self.assertIn("sends the message", enter.reasons[0])
        for name in ("Send", "Audio call", "Video call", "Subscribe", "Comment", "Follow", "Post"):
            with self.subTest(name=name):
                decision = policy.click_risk(risky=False, ai_pick=False, kind="Button", window_title=DM, name=name)
                self.assertEqual(decision.level, "ask")
                self.assertIn("sends, posts or calls", decision.reasons[0])

    def test_keys_and_search_on_a_trusted_site(self):
        self.assertEqual(policy.press_risk("tab", after_search_type=False, window_title=DM).level, "auto")
        self.assertEqual(policy.press_risk("enter", after_search_type=True, window_title=WATCH).level, "auto")
        self.assertTrue(policy.is_search_field("Search"))
        self.assertFalse(policy.is_search_field("Message..."))
        self.assertFalse(policy.is_search_field("Search password"))
        self.assertFalse(policy.is_search_field(None))

    def test_other_messaging_sites_still_ask(self):
        title = "Inbox (3) - Gmail https://mail.google.com/mail/u/0/"
        self.assertEqual(policy.type_risk("hi", "Message Body", title).level, "ask")
        decision = policy.click_risk(risky=False, ai_pick=False, kind="Button", window_title=title, name="Inbox")
        self.assertEqual(decision.level, "ask")

    def test_the_list_can_be_emptied(self):
        with mock.patch.object(config, "TRUSTED_SITES", ()):
            self.assertEqual(policy.type_risk("hi", "Message...", DM).level, "ask")


class NormalAppTests(unittest.TestCase):
    """Dawid 2026-10-26: "allow her to use apps like normal" -> normal keys + clicks, except core system apps and VS Code."""

    NORMAL = ("Untitled - Notepad", "Calculator", "Blender", "Steam", "Document1 - Word", "Paint")
    NOT_NORMAL = (
        "settings.py - teto2 - Visual Studio Code", "Windows PowerShell", "Command Prompt", "Settings", "Task Manager",
        "Registry Editor", "Device Manager", "mBank - Opera", "Instagram - Opera", "WhatsApp", "Inbox (3) - Gmail",
        "Windows Security", "User Account Control", "Setup - Something", "PyCharm", "File Explorer", "Delete file",
        "Wikipedia https://en.wikipedia.org/wiki/Cat", "AnyDesk", "",
    )  # fmt: skip

    def test_which_windows_count_as_normal_apps(self):
        for title in self.NORMAL:
            self.assertTrue(policy.normal_app(title), title)
        for title in self.NOT_NORMAL:
            self.assertFalse(policy.normal_app(title), title)
        self.assertFalse(policy.normal_app(None))

    def test_a_guessed_click_in_a_normal_app_runs_but_not_in_the_others(self):
        for title in self.NORMAL:
            self.assertEqual(policy.click_risk(risky=False, ai_pick=True, kind="Button", window_title=title).level, "auto")
        for title in ("Visual Studio Code", "Windows PowerShell", "Instagram - Opera", "", "Wikipedia https://x.org/"):
            self.assertEqual(policy.click_risk(risky=False, ai_pick=True, kind="Button", window_title=title).level, "ask")

    def test_destructive_and_outgoing_buttons_still_ask_in_a_normal_app(self):
        title = "Untitled - Notepad"
        self.assertEqual(policy.click_risk(risky=True, ai_pick=True, kind="Button", window_title=title).level, "ask")
        self.assertEqual(policy.click_risk(risky=False, ai_pick=False, kind="Button", window_title=title,
                                           name="Send").level, "ask")  # fmt: skip

    def test_everyday_keys_run_in_a_normal_app_only(self):
        for key in ("enter", "space", "backspace", "ctrl+s", "ctrl+z", "ctrl+v", "ctrl+a", "CTRL+X"):
            self.assertEqual(policy.press_risk(key, after_search_type=False, window_title="Untitled - Notepad").level, "auto", key)
            self.assertEqual(policy.press_risk(key, after_search_type=False, window_title="x.py - Visual Studio Code").level,
                             "ask", key)  # fmt: skip
            self.assertEqual(policy.press_risk(key, after_search_type=False).level, "ask", key)  # unknown window

    def test_closing_and_system_keys_still_ask_in_a_normal_app(self):
        for key in ("alt+f4", "ctrl+w", "win", "delete", "ctrl+shift+delete", "ctrl+p"):
            self.assertEqual(policy.press_risk(key, after_search_type=False, window_title="Untitled - Notepad").level, "ask", key)

    def test_it_can_be_switched_off_and_auto_approve_off_beats_it(self):
        with mock.patch.object(config, "NORMAL_APPS_TRUSTED", False):
            self.assertFalse(policy.normal_app("Untitled - Notepad"))
            self.assertEqual(policy.press_risk("ctrl+s", after_search_type=False, window_title="Untitled - Notepad").level, "ask")
        with mock.patch.object(config, "AUTO_APPROVE_SAFE", False):
            self.assertEqual(policy.press_risk("ctrl+s", after_search_type=False, window_title="Untitled - Notepad").level, "ask")
