"""test_picker.py - the model tier with a fake chat function (no LM Studio needed).

Run with:  python -m unittest -v
"""
import logging
import unittest

import config
import llm
import picker
from screen import Element

ELEMENTS = [
    Element(1, "Source Control (Ctrl+Shift+G)", "TabItem", (0, 0, 10, 10)),
    Element(2, "Extensions (Ctrl+Shift+X)", "TabItem", (10, 0, 20, 10)),
    Element(3, "Close", "Button", (20, 0, 30, 10)),
]


class Recorder:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def __call__(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        return self.reply


class PickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The tests feed it garbage on purpose; keep the expected warnings out of the output
        # (assertLogs still captures them).
        cls.old_level = logging.getLogger("picker").level
        logging.getLogger("picker").setLevel(logging.CRITICAL)

    @classmethod
    def tearDownClass(cls):
        logging.getLogger("picker").setLevel(cls.old_level)

    def test_returns_the_chosen_element(self):
        chat = Recorder('{"id": 2}')
        found = picker.pick("the plugins tab", ELEMENTS, chat=chat)
        self.assertEqual(found, ELEMENTS[1])

    def test_request_carries_the_list_target_and_settings(self):
        chat = Recorder('{"id": 1}')
        picker.pick("the git tab", ELEMENTS, chat=chat)
        messages, kwargs = chat.calls[0]
        self.assertEqual(messages[0]["content"], picker.SYSTEM_TEXT)
        self.assertIn("1: TabItem 'Source Control (Ctrl+Shift+G)'", messages[1]["content"])
        self.assertIn("the git tab", messages[1]["content"])
        self.assertEqual(kwargs["model"], config.PICKER_MODEL)
        self.assertEqual(kwargs["temperature"], 0.0)
        self.assertEqual(kwargs["json_schema"], picker.CHOICE_SCHEMA)
        self.assertGreaterEqual(kwargs["max_tokens"], 1024)

    def test_zero_unlisted_and_garbage_answers_mean_none(self):
        for reply in ('{"id": 0}', '{"id": 99}', '{"id": "2"}', "no idea", "{}"):
            with self.subTest(reply=reply):
                self.assertIsNone(picker.pick("x", ELEMENTS, chat=Recorder(reply)))

    def test_an_id_that_was_not_shown_is_rejected(self):
        many = [Element(i, f"n{i}", "Button", (0, 0, 9, 9)) for i in range(1, 260)]
        chat = Recorder('{"id": 250}')  # exists on screen, but past the 200 shown
        self.assertIsNone(picker.pick("x", many, chat=chat))
        listing = chat.calls[0][0][1]["content"]
        self.assertIn("200: Button", listing)
        self.assertNotIn("201: Button", listing)

    def test_unusable_replies_and_unlisted_ids_are_logged(self):
        with self.assertLogs("picker", level="WARNING") as logs:
            picker.pick("x", ELEMENTS, chat=Recorder("hmm, maybe the second"))
        self.assertIn("unusable reply", logs.output[0])
        with self.assertLogs("picker", level="WARNING") as logs:
            picker.pick("x", ELEMENTS, chat=Recorder('{"id": 99}'))
        self.assertIn("#99", logs.output[0])

    def test_saying_none_is_not_a_warning(self):
        with self.assertNoLogs("picker", level="WARNING"):
            picker.pick("x", ELEMENTS, chat=Recorder('{"id": 0}'))

    def test_nothing_to_choose_from_skips_the_model(self):
        chat = Recorder('{"id": 1}')
        self.assertIsNone(picker.pick("x", [], chat=chat))
        self.assertEqual(chat.calls, [])

    def test_model_errors_propagate(self):
        def broken(messages, **kwargs):
            raise llm.LLMError("down")

        with self.assertRaises(llm.LLMError):
            picker.pick("x", ELEMENTS, chat=broken)

    def test_explicit_model_overrides_config(self):
        chat = Recorder('{"id": 1}')
        picker.pick("x", ELEMENTS, chat=chat, model="miku")
        self.assertEqual(chat.calls[0][1]["model"], "miku")

    def test_long_names_are_shortened_in_the_list(self):
        long_one = [Element(1, "x" * 500, "Button", (0, 0, 9, 9))]
        self.assertLess(len(picker.describe_elements(long_one)), 100)

    def test_parse_choice(self):
        self.assertEqual(picker.parse_choice('Sure: {"id": 7}'), 7)
        for bad in ('{"id": true}', '{"id": 2.5}', "[1]", "text"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                picker.parse_choice(bad)


if __name__ == "__main__":
    unittest.main()
