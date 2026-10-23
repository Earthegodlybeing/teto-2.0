"""test_monitors.py - which monitor is Teto's (Dawid 2026-10-23: "make teto workspace in screen 2 always")."""
import unittest
from unittest import mock

import config
import monitors

UNION = {"left": -1920, "top": 0, "width": 4480, "height": 1440}
ODYSSEY = {"left": 0, "top": 0, "width": 2560, "height": 1440, "is_primary": True, "name": "Generic PnP Monitor",
           "unique_id": r"\\?\DISPLAY#SAM7488#5&24149be&0&UID4356"}  # fmt: skip
BENQ = {"left": -1920, "top": 357, "width": 1920, "height": 1080, "is_primary": False, "name": "Generic PnP Monitor",
        "unique_id": r"\\?\DISPLAY#BNQ7821#5&24149be&0&UID4358"}  # fmt: skip
DAWID = [UNION, ODYSSEY, BENQ]  # what mss said on his PC


class ChooseTests(unittest.TestCase):
    def test_second_is_the_benq(self):
        area = monitors.choose(DAWID, "second")
        self.assertEqual((area.left, area.top, area.width, area.height, area.primary), (-1920, 357, 1920, 1080, False))
        self.assertEqual(area.note, "")

    def test_primary_name_and_number(self):
        self.assertTrue(monitors.choose(DAWID, "primary").primary)
        self.assertEqual(monitors.choose(DAWID, "BNQ").left, -1920)
        self.assertEqual(monitors.choose(DAWID, "sam7488").left, 0)
        self.assertEqual(monitors.choose(DAWID, "2").left, -1920)
        self.assertEqual(monitors.choose(DAWID, "1").left, 0)

    def test_what_is_missing_falls_back_to_the_main_screen_and_says_why(self):
        alone = monitors.choose([UNION, ODYSSEY], "second")
        self.assertTrue(alone.primary)
        self.assertIn("only one monitor", alone.note)
        self.assertIn("no monitor 5", monitors.choose(DAWID, "5").note)
        self.assertIn("no monitor matches", monitors.choose(DAWID, "Dell").note)
        with self.assertRaises(monitors.MonitorError):
            monitors.choose([UNION], "second")

    def test_old_mss_without_is_primary(self):
        plain = [UNION, {k: v for k, v in BENQ.items() if k != "is_primary"},
                 {k: v for k, v in ODYSSEY.items() if k != "is_primary"}]  # fmt: skip
        self.assertEqual(monitors.choose(plain, "second").left, -1920)  # the main one is the one at (0, 0)

    def test_the_setting_is_read_each_time(self):
        with mock.patch.object(config, "WORK_SCREEN", "primary"):
            self.assertTrue(monitors.choose(DAWID).primary)
        with mock.patch.object(config, "WORK_SCREEN", "second"):
            self.assertFalse(monitors.choose(DAWID).primary)


class AreaTests(unittest.TestCase):
    def test_local_and_desktop_pixels(self):
        area = monitors.choose(DAWID, "second")
        self.assertEqual(area.to_global(10, 20), (-1910, 377))
        self.assertEqual(area.to_local(-1910, 377), (10, 20))
        self.assertTrue(area.contains(-1, 1436))
        self.assertFalse(area.contains(0, 500))  # the first pixel of the main screen
        self.assertTrue(area.holds((-1800, 400, -1000, 900)))
        self.assertFalse(area.holds((-100, 400, 900, 900)))  # mostly on the main screen
        self.assertEqual(area.grab_box(), {"left": -1920, "top": 357, "width": 1920, "height": 1080})


class CurrentTests(unittest.TestCase):
    def setUp(self):
        monitors.forget()
        self.addCleanup(monitors.forget)

    def test_the_list_is_read_again_after_a_while(self):
        reads = []

        def reader():
            reads.append(1)
            return DAWID

        now = [0.0]
        with mock.patch.object(config, "WORK_SCREEN", "second"):
            self.assertEqual(monitors.current(clock=lambda: now[0], reader=reader).left, -1920)
            now[0] = 1.0
            monitors.current(clock=lambda: now[0], reader=reader)
            self.assertEqual(len(reads), 1)
            now[0] = 1.0 + monitors.REFRESH + 0.1
            monitors.current(clock=lambda: now[0], reader=reader)
            self.assertEqual(len(reads), 2)
