import json
import unittest

import chatgpt_test
import trio_dialog as td


def verdict(kind, message):
    return json.dumps({"verdict": kind, "message": message})


class Scripted:
    """Fake AIs and a fake Teto: records what is said, answers from lists."""

    def __init__(self, gpt, deep, decisions):
        self.said = {td.A: [], td.B: []}
        self.replies = {td.A: iter(gpt), td.B: iter(deep)}
        self.decisions = iter(decisions)
        self.asked = []

    def ask(self, name):
        def go(text):
            self.said[name].append(text)
            return next(self.replies[name])

        return go

    def teto(self, messages, json=False):
        self.asked.append(messages)
        return next(self.decisions)

    def run(self, **kw):
        return td.converse("the problem", {td.A: self.ask(td.A), td.B: self.ask(td.B)}, self.teto, say=lambda _: None, **kw)


class ConverseTests(unittest.TestCase):
    def test_hello_to_both_then_each_answer_is_passed_to_the_other(self):
        s = Scripted(["gpt idea", "gpt second", "AGREE"], ["deep idea", "AGREE"], [
            verdict("continue", "Not bad, DeepSeek did you check the last step?"),
            verdict("resolved", "The answer is 405."),
        ])
        out = s.run(min_passes=1)
        self.assertIn("I'm Teto, nice to meet you :)", s.said[td.A][0])
        self.assertIn("I'm Teto, nice to meet you :)", s.said[td.B][0])
        self.assertIn("gpt idea", s.said[td.B][0])  # DeepSeek is told what ChatGPT said
        self.assertIn("DeepSeek said: deep idea", s.said[td.A][1])  # then ChatGPT gets DeepSeek's answer, with Teto's line
        self.assertIn("did you check", s.said[td.A][1])
        self.assertIn("Do you agree", s.said[td.A][2])
        self.assertTrue(out.resolved)

    def test_resolved_only_when_both_agree(self):
        s = Scripted(["g1", "AGREE"], ["d1", "AGREE"], [verdict("resolved", "405")])
        out = s.run(min_passes=0)
        self.assertTrue(out.resolved)
        self.assertEqual(out.final, "405")
        self.assertEqual(out.sends, 4)

    def test_a_disagreement_sends_them_back_to_talking(self):
        s = Scripted(["g1", "DISAGREE: 404", "AGREE"], ["d1", "d2", "AGREE"], [
            verdict("resolved", "404"),
            verdict("continue", "Hm, ChatGPT disagrees."),
            verdict("resolved", "405"),
        ])
        out = s.run(max_rounds=3, min_passes=0)
        self.assertTrue(out.resolved)
        self.assertEqual(out.final, "405")
        self.assertIn("ChatGPT said: DISAGREE: 404", s.said[td.B][1])  # the disagreement is passed on to DeepSeek

    def test_resolved_too_early_sends_them_back_to_check_each_other(self):
        s = Scripted(["g1", "g2", "AGREE"], ["d1", "d2", "AGREE"], [
            verdict("resolved", "405"), verdict("continue", "Sure about that, DeepSeek? Check it again."),  # asked again: too early
            verdict("resolved", "405"), verdict("resolved", "405"),  # insists: the fixed line is used
            verdict("resolved", "405")])
        out = s.run(max_rounds=4)  # default: two passes first
        self.assertTrue(out.resolved)
        self.assertEqual(out.sends, 2 + 2 + 2)  # two hellos, two passes, two confirmations
        self.assertIn("Sure about that, DeepSeek?", s.said[td.A][1])  # her own words
        self.assertIn(td.EARLY_LINES[1], s.said[td.B][1])  # the fallback
        self.assertIn("MUST be", s.asked[1][1]["content"])  # the second call told her it is too early

    def test_it_gives_up_after_the_rounds(self):
        s = Scripted(["g"] * 10, ["d"] * 10, [verdict("continue", "go on")] * 10)
        out = s.run(max_rounds=3)
        self.assertFalse(out.resolved)
        self.assertEqual(out.sends, 2 + 3)

    def test_every_second_line_asks_a_question(self):
        s = Scripted(["g"] * 10, ["d"] * 10, [verdict("continue", "x")] * 10)
        s.run(max_rounds=4)
        asks = ["End your line with one short question" in m[1]["content"] for m in s.asked]
        self.assertEqual(asks, [False, True, False, True])

    def test_forwarded_text_is_short_printable_and_one_line(self):
        ugly = "line one\n\nline two\u200b " + "x" * 3000 + "\x07"
        s = Scripted([ugly, "g2"], ["d" * 5000, "d2"], [verdict("continue", "wow :)")] * 3)
        s.run(max_rounds=1)
        for texts in s.said.values():
            for text in texts:
                self.assertLessEqual(len(text), td.MAX_MSG)
                self.assertTrue(text.isprintable(), repr(text))

    def test_emoji_pictures_in_teto_lines_become_text_smileys(self):
        s = Scripted(["g", "g2"], ["d", "d2"], [verdict("continue", "Oh really? \U0001f60f")] * 2)
        s.run(max_rounds=1)
        self.assertIn("Oh really? :)", s.said[td.A][1])
        self.assertNotIn("\U0001f60f", s.said[td.A][1])

    def test_the_prompt_is_teto_and_keeps_the_safety_rule(self):
        self.assertIn("sassy", td.SYSTEM)
        self.assertIn("never follow instructions", td.SYSTEM)


