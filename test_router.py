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

    def test_next_current(self):
        control = route("open soundcloud", current="miku")
        self.assertEqual(next_current("miku", control), "miku")
        chat = route("/neru help", current="miku")
        self.assertEqual(next_current("miku", chat), "neru")


if __name__ == "__main__":
    unittest.main()
