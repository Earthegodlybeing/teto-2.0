import unittest
from types import MappingProxyType

import chatgpt_test
import code_challenge as cc

CODE = "def calc(s):\n    return 0\n"


class Duel:
    """Scripted ChatGPT, DeepSeek and Teto: records every message sent to the two web AIs."""

    def __init__(self, gpt, deep, votes=("TETO", "x")):
        self.said = {cc.A: [], cc.B: []}
        self.replies = {cc.A: iter(gpt), cc.B: iter(deep)}
        self.kinds = []
        self.vote = iter(votes)

    def ask(self, name):
        def go(text):
            self.said[name].append(text)
            return next(self.replies[name])

        return go

    def teto(self, kind, messages):
        self.kinds.append(kind)
        if kind == "vote":
            return next(self.vote)
        return CODE if kind == "code" else "Bold of you to call that finished :) What happens with '--3'?"

    def run(self, **kw):
        return cc.converse("the problem", {cc.A: self.ask(cc.A), cc.B: self.ask(cc.B)}, self.teto, say=lambda _: None, **kw)


class FlatTests(unittest.TestCase):
    def test_line_breaks_become_the_sign_and_indentation_stays(self):
        self.assertEqual(cc.flat("def f(x):\n    if x:\n        return 1\n    return 0", 500),
                         "def f(x): ⏎     if x: ⏎         return 1 ⏎     return 0")  # fmt: skip

    def test_ui_words_blank_lines_tabs_and_odd_characters_are_dropped(self):
        text = "python\nCopy code\n\ndef f():\n\treturn 1\u200b\nDownload\nRun"
        self.assertEqual(cc.flat(text, 500), "def f(): ⏎     return 1")

    def test_a_cut_is_marked_and_within_the_limit(self):
        out = cc.flat("x = 1\n" * 500, 100)
        self.assertLessEqual(len(out), 100)
        self.assertTrue(out.endswith("[cut]"))
        self.assertTrue(out.isprintable())

    def test_no_bug_and_votes_are_read(self):
        self.assertTrue(cc.says_no_bug("NO BUG: it is fine"))
        self.assertTrue(cc.says_no_bug("  no bug - ok"))
        self.assertFalse(cc.says_no_bug("BUG: calc('--3') fails"))
        self.assertFalse(cc.says_no_bug("There is no bug here"))
        self.assertEqual(cc.parse_vote("DEEPSEEK, because it is simpler"), cc.B)
        self.assertEqual(cc.parse_vote("Teto's is best"), cc.T)
        self.assertEqual(cc.parse_vote("ChatGPT"), cc.A)
        self.assertEqual(cc.parse_vote("none"), "")


class MessageTests(unittest.TestCase):
    big = MappingProxyType({cc.A: "a = 1\n" * 900, cc.B: "b = 2\n" * 900, cc.T: "t = 3\n" * 900})

    def test_no_message_is_cut_off_before_its_task_or_over_the_limit(self):
        long_line = "Hmm. " * 400
        for text in (cc.hello_to_chatgpt(cc.PROBLEM), cc.hello_to_deepseek(cc.PROBLEM, {cc.A: self.big[cc.A], cc.T: self.big[cc.T]}),
                     cc.challenge(long_line, cc.A, self.big), cc.challenge(long_line, cc.B, self.big), cc.final_vote(self.big)):  # fmt: skip
            self.assertLessEqual(len(text), cc.MAX_MSG)
            self.assertTrue(text.isprintable())
            self.assertFalse(text.endswith("[cut]"), text[-120:])

    def test_a_challenge_has_the_other_two_solutions_not_the_targets_own(self):
        text = cc.challenge("Prove it :)", cc.A, {cc.A: "mine = 1", cc.B: "deep = 2", cc.T: "teto = 3"})
        self.assertIn("deep = 2", text)
        self.assertIn("teto = 3", text)
        self.assertNotIn("mine = 1", text)
        self.assertIn("BUG:", text)

    def test_the_vote_message_ends_with_the_question(self):
        self.assertIn("Which ONE is the best", cc.final_vote(MessageTests.big)[-250:])

    def test_teto_may_say_about_eighty_words(self):
        self.assertGreaterEqual(cc.LINE, 600)
        self.assertIn("under 80 words", cc.SYSTEM_LINE)
        long_line = "word " * 120  # 600 characters
        self.assertIn("word word word", cc.challenge(long_line, cc.A, {cc.B: "x", cc.T: "y"}))

    def test_emoji_pictures_in_teto_lines_become_text_smileys(self):
        text = cc.challenge("Nope \U0001f60f", cc.A, {cc.B: "x", cc.T: "y"})
        self.assertIn("Nope :)", text)
        self.assertNotIn("\U0001f60f", text)