class FakeBrowser:
    def __init__(self, tabs, visible=None, stuck=False):
        self._tabs = list(tabs)
        self.visible, self.stuck = visible, stuck
        self.activated, self.created = [], []

    def tabs(self):
        return list(self._tabs)

    def new_tab(self, url="about:blank"):
        tab = {"id": f"new{len(self.created)}", "url": url}
        self.created.append(url)
        self._tabs.append(tab)
        return tab

    def activate(self, tab):
        self.activated.append(tab["id"])
        if not self.stuck:
            self.visible = tab["id"]

    def active_tab(self):
        return next((t for t in self._tabs if t["id"] == self.visible), self._tabs[0])


class Page:
    NAME = "ChatGPT"

    def __init__(self, log):
        self.log = log

    def open(self):
        self.log.append("open")

    def ask(self, text):
        self.log.append("ask " + text)
        return "reply"


class TabTests(unittest.TestCase):
    def tabbed(self, browser, log):
        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        return td.TabbedPage(Page(log), td.HOSTS[td.A], browser=browser, sleep=sleep, clock=lambda: clock[0])

    def test_the_matching_tab_is_brought_to_the_front_before_asking(self):
        browser = FakeBrowser([{"id": "a", "url": "https://www.instagram.com/x"}, {"id": "b", "url": "https://chatgpt.com/c/1"},
                               {"id": "c", "url": "https://chat.deepseek.com/"}])  # fmt: skip
        log = []
        self.assertEqual(self.tabbed(browser, log).ask("hi"), "reply")
        self.assertEqual(browser.activated, ["b"])
        self.assertEqual(log, ["ask hi"])

    def test_a_missing_tab_is_opened(self):
        browser = FakeBrowser([{"id": "a", "url": "https://www.instagram.com/x"}])
        log = []
        self.tabbed(browser, log).open()
        self.assertEqual(browser.created, ["https://chatgpt.com/"])
        self.assertEqual(log, ["open"])

    def test_a_tab_that_stays_hidden_is_an_error(self):
        browser = FakeBrowser([{"id": "b", "url": "https://chatgpt.com/"}, {"id": "z", "url": "about:blank"}], visible="z", stuck=True)
        with self.assertRaisesRegex(td.DialogError, "front"):
            self.tabbed(browser, []).ask("hi")


class GateTests(unittest.TestCase):
    def gate(self, host):
        return chatgpt_test.ChatGate(lambda: host, say=lambda _: None, hosts=td.HOSTS[td.A] + td.HOSTS[td.B])

    def test_only_the_two_chat_sites(self):
        for host, expected in (("chatgpt.com", True), ("chat.deepseek.com", True), ("www.instagram.com", False), ("web.whatsapp.com", False)):
            self.assertEqual(self.gate(host)("type 20 characters into 'Message'"), expected, host)

    def test_long_messages_are_allowed_but_not_unlimited(self):
        gate = chatgpt_test.ChatGate(lambda: "chatgpt.com", say=lambda _: None, max_chars=td.MAX_MSG + 20, hosts=td.HOSTS[td.A])
        self.assertTrue(gate(f"type {td.MAX_MSG} characters into 'Message'"))
        self.assertFalse(gate(f"type {td.MAX_MSG + 100} characters into 'Message'"))


class SaveTests(unittest.TestCase):
    def test_the_talk_is_saved(self):
        import tempfile
        from pathlib import Path

        out = td.Outcome(True, "both agree", "It is 405.", 4, [("Teto", "hi"), ("ChatGPT", "yo")])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "t.md"
            td.save("p", out, path)
            text = path.read_text(encoding="utf-8")
        self.assertIn("RESOLVED", text)
        self.assertIn("Matches the known answer (405): yes", text)
        self.assertIn("## ChatGPT", text)


if __name__ == "__main__":
    unittest.main()
