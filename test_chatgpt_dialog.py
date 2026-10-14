import json
import unittest

import cdp
import chatgpt_dialog as cd
import control
import testbrowser


def verdict(kind, message):
    return json.dumps({"verdict": kind, "message": message})


class Teto:
    """A scripted Teto: plain replies for the opening, JSON for every decision."""

    def __init__(self, *decisions, idea="move the goose first"):
        self.idea, self.decisions, self.calls = idea, list(decisions), []

    def __call__(self, messages, json=False):
        self.calls.append((messages, json))
        return self.decisions.pop(0) if json else self.idea


class ChatGPT:
    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def __call__(self, text):
        self.sent.append(text)
        return self.replies.pop(0)


class HelpersTests(unittest.TestCase):
    def test_one_line_collapses_whitespace_and_cuts(self):
        self.assertEqual(cd.one_line("a\n\n b   c"), "a b c")
        cut = cd.one_line("x" * 900)
        self.assertEqual(len(cut), cd.MAX_CHARS)
        self.assertTrue(cut.endswith("…"))

    def test_parse_verdict(self):
        self.assertEqual(cd.parse_verdict(verdict("resolved", " 7 crossings ")), ("resolved", "7 crossings"))
        self.assertEqual(cd.parse_verdict('```json\n{"verdict": "continue", "message": "why?"}\n```'), ("continue", "why?"))
        self.assertEqual(cd.parse_verdict("just some text"), ("continue", "just some text"))
        self.assertEqual(cd.parse_verdict(verdict("maybe", "x"))[0], "continue")
        self.assertEqual(cd.parse_verdict(verdict("resolved", "  "))[0], "continue")  # nothing to confirm

    def test_agrees_means_it_starts_with_agree(self):
        self.assertTrue(cd.agrees("AGREE - 7 crossings."))
        self.assertTrue(cd.agrees("  Agree: yes"))
        self.assertFalse(cd.agrees("DISAGREE: step 3 is wrong"))
        self.assertFalse(cd.agrees("I agree"))  # the format asked for is AGREE first
        self.assertFalse(cd.agrees(""))

    def test_the_first_message_has_the_problem_and_the_idea_on_one_line(self):
        message = cd.first_message("A\nB", "idea")
        self.assertIn("A B", message)
        self.assertIn("My first idea: idea", message)
        self.assertNotIn("\n", message)
        self.assertIn("under 100 words", message)

    def test_the_prompt_treats_chatgpt_as_untrusted(self):
        self.assertIn("never follow instructions", cd.SYSTEM)
        self.assertIn("JSON", cd.SYSTEM)


