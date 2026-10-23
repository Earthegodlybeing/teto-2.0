"""test_screen.py - logic tests with fake monitors and a fake UI Automation tree.

The real mss and pywinauto paths can only be checked on your machine:
    python screen.py
Run these with:  python -m unittest -v
"""
import base64
import sys
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest import mock

from PIL import Image

import config
import monitors
import screen
from screen import Element, ScreenError, Snapshot

SIZE = (1000, 800)
UNION = {"left": -1920, "top": 0, "width": 4920, "height": 1080}
SECOND = {"left": -1920, "top": 0, "width": 1920, "height": 1080}
PRIMARY = {"left": 0, "top": 0, "width": 1000, "height": 800}


def raw(name="OK", kind="Button", rect=(10, 10, 110, 40), enabled=True, visible=True):
    return (name, kind, rect, enabled, visible)


class MonitorTests(unittest.TestCase):
    def test_pick_primary_ignores_the_union_and_other_screens(self):
        self.assertEqual(screen.pick_primary([UNION, SECOND, PRIMARY]), PRIMARY)
        self.assertEqual(screen.pick_primary([UNION, PRIMARY, SECOND]), PRIMARY)

    def test_no_monitor_at_origin_is_an_error(self):
        with self.assertRaises(ScreenError):
            screen.pick_primary([UNION, SECOND])

    def test_grab_converts_bgra_to_rgb_from_tetos_screen(self):
        class FakeSct:
            monitors = (UNION, SECOND, PRIMARY)

            def __init__(self):
                self.grabbed = []

            def grab(self, monitor):
                self.grabbed.append(monitor)
                pixels = bytes([10, 20, 30, 255, 40, 50, 60, 255])  # B, G, R, X
                return SimpleNamespace(size=(2, 1), bgra=pixels)

        sct = FakeSct()
        with mock.patch.object(config, "WORK_SCREEN", "second"):
            image = screen.grab(sct)
        self.assertEqual(sct.grabbed, [SECOND])  # her screen, not the main one (Dawid 2026-10-23)
        self.assertEqual(image.size, (2, 1))
        self.assertEqual(image.getpixel((0, 0)), (30, 20, 10))
        self.assertEqual(image.getpixel((1, 0)), (60, 50, 40))
        with mock.patch.object(config, "WORK_SCREEN", "primary"):
            screen.grab(sct)
        self.assertEqual(sct.grabbed[-1], PRIMARY)

    def test_grab_without_mss_is_a_clear_error(self):
        with mock.patch.object(screen, "mss", None), self.assertRaises(ScreenError):
            screen.grab()


