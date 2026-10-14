"""test_loopguard.py - repeat, cycle and scroll patterns; warn first, then stop.

Run with:  python -m unittest -v
"""
import unittest

import loopguard


class LoopGuardTests(unittest.TestCase):
    def test_new_steps_are_fine(self):
        guard = loopguard.LoopGuard()
        self.assertEqual(guard.check([], "click search").action, "ok")
        self.assertEqual(guard.check(["click search", "type lo-fi"], "press enter").action, "ok")

    def test_a_third_identical_step_is_warned_then_stopped(self):
        guard = loopguard.LoopGuard()
        self.assertEqual(guard.check(["click play"], "click play").action, "ok")  # twice is allowed
        warned = guard.check(["click play", "click play"], "click play")
        self.assertEqual(warned.action, "warn")
        self.assertIn("NOT done", warned.reason)
        self.assertIn("answer fail", warned.reason)
        stopped = guard.check(["click play"] * 3, "Click Play ")
        self.assertEqual(stopped.action, "stop")
        self.assertIn("kept repeating", stopped.reason)

    def test_a_ticking_age_is_still_the_same_step(self):
        guard = loopguard.LoopGuard()
        verdict = guard.check(["click knoxy · 8m", "click knoxy · 11m"], "click knoxy · 12m")
        self.assertEqual(verdict.action, "warn")

    def test_two_step_and_three_step_cycles(self):
        guard = loopguard.LoopGuard()
        verdict = guard.check(["scroll down", "scroll up", "scroll down"], "scroll up")
        self.assertEqual(verdict.action, "warn")
        self.assertIn("circle", verdict.reason)
        guard = loopguard.LoopGuard()
        three = ["click a", "click b", "click c", "click a", "click b"]
        self.assertEqual(guard.check(three, "click c").action, "warn")
        self.assertEqual(guard.check([*three, "click c"], "click a").action, "warn")  # repeat: new pattern
        self.assertEqual(guard.check([*three, "click c", "click a"], "click b").action, "stop")  # 2 warnings used

    def test_one_step_round_is_not_a_cycle(self):
        guard = loopguard.LoopGuard()
        self.assertEqual(guard.check(["click a", "click b", "click a"], "click c").action, "ok")
        self.assertIsNone(loopguard._cycle(["x", "x", "x", "x"]))  # the repeat rule handles that

    def test_scroll_budget(self):
        guard = loopguard.LoopGuard()
        scrolls = ["scroll down", "click a", "scroll down", "scroll up", "click b", "scroll up"]
        verdict = guard.check(scrolls, "scroll down 3")
        self.assertEqual(verdict.action, "warn")
        self.assertIn("scrolled", verdict.reason)
        self.assertEqual(guard.check([*scrolls, "scroll down 3"], "scroll up 2").action, "stop")

    def test_the_kind_word_and_quotes_do_not_make_a_new_step(self):
        same = ["click Send", "click Button 'Send'", 'click Button "Send"', "CLICK  send "]
        self.assertEqual({loopguard.step_key(s) for s in same}, {"click send"})
        self.assertEqual(loopguard.step_key("click Edit 'Message...'"), "click message...")
        self.assertEqual(loopguard.step_key("click Button 'knoxy :3 You: hi \u00b7 8m'"), "click knoxy :3 you: hi")
        self.assertEqual(loopguard.step_key("click Edit"), "click edit")  # a button that IS called Edit
        self.assertEqual(loopguard.step_key("click Search box"), "click search box")
        self.assertEqual(loopguard.step_key("type 'tis the season"), "type tis the season")
        self.assertNotEqual(loopguard.step_key("click Search box"), loopguard.step_key("click Search button"))

    def test_reading_a_long_page_is_not_a_circle(self):
        guard = loopguard.LoopGuard()
        steps = ["read page", "scroll down", "read page", "scroll down"]
        self.assertEqual(guard.check(steps, "read page").action, "ok")
        self.assertEqual(guard.check(["read page"] * 5, "read page").action, "ok")  # the step limit handles this

    def test_waits_are_ignored(self):
        guard = loopguard.LoopGuard()
        self.assertEqual(guard.check(["wait", "wait", "wait"], "click a").action, "ok")
        self.assertEqual(guard.check(["click a", "wait", "click b", "wait", "click a"], "click c").action, "ok")


if __name__ == "__main__":
    unittest.main()