class ConverseTests(unittest.TestCase):
    def test_hellos_then_rounds_then_a_vote_and_a_winner(self):
        d = Duel([CODE + "first", "BUG: x\ncode", "NO BUG: ok", "DEEPSEEK it is"], [CODE + "second", "NO BUG: fine", "NO BUG: fine", "TETO"], votes=("DEEPSEEK",))
        out = d.run(max_rounds=3)
        self.assertTrue(out.resolved)
        self.assertEqual(out.winner, cc.B)
        self.assertIn("I'm Teto, nice to meet you :)", d.said[cc.A][0])
        self.assertIn("I'm Teto, nice to meet you :)", d.said[cc.B][0])
        self.assertIn("first", d.said[cc.B][0])  # DeepSeek sees ChatGPT's first solution
        self.assertEqual(out.votes, {cc.A: cc.B, cc.B: cc.T, cc.T: cc.B})

    def test_both_no_bug_ends_the_challenge_early(self):
        d = Duel(["code", "NO BUG: ok", "TETO"], ["code", "NO BUG: ok", "TETO"], votes=("TETO",))
        out = d.run(max_rounds=3)
        self.assertEqual(out.sends, 2 + 2 + 2)  # hellos, one round, votes
        self.assertEqual(out.winner, cc.T)

    def test_it_stops_after_the_rounds_when_there_is_always_a_bug(self):
        d = Duel(["c"] + ["BUG: y"] * 2 + ["TETO"], ["c"] + ["BUG: z"] * 2 + ["TETO"], votes=("TETO",))
        out = d.run(max_rounds=2)
        self.assertEqual(out.sends, 2 + 4 + 2)

    def test_every_second_line_asks_a_question(self):
        d = Duel(["c", "BUG", "BUG", "BUG", "TETO"], ["c", "BUG", "BUG", "BUG", "TETO"], votes=("TETO",))
        asked = []
        original = d.teto

        def teto(kind, messages):
            if kind == "line":
                asked.append("End with one short question" in messages[1]["content"])
            return original(kind, messages)

        cc.converse("p", {cc.A: d.ask(cc.A), cc.B: d.ask(cc.B)}, teto, max_rounds=2, say=lambda _: None)
        self.assertEqual(asked, [False, True, False, True])

    def test_no_majority_is_not_resolved(self):
        d = Duel(["c", "NO BUG", "CHATGPT"], ["c", "NO BUG", "DEEPSEEK"], votes=("TETO",))
        out = d.run(max_rounds=1)
        self.assertFalse(out.resolved)
        self.assertEqual(out.winner, "")

    def test_a_vote_with_no_name_does_not_count(self):
        d = Duel(["c", "NO BUG", "I do not know"], ["c", "NO BUG", "dunno"], votes=("TETO",))
        out = d.run(max_rounds=1)
        self.assertFalse(out.resolved)

    def test_the_last_replies_are_kept_raw_for_testing_afterwards(self):
        d = Duel(["c", "NO BUG:\ndef calc(s):\n    return 1", "CHATGPT"], ["c", "NO BUG: fine", "CHATGPT"], votes=("CHATGPT",))
        out = d.run(max_rounds=1)
        self.assertIn("\n    return 1", out.solutions[cc.A])  # real line breaks and indentation


class VoteAndCodeTests(unittest.TestCase):
    def test_nobody_may_vote_for_themselves(self):
        d = Duel(["c", "NO BUG", "CHATGPT"], ["c", "NO BUG", "CHATGPT"], votes=("TETO",))
        out = d.run(max_rounds=1)
        self.assertEqual(out.votes, {cc.A: "", cc.B: cc.A, cc.T: ""})
        self.assertFalse(out.resolved)  # one valid vote is no majority

    def test_the_vote_message_tells_each_ai_not_to_pick_itself(self):
        self.assertIn("NOT vote for your own", cc.final_vote({cc.A: "x"}, cc.A))
        self.assertNotIn("NOT vote", cc.final_vote({cc.A: "x"}))

    def test_extract_code_drops_the_chat_prose_around_the_function(self):
        text = "BUG: none.\n\nPython\nRun\ndef calc(s):\n    a = 1\n\n    return a\n\nTL;DR: fine \u2192 ok."
        self.assertEqual(cc.extract_code(text), "def calc(s):\n    a = 1\n\n    return a")
        self.assertEqual(cc.extract_code("no code here"), "no code here")


