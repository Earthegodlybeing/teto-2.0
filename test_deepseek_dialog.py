import json
import unittest

import chatgpt_dialog as base
import chatgpt_test
import control
import deepseek_dialog as dd
import testbrowser

NEW = '<textarea></textarea><div class="ds-markdown"><p>one</p></div><div class="ds-markdown"><p>two</p><p>more</p></div>'
FALLBACK = '<div class="x-markdown-y">only</div>'


class FakeWeb:
    def __init__(self):
        self.steps = []

    def act(self, step, goal):
        self.steps.append(step)
        return control.Report(True, "ok")


class PageTests(unittest.TestCase):
    def test_it_opens_deepseek_and_reads_with_its_own_script(self):
        web, seen = FakeWeb(), []

        def evaluate(js):
            seen.append(js)
            return json.dumps({"count": 1, "text": "hi", "busy": False})

        page = dd.DeepSeekPage(web, evaluate)
        page.open()
        self.assertEqual(web.steps, ["go to chat.deepseek.com"])
        self.assertEqual(page.state()["count"], 1)
        self.assertIn("ds-markdown", seen[0])

    def test_the_console_line_names_deepseek(self):
        said, calls = [], iter([0, 1, 1, 1, 1, 1, 1, 1])

        def evaluate(js):
            return json.dumps({"count": next(calls, 1), "text": "seven", "busy": False})

        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        page = dd.DeepSeekPage(FakeWeb(), evaluate, clock=lambda: clock[0], sleep=sleep, say=said.append)
        self.assertEqual(page.ask("hi"), "seven")
        self.assertTrue(any("DeepSeek answered" in line for line in said), said)


class GateTests(unittest.TestCase):
    def gate(self, host):
        return chatgpt_test.ChatGate(lambda: host, say=lambda _: None, hosts=dd.HOSTS)

    def test_deepseek_is_yes_and_chatgpt_is_no(self):
        self.assertTrue(self.gate("chat.deepseek.com")("open https://chat.deepseek.com/ in the Teto browser"))
        self.assertFalse(self.gate("chat.deepseek.com")("open https://chatgpt.com/ in the Teto browser"))
        self.assertTrue(self.gate("chat.deepseek.com")("type 20 characters into 'Message DeepSeek'"))
        self.assertFalse(self.gate("chatgpt.com")("type 20 characters into 'Message DeepSeek'"))

    def test_login_buttons_stay_no(self):
        self.assertFalse(self.gate("chat.deepseek.com")("click 'Log in' on 'DeepSeek'"))


class PartnerTests(unittest.TestCase):
    def test_the_partner_is_named_everywhere(self):
        sent = []

        def ask(text):
            sent.append(text)
            return "AGREE" if len(sent) > 1 else "ok that is right"

        replies = iter([json.dumps({"verdict": "resolved", "message": "7 crossings"})])

        def teto(messages, json=False):
            if not json:
                return "idea"
            self.assertNotIn("ChatGPT", messages[0]["content"] + messages[1]["content"])
            return next(replies)

        outcome = base.converse("p", ask, teto, say=lambda _: None, partner="DeepSeek")
        self.assertTrue(outcome.resolved)
        self.assertTrue(all("ChatGPT" not in text for text in sent), sent)
        self.assertIn("DeepSeek", sent[0])
        self.assertEqual({who for who, _ in outcome.turns}, {"Teto", "DeepSeek"})

    def test_long_messages_still_fit_after_the_partner_is_named(self):
        # "ChatGPT" -> "DeepSeek" adds a character: a message cut at the cap must be cut again (it was refused at 701)
        sent = []

        def ask(text):
            sent.append(text)
            return "AGREE"

        final = json.dumps({"verdict": "resolved", "message": "ChatGPT said " + "x" * 900})

        def teto(messages, json=False):
            return final if json else "a long idea " * 60

        outcome = base.converse("p" * 300, ask, teto, say=lambda _: None, partner="DeepSeek")
        self.assertTrue(outcome.resolved)
        self.assertEqual(len(sent), 2)
        self.assertTrue(all(len(text) <= base.MAX_CHARS for text in sent), [len(text) for text in sent])


@unittest.skipUnless(testbrowser.CHROME, "no Chromium found (set TETO_TEST_CHROME)")
class ReadingTests(unittest.TestCase):
    def read(self, html, js=dd.STATE_JS):
        return json.loads(testbrowser.open_page(self, "<body>" + html + "</body>").evaluate(js))

    def test_the_last_message_is_read(self):
        data = self.read(NEW)
        self.assertEqual(data["count"], 2)
        self.assertIn("more", data["text"])
        self.assertFalse(data["busy"])

    def test_the_fallback_selector_works(self):
        self.assertEqual(self.read(FALLBACK)["text"], "only")

    def test_the_diagnostic(self):
        data = self.read(NEW, dd.DIAG_JS)
        self.assertEqual((data["assistant"], data["user"]), (2, 1))


if __name__ == "__main__":
    unittest.main()
