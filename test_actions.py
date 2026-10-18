"""test_actions.py - pure validation logic, no desktop needed.

Run with:  python -m unittest -v
"""
import unittest

import actions
from actions import ActionError, parse_action

SCREEN = (2560, 1440)


class ParseTests(unittest.TestCase):
    def test_move_and_click_from_dict(self):
        move = parse_action({"action": "move", "x": 10, "y": 20}, SCREEN)
        self.assertEqual((move.kind, move.x, move.y), ("move", 10, 20))
        click = parse_action({"action": "click", "x": 5, "y": 6, "double": True}, SCREEN)
        self.assertEqual((click.button, click.double), ("left", True))

    def test_json_inside_chatter_and_code_fence(self):
        raw = (
            "Sure thing!\n```json\n"
            '{"action": "click", "x": 100, "y": 200}\n'
            "```\nDone."
        )
        action = parse_action(raw, SCREEN)
        self.assertEqual((action.kind, action.x, action.y), ("click", 100, 200))

    def test_no_json_or_broken_json(self):
        for raw in ("just chatting", '{"action": "click", "x": }'):
            with self.subTest(raw=raw), self.assertRaises(ActionError):
                parse_action(raw, SCREEN)

    def test_unknown_action_rejected(self):
        for kind in ("shell", "delete", "", "drag"):
            with self.subTest(kind=kind), self.assertRaises(ActionError):
                parse_action({"action": kind}, SCREEN)

    def test_coordinates_must_be_whole_numbers_inside_screen(self):
        good = parse_action({"action": "move", "x": 10.0, "y": 20}, SCREEN)
        self.assertEqual(good.x, 10)
        bad = [
            {"x": 10.5, "y": 20},
            {"x": "10", "y": 20},
            {"x": True, "y": 20},
            {"x": -1, "y": 20},
            {"x": 2560, "y": 20},
            {"x": 10, "y": 1440},
            {"x": 10},
        ]
        for point in bad:
            with self.subTest(point=point), self.assertRaises(ActionError):
                parse_action({"action": "move", **point}, SCREEN)

    def test_click_options_validated(self):
        with self.assertRaises(ActionError):
            parse_action({"action": "click", "x": 1, "y": 1, "button": "middle"}, SCREEN)
        with self.assertRaises(ActionError):
            parse_action({"action": "click", "x": 1, "y": 1, "double": "yes"}, SCREEN)

    def test_type_rules(self):
        ok = parse_action({"action": "type", "text": "hello world"}, SCREEN)
        self.assertEqual(ok.text, "hello world")
        bad = ["", "line\nbreak", "tab\there", "x" * 201, 123, "\u200b\x00", "hi 😀"]  # emoji: see actions._text
        for text in bad:
            with self.subTest(text=text), self.assertRaises(ActionError):
                parse_action({"action": "type", "text": text}, SCREEN)
        for text in ("zażółć gęślą jaźń", "Chúc mừng năm mới", "Grüße", "Привет ✓"):  # any language may be typed
            with self.subTest(text=text):
                self.assertEqual(parse_action({"action": "type", "text": text}, SCREEN).text, text)

    def test_press_normalisation(self):
        cases = {
            "enter": ("enter",),
            "Return": ("enter",),
            "Ctrl+L": ("ctrl", "l"),
            "control + c": ("ctrl", "c"),
            "win": ("win",),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                action = parse_action({"action": "press", "key": raw}, SCREEN)
                self.assertEqual(action.keys, expected)

    def test_press_list_form(self):
        action = parse_action({"action": "press", "keys": ["ctrl", "v"]}, SCREEN)
        self.assertEqual(action.keys, ("ctrl", "v"))

    def test_dangerous_keys_refused(self):
        for key in ("alt+f4", "delete", "ctrl+alt+delete", "win+r", "f4", "ctrl+w", "a", ""):
            with self.subTest(key=key), self.assertRaises(ActionError):
                parse_action({"action": "press", "key": key}, SCREEN)

    def test_scroll_range(self):
        self.assertEqual(parse_action({"action": "scroll", "amount": -5}, SCREEN).amount, -5)
        for amount in (0, 21, -21, "up"):
            with self.subTest(amount=amount), self.assertRaises(ActionError):
                parse_action({"action": "scroll", "amount": amount}, SCREEN)

    def test_extra_fields_are_ignored(self):
        action = parse_action({"action": "move", "x": 1, "y": 1, "reason": "because"}, SCREEN)
        self.assertEqual(action.kind, "move")


class HelperTests(unittest.TestCase):
    def test_confirmation_only_for_typing_and_keys(self):
        def make(**data):
            return parse_action(data, SCREEN)

        self.assertTrue(actions.needs_confirmation(make(action="type", text="hi")))
        self.assertTrue(actions.needs_confirmation(make(action="press", key="enter")))
        self.assertFalse(actions.needs_confirmation(make(action="click", x=1, y=1)))
        self.assertFalse(actions.needs_confirmation(make(action="move", x=1, y=1)))
        self.assertFalse(actions.needs_confirmation(make(action="scroll", amount=3)))

    def test_describe(self):
        self.assertEqual(
            actions.describe(parse_action({"action": "click", "x": 3, "y": 4}, SCREEN)),
            "left-click at (3, 4)",
        )
        self.assertEqual(
            actions.describe(parse_action({"action": "press", "key": "ctrl+l"}, SCREEN)),
            "press ctrl+l",
        )
        self.assertEqual(
            actions.describe(parse_action({"action": "scroll", "amount": -2}, SCREEN)),
            "scroll down by 2",
        )

    def test_schema_matches_allowed_kinds(self):
        enum = actions.ACTION_SCHEMA["properties"]["action"]["enum"]
        self.assertEqual(tuple(enum), actions.ALLOWED_KINDS)
        self.assertFalse(actions.ACTION_SCHEMA["additionalProperties"])


if __name__ == "__main__":
    unittest.main()