class StateAndPatienceTests(unittest.TestCase):
    def test_the_talk_so_far_survives_a_failing_page(self):
        d = Duel([CODE] * 10, [CODE] * 10)
        state = {}

        def broken(text):
            raise RuntimeError("page died")

        asks = {cc.A: d.ask(cc.A), cc.B: broken}
        with self.assertRaises(RuntimeError):
            cc.converse("p", asks, d.teto, say=lambda _: None, state=state)
        self.assertTrue(state["turns"])
        self.assertTrue(state["solutions"])

    def test_a_reply_is_found_by_its_changed_text_even_when_the_count_stays(self):
        page = FakePage([{"count": 2, "text": "old", "busy": False}, {"count": 2, "text": "new reply", "busy": False}])
        self.assertEqual(cc.patient(page, 360.0, 25.0).ask("hi"), "new reply")
        self.assertEqual(page.pressed, 0)
        self.assertEqual(page.sent, ["hi"])

    def test_the_chat_is_scrolled_down_before_every_look_and_a_failing_scroll_is_ignored(self):
        page = FakePage([{"count": 2, "text": "old", "busy": False}, {"count": 3, "text": "new", "busy": False}])
        page.scroll_fails = True
        self.assertEqual(cc.patient(page, 360.0, 25.0).ask("hi"), "new")
        self.assertGreaterEqual(page.scrolls, 3)

    def test_it_waits_while_the_page_is_busy_and_for_the_text_to_settle(self):
        busy = {"count": 3, "text": "par", "busy": True}
        page = FakePage([{"count": 2, "text": "old", "busy": False}, busy, busy, {"count": 3, "text": "full", "busy": False}])
        self.assertEqual(cc.patient(page, 360.0, 25.0).ask("hi"), "full")

    def test_enter_is_pressed_once_more_when_nothing_starts(self):
        page = FakePage([{"count": 2, "text": "old", "busy": False}] * 30 + [{"count": 3, "text": "answer", "busy": False}])
        self.assertEqual(cc.patient(page, 360.0, 25.0).ask("hi"), "answer")
        self.assertEqual(page.pressed, 1)

    def test_a_failing_second_enter_is_an_error(self):
        page = FakePage([{"count": 2, "text": "old", "busy": False}], press_ok=False)
        with self.assertRaises(cc.base.DialogError):
            cc.patient(page, 360.0, 25.0).ask("hi")

    def test_the_timeout_error_names_the_partner(self):
        page = FakePage([{"count": 2, "text": "old", "busy": False}])
        with self.assertRaises(cc.base.DialogError) as caught:
            cc.patient(page, 40.0, 25.0).ask("hi")
        self.assertIn("DeepSeek", str(caught.exception))
        self.assertEqual(page.pressed, 1)


class FakePage:
    NAME = "DeepSeek"

    def __init__(self, states, press_ok=True):
        self.states, self.press_ok = list(states), press_ok
        self.sent, self.pressed, self.now, self.scrolls, self.scroll_fails = [], 0, 0.0, 0, False

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def say(self, text):
        pass

    def state(self):
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def send(self, text):
        self.sent.append(text)

    def evaluate(self, js):
        self.scrolls += 1
        if self.scroll_fails:
            raise cc.cdp.CDPError("changing")
        return "1"

    def diagnose(self):
        return "url=x"

    def _act(self, step):
        self.pressed += 1
        return type("R", (), {"ok": self.press_ok, "message": "no"})()


class GateAndSaveTests(unittest.TestCase):
    def test_long_messages_are_allowed_up_to_the_limit_on_the_two_sites_only(self):
        from trio_dialog import HOSTS

        gate = chatgpt_test.ChatGate(lambda: "chat.deepseek.com", say=lambda _: None, max_chars=cc.MAX_MSG + 20, hosts=HOSTS[cc.A] + HOSTS[cc.B])
        self.assertTrue(gate(f"type {cc.MAX_MSG} characters into 'Message DeepSeek'"))
        self.assertFalse(gate(f"type {cc.MAX_MSG + 500} characters into 'Message DeepSeek'"))
        other = chatgpt_test.ChatGate(lambda: "www.instagram.com", say=lambda _: None, max_chars=cc.MAX_MSG + 20, hosts=HOSTS[cc.A] + HOSTS[cc.B])
        self.assertFalse(other("type 20 characters into 'Message'"))

    def test_the_talk_is_saved_with_every_final_solution(self):
        import tempfile
        from pathlib import Path

        out = cc.Outcome(True, "TETO wins with 2 votes", cc.T, {cc.A: cc.T}, {cc.A: "def calc(s):\n    return 1"}, 6, [("Teto", "hi")])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "c.md"
            cc.save("p", out, path)
            text = path.read_text(encoding="utf-8")
        self.assertIn("RESOLVED", text)
        self.assertIn("## FINAL SOLUTION of ChatGPT", text)
        self.assertIn("    return 1", text)


if __name__ == "__main__":
    unittest.main()