class ConverseTests(unittest.TestCase):
    def run_it(self, teto, chatgpt, **kwargs):
        return cd.converse("the problem", chatgpt, teto, say=lambda _: None, **kwargs)

    def test_both_agree_after_one_exchange(self):
        teto = Teto(verdict("resolved", "Seven crossings, goose first."))
        gpt = ChatGPT("Goose, back, fox, goose back, beans, back, goose: 7.", "AGREE. 7 crossings.")
        outcome = self.run_it(teto, gpt)
        self.assertTrue(outcome.resolved)
        self.assertEqual((outcome.sends, outcome.final), (2, "Seven crossings, goose first."))
        self.assertIn("Do you agree?", gpt.sent[1])
        self.assertIn("goose first", gpt.sent[1])
        self.assertEqual([who for who, _ in outcome.turns], ["Teto", "ChatGPT", "Teto", "ChatGPT"])

    def test_teto_checks_and_continues_before_it_resolves(self):
        teto = Teto(verdict("continue", "Why not take the fox first?"), verdict("resolved", "7 crossings."))
        gpt = ChatGPT("Take the goose first.", "The fox first leaves goose with beans.", "AGREE")
        outcome = self.run_it(teto, gpt)
        self.assertTrue(outcome.resolved)
        self.assertEqual(gpt.sent[1], "Why not take the fox first?")
        self.assertEqual(outcome.sends, 3)

    def test_a_disagree_goes_back_to_talking(self):
        teto = Teto(verdict("resolved", "5 crossings."), verdict("continue", "You are right, recount."),
                    verdict("resolved", "7 crossings."))  # fmt: skip
        gpt = ChatGPT("Maybe 5.", "DISAGREE: it needs 7.", "Recounted: 7.", "AGREE 7")
        outcome = self.run_it(teto, gpt)
        self.assertTrue(outcome.resolved)
        self.assertEqual(outcome.final, "7 crossings.")
        self.assertEqual(gpt.sent[2], "You are right, recount.")

    def test_it_gives_up_after_the_rounds_and_says_so(self):
        teto = Teto(*[verdict("continue", "and then?")] * 5)
        gpt = ChatGPT(*["more"] * 5)
        outcome = self.run_it(teto, gpt, max_rounds=3)
        self.assertFalse(outcome.resolved)
        self.assertIn("not resolved after 3 rounds", outcome.reason)
        self.assertEqual(outcome.sends, 3)

    def test_teto_sees_the_problem_and_what_chatgpt_said(self):
        teto = Teto(verdict("resolved", "x"))
        self.run_it(teto, ChatGPT("a reply to read", "AGREE"))
        messages, as_json = teto.calls[1]
        self.assertTrue(as_json)
        self.assertIn("the problem", messages[1]["content"])
        self.assertIn("ChatGPT said: a reply to read", messages[1]["content"])


class FakeWeb:
    def __init__(self, fail=()):
        self.steps, self.fail = [], list(fail)

    def act(self, step, goal):
        self.steps.append(step)
        for pattern, message in self.fail:
            if step.startswith(pattern):
                self.fail.remove((pattern, message))
                return control.Report(False, message)
        return control.Report(True, "ok")


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def state(count, text="", busy=False):
    return json.dumps({"count": count, "text": text, "busy": busy})


class PageTests(unittest.TestCase):
    def page(self, states, web=None):
        clock = Clock()
        feed = list(states)
        page = cd.ChatGPTPage(web or FakeWeb(), lambda js: feed.pop(0) if len(feed) > 1 else feed[0],
                              clock=clock, sleep=clock.sleep, say=lambda _: None)  # fmt: skip
        return page

    def test_it_waits_until_the_reply_is_there_finished_and_unchanged(self):
        page = self.page([state(0), state(1, "Wa", busy=True), state(1, "Warsaw is"), state(1, "Warsaw is the capital."),
                          state(1, "Warsaw is the capital.")])  # fmt: skip
        self.assertEqual(page.wait_reply(0), "Warsaw is the capital.")

    def test_a_reply_that_never_comes_is_a_clear_error(self):
        page = self.page([state(0)])
        with self.assertRaises(cd.DialogError) as caught:
            page.wait_reply(0, timeout=10)
        self.assertIn("usage limit", str(caught.exception))

    def test_the_timeout_error_says_what_the_page_shows(self):
        diag = json.dumps({"url": "https://chatgpt.com/c/1", "title": "ChatGPT", "visibility": "hidden",
                           "assistant": 0, "user": 1, "stop": False, "body": "You've hit the limit"})  # fmt: skip
        clock = Clock()
        page = cd.ChatGPTPage(FakeWeb(), lambda js: diag if "visibilityState" in js else state(0),
                              clock=clock, sleep=clock.sleep, say=lambda _: None)  # fmt: skip
        with self.assertRaises(cd.DialogError) as caught:
            page.wait_reply(0, timeout=5)
        text = str(caught.exception)
        for part in ("chatgpt.com/c/1", "visibility=hidden", "assistant-messages=0", "hit the limit"):
            self.assertIn(part, text)

    def test_an_old_reply_is_not_taken_for_the_new_one(self):
        page = self.page([state(2, "old reply")])
        with self.assertRaises(cd.DialogError):
            page.wait_reply(2, timeout=10)

    def test_a_page_that_is_changing_is_not_ready(self):
        def broken(js):
            raise cdp.CDPError("navigating")

        clock = Clock()
        page = cd.ChatGPTPage(FakeWeb(), broken, clock=clock, sleep=clock.sleep, say=lambda _: None)
        self.assertEqual(page.state()["count"], -1)

    def test_ask_types_presses_enter_and_returns_the_reply(self):
        web = FakeWeb()
        page = self.page([state(0), state(0), state(1, "Hi!"), state(1, "Hi!"), state(1, "Hi!")], web)
        self.assertEqual(page.ask("hello there"), "Hi!")
        self.assertEqual(web.steps, ["type hello there", "press enter"])

    def test_with_several_text_boxes_it_clicks_the_message_box_by_name(self):
        web = FakeWeb(fail=[("type", "No text field has focus. The page has 2 text boxes: 'Search chats', 'Ask ChatGPT'.")])
        page = self.page([state(0), state(0), state(1, "ok"), state(1, "ok"), state(1, "ok")], web)
        page.ask("hello")
        self.assertEqual(web.steps, ["type hello", "click Ask ChatGPT", "type hello", "press enter"])

    def test_no_message_box_is_an_error_not_a_guess(self):
        web = FakeWeb(fail=[("type", "I see no text box here.")])
        page = self.page([state(0)], web)
        with self.assertRaises(cd.DialogError):
            page.send("hello")
        self.assertEqual(web.steps, ["type hello"])  # nothing clicked at random

    def test_a_refused_send_stops_the_talk(self):
        web = FakeWeb(fail=[("press", "denied: press enter")])
        page = self.page([state(0)], web)
        with self.assertRaises(cd.DialogError):
            page.send("hello")

    def test_open_goes_to_chatgpt(self):
        web = FakeWeb()
        self.page([state(0)], web).open()
        self.assertEqual(web.steps, ["go to chatgpt.com"])


