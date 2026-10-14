"""test_chain.py - a fake chat function, no server.

Run with:  python -m unittest -v
"""
import unittest

import chain
import config
import llm


def fake(reply):
    calls = []

    def chat(messages, **kwargs):
        calls.append((messages, kwargs))
        if isinstance(reply, Exception):
            raise reply
        return reply

    chat.calls = calls
    return chat


class ParseTests(unittest.TestCase):
    def test_plain_and_fenced_json(self):
        self.assertEqual(chain.parse_steps('{"steps": ["go to youtube"]}'), ["go to youtube"])
        self.assertEqual(chain.parse_steps('Sure:\n```json\n{"steps": [" a ", ""]}\n```'), ["a"])

    def test_bad_replies(self):
        for reply in ("no json here", '{"steps": "nope"}', '{"steps": [1, 2]}', "{}", "{bad json}"):
            with self.subTest(reply=reply), self.assertRaises(chain.PlanError):
                chain.parse_steps(reply)


class PlanTests(unittest.TestCase):
    def test_a_good_plan_is_returned_and_the_call_is_constrained(self):
        chat = fake('{"steps": ["go to youtube", "click the search box", "type lo-fi", "press enter"]}')
        steps = chain.plan("search youtube for lo-fi", chat=chat)
        self.assertEqual(len(steps), 4)
        messages, kwargs = chat.calls[0]
        self.assertEqual(messages[1]["content"], "search youtube for lo-fi")
        self.assertEqual(kwargs["model"], config.PICKER_MODEL)
        self.assertEqual(kwargs["temperature"], 0.0)
        self.assertEqual(kwargs["json_schema"], chain.SCHEMA)
        self.assertGreaterEqual(kwargs["max_tokens"], 1024)
        self.assertNotIn("screen", messages[1]["content"])  # only the request, never the screen

    def test_a_window_prefix_is_applied_by_code_not_by_the_model(self):
        chat = fake('{"steps": ["go to youtube", "click the search box", "type lo-fi", "press enter"]}')
        steps = chain.plan("in opera, search youtube for lo-fi", chat=chat)
        self.assertEqual(
            steps,
            ["go to youtube", "in opera, click the search box", "type lo-fi", "press enter"],
        )
        self.assertEqual(chat.calls[0][0][1]["content"], "search youtube for lo-fi")  # prefix removed

    def test_my_pc_prefix_adds_no_window(self):
        chat = fake('{"steps": ["open settings"]}')
        self.assertEqual(chain.plan("on my pc, open settings", chat=chat), ["open settings"])

    def test_empty_plan_means_not_doable(self):
        self.assertEqual(chain.plan("tell me a joke", chat=fake('{"steps": []}')), [])

    def test_a_step_we_do_not_understand_rejects_the_whole_plan(self):
        chat = fake('{"steps": ["go to youtube", "format the hard drive"]}')
        with self.assertRaises(chain.PlanError) as ctx:
            chain.plan("x", chat=chat)
        self.assertIn("format the hard drive", str(ctx.exception))

    def test_too_many_steps_are_rejected(self):
        many = ", ".join('"press tab"' for _ in range(config.CHAIN_MAX_STEPS + 1))
        with self.assertRaises(chain.PlanError):
            chain.plan("x", chat=fake('{"steps": [' + many + "]}"))

    def test_model_errors_propagate(self):
        with self.assertRaises(llm.LLMError):
            chain.plan("x", chat=fake(llm.LLMError("down")))


if __name__ == "__main__":
    unittest.main()
