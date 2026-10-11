"""test_hands.py - uses a fake backend, so nothing real is clicked or typed.

Run with:  python -m unittest -v
"""
import logging
import unittest

import actions
import hands
from actions import Action


class FakeBackend:
    class FailSafeException(Exception):
        pass

    def __init__(self, size=(2560, 1440)):
        self._size = size
        self.calls = []
        self.trigger_failsafe = False

    def size(self):
        return self._size

    def _act(self, *call):
        if self.trigger_failsafe:
            raise self.FailSafeException
        self.calls.append(call)

    def _move_to(self, x, y, duration=0):
        self._act("moveTo", x, y)

    def __getattr__(self, name):
        # pyautogui's real method is camelCase (moveTo); expose it without defining one.
        if name == "moveTo":
            return self._move_to
        raise AttributeError(name)

    def click(self, x=None, y=None, clicks=1, button="left", duration=0):
        self._act("click", x, y, clicks, button)

    def write(self, text, interval=0):
        self._act("write", text)

    def press(self, key):
        self._act("press", key)

    def hotkey(self, *keys):
        self._act("hotkey", *keys)

    def scroll(self, amount):
        self._act("scroll", amount)


def make_hands(backend, *, confirm=lambda _: True, dry_run=False):
    return hands.Hands(backend, confirm=confirm, dry_run=dry_run, abort_hotkey=None)


def parse(**data):
    return actions.parse_action(data, (2560, 1440))


class HandsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logging.getLogger("hands").setLevel(logging.CRITICAL)  # hide expected warnings

    @classmethod
    def tearDownClass(cls):
        logging.getLogger("hands").setLevel(logging.NOTSET)

    def setUp(self):
        self.backend = FakeBackend()

    def test_each_action_reaches_the_backend(self):
        h = make_hands(self.backend)
        h.execute(parse(action="move", x=10, y=20))
        h.execute(parse(action="click", x=30, y=40, double=True, button="right"))
        h.execute(parse(action="type", text="hello"))
        h.execute(parse(action="press", key="enter"))
        h.execute(parse(action="press", key="ctrl+l"))
        h.execute(parse(action="scroll", amount=-3))
        self.assertEqual(
            self.backend.calls,
            [
                ("moveTo", 10, 20),
                ("click", 30, 40, 2, "right"),
                ("write", "hello"),
                ("press", "enter"),
                ("hotkey", "ctrl", "l"),
                ("scroll", -3),
            ],
        )

    def test_result_messages(self):
        h = make_hands(self.backend)
        result = h.execute(parse(action="click", x=1, y=2))
        self.assertEqual((result.ok, result.message), (True, "done: left-click at (1, 2)"))

    def test_dry_run_does_nothing(self):
        h = make_hands(self.backend, dry_run=True)
        result = h.execute(parse(action="type", text="secret"))
        self.assertTrue(result.ok)
        self.assertIn("dry run", result.message)
        self.assertEqual(self.backend.calls, [])

    def test_risky_actions_need_confirmation(self):
        asked = []

        def deny(description):
            asked.append(description)
            return False

        h = make_hands(self.backend, confirm=deny)
        typed = h.execute(parse(action="type", text="rm -rf"))
        pressed = h.execute(parse(action="press", key="enter"))
        self.assertFalse(typed.ok)
        self.assertFalse(pressed.ok)
        self.assertEqual(len(asked), 2)
        self.assertEqual(self.backend.calls, [])

    def test_safe_actions_do_not_ask(self):
        def must_not_be_called(_):
            raise AssertionError("confirm called for a safe action")

        h = make_hands(self.backend, confirm=must_not_be_called)
        h.execute(parse(action="click", x=1, y=1))
        h.execute(parse(action="scroll", amount=2))
        self.assertEqual(len(self.backend.calls), 2)

    def test_confirmed_actions_skip_the_prompt(self):
        def must_not_be_called(_):
            raise AssertionError("prompted although already confirmed")

        h = make_hands(self.backend, confirm=must_not_be_called)
        h.execute(parse(action="type", text="hello"), confirmed=True)
        self.assertEqual(self.backend.calls, [("write", "hello")])

    def test_abort_blocks_until_reset(self):
        h = make_hands(self.backend)
        h.abort()
        self.assertTrue(h.aborted)
        with self.assertRaises(hands.Aborted):
            h.execute(parse(action="move", x=1, y=1))
        h.reset_abort()
        h.execute(parse(action="move", x=1, y=1))
        self.assertEqual(len(self.backend.calls), 1)

    def test_failsafe_becomes_aborted_and_sticks(self):
        h = make_hands(self.backend)
        self.backend.trigger_failsafe = True
        with self.assertRaises(hands.Aborted):
            h.execute(parse(action="move", x=1, y=1))
        self.assertTrue(h.aborted)

    def test_bounds_are_rechecked_at_execution(self):
        h = make_hands(FakeBackend(size=(800, 600)))
        with self.assertRaises(actions.ActionError):
            h.execute(Action("click", x=900, y=10))
        with self.assertRaises(actions.ActionError):
            h.execute(Action("move", x=None, y=None))

    def test_context_manager_closes(self):
        with make_hands(self.backend) as h:
            self.assertFalse(h.aborted)

    def test_cli_argument_translation(self):
        self.assertEqual(
            hands._args_to_data(["click", "5", "6", "right", "double"]),
            {"action": "click", "x": 5, "y": 6, "button": "right", "double": True},
        )
        convert = hands._args_to_data
        self.assertEqual(
            convert(["type", "hi", "there"]), {"action": "type", "text": "hi there"}
        )
        self.assertEqual(convert(["scroll", "-3"]), {"action": "scroll", "amount": -3})
        self.assertEqual(
            convert(["press", "ctrl+l"]), {"action": "press", "key": "ctrl+l"}
        )


if __name__ == "__main__":
    unittest.main()