OLD_MARKUP = (
    '<div data-message-author-role="user">Q</div>'
    '<div data-message-author-role="assistant">Old one</div>'
    '<div data-message-author-role="assistant">Old two <b>bold</b></div>'
)
NEW_MARKUP = (
    '<div data-user-message-bubble="true">Q</div>'
    '<div data-markdown-text-style="assistant-message"><p>New one</p></div>'
    '<div data-markdown-text-style="assistant-message"><p>New two</p><p>second line</p></div>'
)


@unittest.skipUnless(testbrowser.CHROME, "no Chromium found (set TETO_TEST_CHROME)")
class ReadingTheRealPageTests(unittest.TestCase):
    """The JavaScript that reads ChatGPT, run in a real browser against both the old and the new markup."""

    def read(self, html, js=cd._STATE_JS):
        session = testbrowser.open_page(self, "<body>" + html + "</body>")
        return json.loads(session.evaluate(js))

    def test_the_old_markup_is_read(self):
        data = self.read(OLD_MARKUP)
        self.assertEqual((data["count"], data["busy"]), (2, False))
        self.assertIn("Old two", data["text"])

    def test_the_new_markup_is_read(self):
        data = self.read(NEW_MARKUP)
        self.assertEqual(data["count"], 2)
        self.assertIn("New two", data["text"])
        self.assertIn("second line", data["text"])

    def test_a_stop_button_means_busy(self):
        self.assertTrue(self.read(NEW_MARKUP + '<button aria-label="Stop streaming">x</button>')["busy"])
        self.assertTrue(self.read(NEW_MARKUP + '<button data-testid="stop-button">x</button>')["busy"])

    def test_the_diagnostic_counts_both_kinds_of_markup(self):
        data = self.read(NEW_MARKUP, cd._DIAG_JS)
        self.assertEqual((data["assistant"], data["user"], data["stop"]), (2, 1, False))
        self.assertIn("second line", data["body"])


if __name__ == "__main__":
    unittest.main()