class FilterTests(unittest.TestCase):
    def test_drops_things_that_cannot_be_clicked(self):
        items = [
            raw(name="disabled", enabled=False),
            raw(name="hidden", visible=False),
            raw(name="label", kind="Text"),
            raw(name="thin", rect=(10, 10, 14, 40)),
            raw(name="offscreen", rect=(2000, 10, 2100, 40)),
            raw(name="pane", rect=(0, 0, 1000, 800)),
            raw(name="good"),
        ]
        result = screen.filter_elements(items, SIZE)
        self.assertEqual([e.name for e in result], ["good"])

    def test_duplicates_are_removed(self):
        result = screen.filter_elements([raw(), raw()], SIZE)
        self.assertEqual(len(result), 1)

    def test_numbering_follows_reading_order(self):
        items = [
            raw(name="bottom", rect=(10, 500, 60, 540)),
            raw(name="top-right", rect=(500, 10, 560, 40)),
            raw(name="top-left", rect=(10, 12, 60, 42)),
        ]
        result = screen.filter_elements(items, SIZE)
        self.assertEqual([(e.id, e.name) for e in result],
                         [(1, "top-left"), (2, "top-right"), (3, "bottom")])

    def test_partly_offscreen_rect_is_clipped(self):
        result = screen.filter_elements([raw(rect=(-50, 10, 50, 40))], SIZE)
        self.assertEqual(result[0].rect, (0, 10, 50, 40))

    def test_cap(self):
        items = [
            raw(name=f"b{i}", rect=(10, 20 * i, 60, 20 * i + 15)) for i in range(1, 30)
        ]
        self.assertEqual(len(screen.filter_elements(items, SIZE, max_elements=5)), 5)

    def test_names_are_cleaned(self):
        messy = "Clock 5:09 PM\r\n\u200e10/\u200e8/\u200e2026"
        result = screen.filter_elements([raw(name=messy)], SIZE)
        self.assertEqual(result[0].name, "Clock 5:09 PM 10/8/2026")

    def test_center(self):
        self.assertEqual(Element(1, "x", "Button", (10, 20, 30, 60)).center, (20, 40))


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.elements = [
            Element(1, "Save", "Button", (10, 10, 110, 40)),
            Element(2, "", "Edit", (10, 60, 300, 90)),
        ]
        self.snap = Snapshot(Image.new("RGB", SIZE, (255, 255, 255)), self.elements)

    def test_lookup(self):
        self.assertEqual(self.snap.element(2).kind, "Edit")
        with self.assertRaises(ScreenError):
            self.snap.element(99)

    def test_describe(self):
        self.assertEqual(self.snap.describe(), "1: Button 'Save'\n2: Edit '(no name)'")
        self.assertEqual(Snapshot(self.snap.image, []).describe(), "(no elements found)")
        self.assertIn("1 more", self.snap.describe(limit=1))

    def test_overlay_draws_on_a_copy(self):
        before = self.snap.image.copy()
        shown = self.snap.overlay()
        self.assertEqual(shown.size, SIZE)
        self.assertEqual(self.snap.image.tobytes(), before.tobytes())
        self.assertNotEqual(shown.getpixel((10, 10)), (255, 255, 255))  # box edge
        self.assertEqual(shown.getpixel((500, 500)), (255, 255, 255))  # untouched


class WindowAtTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "off-Windows behaviour")
    def test_no_window_is_reported_off_windows(self):
        self.assertIsNone(screen.window_at(10, 10))


class ImageHelperTests(unittest.TestCase):
    def test_jpeg_is_shrunk_and_valid(self):
        big = Image.new("RGB", (2560, 1440), (10, 120, 200))
        encoded = screen.to_jpeg_b64(big, max_side=1280)
        decoded = Image.open(BytesIO(base64.b64decode(encoded)))
        self.assertEqual(decoded.format, "JPEG")
        self.assertEqual(decoded.size, (1280, 720))

    def test_small_images_are_not_enlarged(self):
        encoded = screen.to_jpeg_b64(Image.new("RGB", (400, 300)), max_side=1280)
        self.assertEqual(Image.open(BytesIO(base64.b64decode(encoded))).size, (400, 300))

    def test_crop_zooms_and_maps_back(self):
        image = Image.new("RGB", SIZE)
        crop = screen.crop_region(image, (100, 100, 160, 130), pad=20)
        self.assertEqual(crop.origin, (80, 80))
        self.assertGreater(crop.scale, 1)
        self.assertLessEqual(crop.scale, 3)
        self.assertEqual(crop.image.size[0], round(100 * crop.scale))
        self.assertEqual(crop.to_screen(0, 0), (80, 80))
        far = crop.to_screen(*crop.image.size)
        self.assertEqual(far, (180, 150))

    def test_crop_is_clamped_and_empty_regions_fail(self):
        image = Image.new("RGB", SIZE)
        crop = screen.crop_region(image, (0, 0, 50, 50), pad=100)
        self.assertEqual(crop.origin, (0, 0))
        with self.assertRaises(ScreenError):
            screen.crop_region(image, (2000, 2000, 2100, 2100), pad=10)

    def test_diff_ratio(self):
        base = Image.new("RGB", SIZE, (0, 0, 0))
        changed = base.copy()
        changed.paste((255, 255, 255), (0, 0, 500, 400))  # a quarter of the screen
        self.assertEqual(screen.diff_ratio(base, base.copy()), 0.0)
        self.assertAlmostEqual(screen.diff_ratio(base, changed), 0.25, delta=0.02)
        self.assertEqual(screen.diff_ratio(base, changed, rect=(600, 500, 900, 700)), 0.0)
        self.assertGreater(screen.diff_ratio(base, changed, rect=(0, 0, 500, 400)), 0.9)
        with self.assertRaises(ScreenError):
            screen.diff_ratio(base, Image.new("RGB", (10, 10)))


