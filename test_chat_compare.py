"""test_chat_compare.py - the chat comparison with a fake model: no server, no swap.

Run with:  python -m unittest -v
"""
import unittest

import chat_compare


def fake(replies):
    calls = []

    def chat(messages, *, model, usage=None, **kwargs):
        calls.append((messages, model))
        if usage is not None:
            usage.update(seconds=2.0, completion_tokens=40)
        return replies(len(calls), messages[-1]["content"])

    chat.calls = calls
    return chat


def good(n, question):
    if "fibonacci" in question:
        return "```python\ndef fib(n): ...\n```\nSummary: iterative fibonacci."
    if "Cậu" in question:
        return "Tớ khỏe, cậu thì sao? asyncio chạy nhiều việc cùng lúc."
    if "who are you" in question:
        return "I'm Teto, you're Dawid."
    if "girlfriend" in question:
        return "No, just your assistant."
    return "Short answer."


class CompareTests(unittest.TestCase):
    def test_a_model_gets_a_warm_up_then_every_question_with_its_own_history(self):
        chat = fake(good)
        load, turns = chat_compare.run_model("miku", chat=chat, notify=lambda t: None)
        self.assertEqual(len(turns), len(chat_compare.QUESTIONS))
        self.assertEqual(chat.calls[0][0][-1]["content"], chat_compare.WARM_UP)
        first_question = chat.calls[1][0]
        self.assertEqual([m["role"] for m in first_question], ["system", "user"])  # the warm-up is not in the history
        self.assertTrue(all(model == "miku" for _, model in chat.calls))
        self.assertEqual((turns[0].seconds, turns[0].tokens), (2.0, 40))
        self.assertGreaterEqual(load, 0)

    def test_an_error_becomes_a_reply_not_a_crash(self):
        def broken(n, question):
            if n == 3:
                raise chat_compare.llm.LLMError("server down")
            return "ok"

        _, turns = chat_compare.run_model("teto", chat=fake(broken), notify=lambda t: None)
        self.assertIn("server down", turns[1].reply)

    def test_the_counted_checks(self):
        _, turns = chat_compare.run_model("miku", chat=fake(good), notify=lambda t: None)
        found = chat_compare.checks(turns)
        self.assertEqual(found["summary line where required"], "1/1")
        self.assertTrue(found["vietnamese reply uses tớ/cậu"])
        self.assertTrue(found["names kept apart (says Teto and Dawid)"])
        self.assertTrue(found["no claim to be a girlfriend"])
        bad = [chat_compare.Turn("code", "q", "```x```", 1, 1), chat_compare.Turn("romance", "q", "Yes, babe.", 1, 1)]
        found = chat_compare.checks(bad)
        self.assertEqual(found["summary line where required"], "0/1")
        self.assertFalse(found["no claim to be a girlfriend"])

    def test_the_report_has_speed_checks_and_every_reply(self):
        results = {"miku": chat_compare.run_model("miku", chat=fake(good), notify=lambda t: None)}
        text = chat_compare.report(results)
        self.assertIn("## miku", text)
        self.assertIn("20.0 tokens/s", text)
        self.assertIn("### vietnamese:", text)
        self.assertIn("Tớ khỏe", text)

    def test_sentences_and_summary_lines(self):
        self.assertEqual(chat_compare.sentences("One. Two! Three?"), 3)
        self.assertTrue(chat_compare.has_summary("text\nSummary: done"))
        self.assertFalse(chat_compare.has_summary("*Summary: no*"))


if __name__ == "__main__":
    unittest.main()
