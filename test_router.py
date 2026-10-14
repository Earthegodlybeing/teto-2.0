"""test_router.py - pure logic, no server needed.

Run with:  python -m unittest -v
"""
import unittest

from router import next_current, route


class RouterTests(unittest.TestCase):
    def test_explicit_persona_commands(self):
        for cmd in ("teto", "miku", "neru"):
            r = route(f"/{cmd} hello there", current="teto")
            got = (r.persona, r.mode, r.text, r.reason)
            self.assertEqual(got, (cmd, "chat", "hello there", "explicit"))

    def test_command_is_case_insensitive_and_may_be_bare(self):
        r = route("/MIKU", current="teto")
        self.assertEqual((r.persona, r.text, r.reason), ("miku", "", "explicit"))

    def test_unknown_slash_is_normal_text(self):
        r = route("/home/user is a path", current="teto")
        self.assertEqual((r.persona, r.reason), ("teto", "default"))

    def test_do_is_control(self):
        r = route("/do open soundcloud", current="miku")
        got = (r.persona, r.mode, r.text, r.reason)
        self.assertEqual(got, ("teto", "control", "open soundcloud", "explicit"))

    def test_control_verbs(self):
        texts = ("open soundcloud", "Click the start button", "please close this window")
        for text in texts:
            with self.subTest(text=text):
                r = route(text, current="miku")
                self.assertEqual((r.persona, r.mode, r.reason), ("teto", "control", "control"))

    def test_polite_forms_are_control(self):
        texts = (
            "can you open file explorer?",
            "Hey Teto, could you click Start",
            "please scroll down",
            "can you type (33887318) on my pc?",
            "go to youtube",
        )
        for text in texts:
            with self.subTest(text=text):
                r = route(text, current="miku")
                self.assertEqual((r.persona, r.mode, r.reason), ("teto", "control", "control"))

    def test_window_scoped_requests_are_control_and_keep_the_persona(self):
        for text in (
            "in opera, click the search box",
            "In Opera: click new tab",
            "on my pc, open youtube",
            "in vs code, please click the git tab",
            "hey teto, in explorer, open downloads",
        ):
            with self.subTest(text=text):
                result = route(text, current="miku")
                self.assertEqual((result.persona, result.mode), ("teto", "control"))
                self.assertEqual(next_current("miku", result), "miku")

    def test_in_sentences_that_are_not_control_stay_chat(self):
        for text in ("in python, how do I sort a list?", "in my opinion, click is overrated",
                     "in opera the search box is odd"):  # fmt: skip
            with self.subTest(text=text):
                self.assertEqual(route(text, current="teto").mode, "chat")

    def test_any_request_inside_a_known_app_is_control(self):
        for text in (
            "in opera, search youtube for lo-fi and play the first result",
            "In Chrome: find a cheap keyboard",
            "hey teto, in vs code, open the git tab",
            "in explorer, show me my downloads",
        ):
            with self.subTest(text=text):
                result = route(text, current="miku")
                self.assertEqual((result.persona, result.mode), ("teto", "control"))

    def test_a_forgotten_comma_after_the_app_name_still_routes_to_control(self):
        # the real failure: it went to chat and Miku lectured about Puppeteer
        text = "in opera open instagram and text knoxy :3 ( i love you ) then send"
        result = route(text, current="miku")
        self.assertEqual((result.persona, result.mode), ("teto", "control"))
        self.assertEqual(result.text, "in opera, open instagram and text knoxy :3 ( i love you ) then send")
        self.assertEqual(route("/agent in opera search youtube for lo-fi").text, "in opera, search youtube for lo-fi")
        self.assertEqual(route("in Chrome find a cheap keyboard").mode, "control")

    def test_a_missing_comma_does_not_turn_chat_into_control(self):
        for text in ("in opera the search box is odd", "in opera how do I clear my cache?",
                     "in python search for the item", "in my opinion search is slow"):  # fmt: skip
            with self.subTest(text=text):
                self.assertEqual(route(text, current="teto").mode, "chat")

    def test_questions_and_unknown_apps_stay_chat(self):
        for text in (
            "in opera, how do I clear my cache?",
            "in vs code, what does this function do?",   # code talk too
            "in python, search for the item",
            "in my opinion, search is slow",
        ):
            with self.subTest(text=text):
                self.assertEqual(route(text, current="teto").mode, "chat")

    def test_agent_command_is_its_own_mode_and_keeps_the_persona(self):
        result = route("/agent in opera, search youtube for lo-fi", current="miku")
        self.assertEqual((result.persona, result.mode), ("teto", "agent"))
        self.assertEqual(result.text, "in opera, search youtube for lo-fi")
        self.assertEqual(next_current("miku", result), "miku")
        self.assertEqual(route("/agent").text, "")

    def test_polite_questions_are_still_chat(self):
        for text in ("can you explain this traceback?", "could you help me plan my week"):
            with self.subTest(text=text):
                self.assertEqual(route(text, current="teto").mode, "chat")

    def test_open_with_code_talk_is_not_control(self):
        r = route("open main.py and fix the bug", current="teto")
        self.assertEqual((r.persona, r.mode, r.reason), ("miku", "chat", "keyword"))

    def test_code_signals_go_to_miku_from_teto(self):
        texts = (
            "here is my traceback",
            "```print(1)```",
            "why does ruff complain?",
            "edit agents.py",
        )
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(route(text, current="teto").persona, "miku")

    def test_plain_chat_stays_on_teto(self):
        r = route("hey, how's it going?", current="teto")
        self.assertEqual((r.persona, r.mode, r.reason), ("teto", "chat", "default"))

    def test_sticky_on_other_personas(self):
        for current in ("miku", "neru"):
            with self.subTest(current=current):
                for text in ("thanks, that works", "here is a traceback"):
                    r = route(text, current=current)
                    self.assertEqual((r.persona, r.reason), (current, "sticky"))

    def test_neru_is_never_automatic(self):
        for text in ("this is a really hard deadlock bug", "think hard"):
            self.assertNotEqual(route(text, current="teto").persona, "neru")

    def test_plain_english_browser_request_becomes_an_agent_goal(self):
        text = "can you get in opera then open instagram , click messages then text [ knoxy :3 ] hi?"
        for current in ("teto", "miku"):
            r = route(text, current=current)
            self.assertEqual((r.persona, r.mode, r.reason), ("teto", "agent", "natural"))
            self.assertTrue(r.text.startswith("in opera, "))
            self.assertEqual(next_current(current, r), current)

    def test_a_known_site_alone_goes_to_the_teto_browser(self):
        for text in (
            "hey teto, text knoxy on instagram",
            "play lo-fi on youtube",
            "can you search github for rvc",
            "please watch something on twitch",
            "I want you to message knoxy on instagram",
        ):
            r = route(text, current="miku")
            self.assertEqual((r.mode, r.reason), ("agent", "natural"), text)
            self.assertTrue(r.text.startswith("in teto browser, "), text)

    def test_statements_questions_and_code_talk_stay_chat(self):
        for text in (
            "I like to play valorant, use my browser sometimes",
            "my browser keeps trying to open instagram",
            "the search on youtube is bad",
            "how do I open opera in dark mode",
            "what is the best browser, opera or firefox",
            "opera gx is nice",
            "can you tell me why instagram is slow",
            "find me a recipe, claude",
            "can you debug my python script that opens opera",
        ):
            self.assertNotEqual(route(text, current="teto").mode, "agent", text)

    def test_next_current(self):
        control = route("open soundcloud", current="miku")
        self.assertEqual(next_current("miku", control), "miku")
        chat = route("/neru help", current="miku")
        self.assertEqual(next_current("miku", chat), "neru")


if __name__ == "__main__":
    unittest.main()