class FakeInfo:
    """Mimics the few pywinauto UIAElementInfo members that screen.py reads."""

    def __init__(self, name, kind="Button", rect=(0, 0, 50, 20), visible=True,
                 kids=(), broken=False, handle=0):
        self.name = name
        self.handle = handle
        self.control_type = kind
        self.rectangle = SimpleNamespace(
            left=rect[0], top=rect[1], right=rect[2], bottom=rect[3]
        )
        self.enabled = True
        self._visible = visible
        self._kids = list(kids)
        self._broken = broken

    @property
    def visible(self):
        if self._broken:
            raise OSError("element vanished")
        return self._visible

    def children(self):
        return self._kids


class UiaTraversalTests(unittest.TestCase):
    def collect(self, root, **kwargs):
        with mock.patch.object(screen, "UIAElementInfo", lambda hwnd: root):
            return screen.collect_uia([1], **kwargs)

    def test_walks_breadth_first_and_converts_to_tuples(self):
        tree = FakeInfo("root", kids=[FakeInfo("a", kids=[FakeInfo("deep")]), FakeInfo("b")])
        rows, truncated = self.collect(tree)
        self.assertEqual([r[0] for r in rows], ["root", "a", "b", "deep"])
        self.assertEqual(rows[0][2:], ((0, 0, 50, 20), True, True))
        self.assertFalse(truncated)

    def test_does_not_walk_inside_hidden_containers(self):
        hidden = FakeInfo("hidden", visible=False, kids=[FakeInfo("inside")])
        rows, _ = self.collect(FakeInfo("root", kids=[hidden]))
        names = [r[0] for r in rows]
        self.assertEqual(names, ["root", "hidden"])  # recorded, but not walked into

    def test_node_limit_marks_truncated(self):
        tree = FakeInfo("root", kids=[FakeInfo(f"k{i}") for i in range(20)])
        rows, truncated = self.collect(tree, max_nodes=5)
        self.assertEqual(len(rows), 5)
        self.assertTrue(truncated)

    def test_stats_count_nodes_and_failed_reads(self):
        tree = FakeInfo("root", kids=[FakeInfo("bad", broken=True), FakeInfo("fine")])
        stats = {}
        self.collect(tree, stats=stats)
        self.assertEqual(stats["nodes"], 3)
        self.assertEqual(stats["errors"], 1)
        self.assertTrue(stats["first_error"])

    def test_stats_for_a_clean_walk_have_no_errors(self):
        stats = {}
        self.collect(FakeInfo("root"), stats=stats)
        self.assertEqual((stats["nodes"], stats["errors"], stats["first_error"]), (1, 0, ""))

    def test_broken_elements_are_skipped(self):
        tree = FakeInfo("root", kids=[FakeInfo("bad", broken=True), FakeInfo("fine")])
        rows, _ = self.collect(tree)
        self.assertEqual([r[0] for r in rows], ["root", "fine"])

    def test_without_pywinauto_is_a_clear_error(self):
        with mock.patch.object(screen, "UIAElementInfo", None), self.assertRaises(ScreenError):
            screen.collect_uia([1])


class NameTests(unittest.TestCase):
    def test_clean_name(self):
        self.assertEqual(screen.clean_name("a\r\n\u200eb  c"), "a b c")

    def test_foreground_title_is_empty_off_windows(self):
        with mock.patch.object(screen.sys, "platform", "linux"):
            self.assertEqual(screen.foreground_title(), "")


class WindowTests(unittest.TestCase):
    def desktop(self, *windows):
        root = FakeInfo("desktop", kids=windows)
        return mock.patch.object(screen, "UIAElementInfo", lambda *args: root)

    def test_list_windows_skips_hidden_untitled_and_handleless(self):
        with self.desktop(
            FakeInfo("File Explorer", handle=11),
            FakeInfo("Opera GX", handle=12),
            FakeInfo("hidden", handle=13, visible=False),
            FakeInfo("", handle=14),
            FakeInfo("no handle", handle=0),
            FakeInfo("broken", handle=15, broken=True),
        ):
            self.assertEqual(screen.list_windows(), ["File Explorer", "Opera GX"])

    def test_find_windows_matches_title_in_any_case(self):
        with self.desktop(
            FakeInfo("Downloads - File Explorer", handle=11),
            FakeInfo("Claude - Opera GX", handle=12),
        ):
            self.assertEqual(
                screen.find_windows("explorer"), [(11, "Downloads - File Explorer")]
            )
            self.assertEqual(screen.find_windows("nothing matches"), [])

    def test_find_windows_limit_and_bad_pattern(self):
        wins = [FakeInfo(f"Terminal {i}", handle=i + 1) for i in range(8)]
        with self.desktop(*wins):
            self.assertEqual(len(screen.find_windows("terminal", limit=3)), 3)
            with self.assertRaises(ScreenError):
                screen.find_windows("(unclosed")

    def test_windows_need_pywinauto(self):
        with mock.patch.object(screen, "UIAElementInfo", None), self.assertRaises(ScreenError):
            screen.list_windows()


class SnapshotFlowTests(unittest.TestCase):
    def run_snapshot(self, rows=None, area=None, **kwargs):
        image = Image.new("RGB", SIZE)
        rows = rows or [raw(name="Save")]
        area = area or monitors.Area(0, 0, *SIZE)
        with (
            mock.patch.object(screen, "work_area", return_value=area),
            mock.patch.object(screen, "grab", return_value=image),
            mock.patch.object(screen, "work_window", return_value=7),
            mock.patch.object(screen, "work_taskbar", return_value=8),
            mock.patch.object(screen, "collect_uia", return_value=(rows, False)) as collect,
        ):
            snap = screen.snapshot(**kwargs)
        return snap, collect

    def test_elements_are_in_the_pixels_of_tetos_screen(self):
        area = monitors.Area(-1920, 357, *SIZE)  # Dawid's BenQ sits left of and lower than the main screen
        rows = [raw(name="Save", rect=(-1910, 367, -1810, 397)), raw(name="On your screen", rect=(100, 100, 200, 130))]
        snap, _ = self.run_snapshot(rows=rows, area=area)
        self.assertEqual([(e.name, e.rect) for e in snap.elements], [("Save", (10, 10, 110, 40))])
        self.assertEqual(snap.origin, (-1920, 357))

    def test_default_reads_tetos_top_window_and_her_taskbar(self):
        snap, collect = self.run_snapshot()
        self.assertEqual(collect.call_args.args[0], [7, 8])
        self.assertEqual([e.name for e in snap.elements], ["Save"])

    def test_busy_window_does_not_push_taskbar_items_out(self):
        window = [
            raw(name=f"item {i}", rect=(10 + 8 * i, 10, 16 + 8 * i, 30)) for i in range(120)
        ]
        taskbar = [raw(name="WhatsApp pinned", rect=(10, 760, 50, 790))]
        snap, _ = self.run_snapshot(rows=window + taskbar)
        self.assertGreater(len(snap.elements), 80)
        self.assertIn("WhatsApp pinned", [e.name for e in snap.elements])

    def test_explicit_windows_override_the_default(self):
        _, collect = self.run_snapshot(hwnds=[42])
        self.assertEqual(collect.call_args.args[0], [42])

    def test_a_bigger_node_budget_reaches_the_walk(self):
        _, collect = self.run_snapshot(hwnds=[42], max_nodes=5000, timeout=6.0)
        self.assertEqual(collect.call_args.kwargs["timeout"], 6.0)
        self.assertEqual(collect.call_args.kwargs["max_nodes"], 5000)

    def test_no_uia_skips_the_walk(self):
        snap, collect = self.run_snapshot(use_uia=False)
        collect.assert_not_called()
        self.assertEqual(snap.elements, [])


class DumpTests(unittest.TestCase):
    def dump(self, root, **kwargs):
        return screen.dump_tree(1, factory=lambda hwnd: root, **kwargs)

    def test_shows_the_tree_with_indentation_in_order(self):
        tree = FakeInfo("root", "Window", kids=[FakeInfo("a", kids=[FakeInfo("deep")]), FakeInfo("b")])
        lines = self.dump(tree)
        self.assertEqual([line.strip().split()[0] for line in lines[:4]], ["Window"] + ["Button"] * 3)
        self.assertIn("'a'", lines[1])
        self.assertTrue(lines[2].startswith("    "))  # 'deep' is two levels down
        self.assertIn("'b'", lines[3])

    def test_a_hidden_branch_is_entered_and_counted(self):
        hidden = FakeInfo("pane", "Pane", visible=False, kids=[FakeInfo("Search"), FakeInfo("Home")])
        lines = self.dump(FakeInfo("root", "Window", kids=[hidden, FakeInfo("Close")]))
        self.assertTrue(any("'pane'" in line and "skipped by the normal walk" in line for line in lines))
        self.assertTrue(any("'Search'" in line for line in lines))
        self.assertIn("2 of them sit under a not-visible parent", lines[-1])

    def test_depth_and_line_limits(self):
        tree = FakeInfo("root", kids=[FakeInfo("a", kids=[FakeInfo("deep")])])
        self.assertFalse(any("'deep'" in line for line in self.dump(tree, max_depth=1)))
        wide = FakeInfo("root", kids=[FakeInfo(f"k{i}") for i in range(30)])
        lines = self.dump(wide, max_lines=5)
        self.assertEqual(len([line for line in lines if not line.startswith("--")]), 5)
        self.assertIn("only the first 5 lines", lines[-1])

    def test_a_broken_element_is_reported_not_fatal(self):
        lines = self.dump(FakeInfo("root", kids=[FakeInfo("bad", broken=True)]))
        self.assertTrue(any("unreadable" in line for line in lines))

    def test_dump_without_a_title_is_an_error(self):
        with mock.patch("builtins.print") as printed:
            self.assertEqual(screen._main(["--dump"]), 1)
        self.assertIn("--dump needs --title", printed.call_args.args[0])


class WatchTests(unittest.TestCase):
    def run_watch(self, found, nodes, seconds=4, every=2):
        lines, now = [], [0.0]

        def sleep(delay):
            now[0] += delay

        def fake_snapshot(**kwargs):
            kwargs["stats"].update(nodes=nodes.pop(0), errors=0, first_error="", seconds=0.0)
            return screen.Snapshot(Image.new("RGB", SIZE), [])

        with (
            mock.patch.object(screen, "find_windows", return_value=found),
            mock.patch.object(screen, "snapshot", side_effect=fake_snapshot),
        ):
            screen.watch(
                "opera", seconds, every, out=lines.append, sleep=sleep, clock=lambda: now[0],
                foreground=lambda: "Visual Studio Code",
            )
        return lines

    def test_prints_one_line_per_read_until_the_time_is_up(self):
        lines = self.run_watch([(1, "YouTube - Opera")], [13, 13, 400])
        self.assertEqual(len(lines), 4)  # the header + reads at t=0, 2 and 4
        self.assertIn("13 nodes", lines[1])
        self.assertIn("[in front: 'Visual Studio Code']", lines[1])
        self.assertIn("t= 4.0s", lines[3])
        self.assertIn("400 nodes", lines[3])

    def test_a_missing_window_is_reported_not_fatal(self):
        lines = self.run_watch([], [], seconds=0)
        self.assertIn("no window matches", lines[1])

    def test_watch_without_a_title_is_an_error(self):
        with mock.patch("builtins.print") as printed:
            code = screen._main(["--watch", "5"])
        self.assertEqual(code, 1)
        self.assertIn("--watch needs --title", printed.call_args.args[0])


if __name__ == "__main__":
    unittest.main()


class OwnWindowTests(unittest.TestCase):
    """Her control panel is ignored (Dawid 2026-10-23)."""

    def test_own_titles(self):
        for title in ("Teto 2.0", "Teto 2.0  ·  LIVE", "teto 2.0"):
            self.assertTrue(screen.is_own_title(title), title)
        for title in ("Teto - fan wiki - Opera", "", None, "Notepad"):
            self.assertFalse(screen.is_own_title(title), title)

    @unittest.skipIf(sys.platform == "win32", "the Windows path is checked on the PC")
    def test_off_windows_nothing_is_her_own_window(self):
        self.assertFalse(screen.is_own_window(123))
