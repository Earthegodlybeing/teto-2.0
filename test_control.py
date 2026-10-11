"""test_control.py - the whole control flow, with a fake screen and a fake mouse.

Run with:  python -m unittest -v
"""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import control
import hands
from screen import Element, Snapshot
from test_hands import FakeBackend

SIZE = (1000, 800)
SITES = {"soundcloud": "https://soundcloud.com"}
ELEMENTS = [
    Element(1, "Start", "Button", (10, 760, 50, 790)),
    Element(2, "File Explorer pinned", "Button", (60, 760, 100, 790)),
    Element(3, "Show Desktop", "Button", (900, 760, 940, 790)),
    Element(4, "Show Hidden Icons", "Button", (800, 760, 840, 790)),
]


class FakeScreen:
    """Stands in for screen.snapshot. Later calls show a changed screen if asked to."""

    def __init__(self, changes=True):
        self.changes = changes
        self.calls = 0

    def __call__(self, **kwargs):
        self.calls += 1
        image = Image.new("RGB", SIZE, (0, 0, 0))
        if self.calls > 1 and self.changes:
            image.paste((255, 255, 255), (0, 0, 500, 400))
        shown = [] if kwargs.get("use_uia") is False else list(ELEMENTS)
        return Snapshot(image, shown)


def build(*, changes=True, dry_run=False, confirm=lambda _: True, title="Notes", trace=None):
    backend = FakeBackend(size=SIZE)
    manager = hands.Hands(backend, confirm=confirm, dry_run=dry_run, abort_hotkey=None)
    controller = control.Controller(
        manager,
        snapshot=FakeScreen(changes),
        foreground_title=lambda: title,
        sites=SITES,
        trace=trace,
        settle=0,
        sleep=lambda _: None,
    )
    return controller, backend, manager


class ClickTests(unittest.TestCase):
    def test_open_clicks_the_matching_element_and_verifies(self):
        controller, backend, _ = build()
        report = controller.handle("can you open file explorer?")
        self.assertEqual(backend.calls, [("click", 80, 775, 1, "left")])
        self.assertTrue(report.ok)
        self.assertTrue(report.changed)
        self.assertIn("File Explorer pinned", report.message)
        self.assertIn("screen changed", report.message)

    def test_a_click_that_changes_nothing_is_reported_honestly(self):
        controller, backend, _ = build(changes=False)
        report = controller.handle("click start")
        self.assertEqual(len(backend.calls), 1)
        self.assertTrue(report.ok)
        self.assertFalse(report.changed)
        self.assertIn("nothing visibly changed", report.message)

    def test_double_and_right_click(self):
        controller, backend, _ = build()
        controller.handle("double click start")
        controller.handle("right click start")
        self.assertEqual(
            backend.calls, [("click", 30, 775, 2, "left"), ("click", 30, 775, 1, "right")]
        )

    def test_dry_run_changes_nothing(self):
        controller, backend, _ = build(dry_run=True)
        report = controller.handle("open file explorer")
        self.assertEqual(backend.calls, [])
        self.assertTrue(report.ok)
        self.assertIn("dry run", report.message)

    def test_ambiguous_requests_ask_instead_of_guessing(self):
        controller, backend, _ = build()
        report = controller.handle("click show")
        self.assertFalse(report.ok)
        self.assertEqual(set(report.choices), {"Show Desktop", "Show Hidden Icons"})
        self.assertEqual(backend.calls, [])

    def test_not_found(self):
        controller, backend, _ = build()
        report = controller.handle("open spotify")
        self.assertFalse(report.ok)
        self.assertIn("couldn't find 'spotify'", report.message)
        self.assertEqual(backend.calls, [])


class UrlTests(unittest.TestCase):
    def test_known_site_opens_in_a_new_tab_after_one_confirmation(self):
        asked = []

        def confirm(description):
            asked.append(description)
            return True

        controller, backend, _ = build(confirm=confirm, title="Claude - Opera")
        report = controller.handle("open soundcloud")
        self.assertTrue(report.ok)
        self.assertEqual(len(asked), 1)
        self.assertIn("https://soundcloud.com", asked[0])
        self.assertEqual(
            backend.calls,
            [("hotkey", "ctrl", "t"), ("write", "https://soundcloud.com"), ("press", "enter")],
        )

    def test_go_to_works_the_same_way(self):
        controller, backend, _ = build(title="Claude - Opera")
        self.assertTrue(controller.handle("please go to soundcloud").ok)
        self.assertEqual(len(backend.calls), 3)

    def test_needs_a_browser_in_front(self):
        controller, backend, _ = build(title="Untitled - Notepad")
        report = controller.handle("go to soundcloud")
        self.assertFalse(report.ok)
        self.assertIn("browser", report.message)
        self.assertEqual(backend.calls, [])

    def test_the_plan_can_be_cancelled(self):
        controller, backend, _ = build(confirm=lambda _: False, title="Claude - Opera")
        report = controller.handle("go to soundcloud")
        self.assertFalse(report.ok)
        self.assertIn("Cancelled", report.message)
        self.assertEqual(backend.calls, [])

    def test_dry_run_does_not_ask(self):
        def must_not_be_called(_):
            raise AssertionError("asked during a dry run")

        controller, backend, _ = build(
            dry_run=True, confirm=must_not_be_called, title="Claude - Opera"
        )
        report = controller.handle("go to soundcloud")
        self.assertTrue(report.ok)
        self.assertEqual(backend.calls, [])

    def test_only_http_addresses_and_known_sites(self):
        controller, backend, _ = build(title="Claude - Opera")
        for text in ("go to javascript:alert(1)", "go to nowhere", "go to file:///c:/x"):
            with self.subTest(text=text):
                report = controller.handle(text)
                self.assertFalse(report.ok)
                self.assertIn("http(s)", report.message)
        self.assertEqual(backend.calls, [])

    def test_is_browser(self):
        self.assertTrue(control.is_browser("Rebuilding Teto - Claude - Opera"))
        self.assertTrue(control.is_browser("Docs \u200b- Microsoft Edge"))
        self.assertFalse(control.is_browser("Untitled (Workspace) - Visual Studio Code"))
        self.assertFalse(control.is_browser(""))


class KeyboardTests(unittest.TestCase):
    def test_typing_and_keys_ask_first(self):
        asked = []

        def confirm(description):
            asked.append(description)
            return True

        controller, backend, _ = build(confirm=confirm)
        controller.handle("type hello")
        controller.handle("press enter")
        self.assertEqual(backend.calls, [("write", "hello"), ("press", "enter")])
        self.assertEqual(len(asked), 2)

    def test_denied_typing_does_nothing(self):
        controller, backend, _ = build(confirm=lambda _: False)
        report = controller.handle("can you type (33887318) on my pc?")
        self.assertFalse(report.ok)
        self.assertIn("denied", report.message)
        self.assertEqual(backend.calls, [])

    def test_text_that_cannot_be_typed_is_explained(self):
        controller, backend, _ = build()
        report = controller.handle("type zażółć")
        self.assertFalse(report.ok)
        self.assertIn("Could not do that", report.message)
        self.assertEqual(backend.calls, [])

    def test_scroll(self):
        controller, backend, _ = build()
        self.assertTrue(controller.handle("scroll down").ok)
        self.assertEqual(backend.calls, [("scroll", -5)])


class SafetyAndTraceTests(unittest.TestCase):
    def test_unknown_requests_get_help(self):
        controller, backend, _ = build()
        report = controller.handle("what is the weather?")
        self.assertFalse(report.ok)
        self.assertEqual(report.message, control.HELP)
        self.assertEqual(backend.calls, [])

    def test_abort_is_reported_and_blocks_actions(self):
        controller, backend, manager = build()
        manager.abort()
        report = controller.handle("click start")
        self.assertFalse(report.ok)
        self.assertIn("aborted", report.message)
        self.assertEqual(backend.calls, [])

    def test_trace_never_stores_typed_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "logs" / "trace.jsonl"
            controller, _, _ = build(trace=control.Trace(path))
            controller.handle("type my secret hunter2")
            controller.handle("open file explorer")
            raw = path.read_text(encoding="utf-8")
        records = [json.loads(line) for line in raw.splitlines()]
        self.assertNotIn("hunter2", raw)
        self.assertEqual(records[0]["chars"], len("my secret hunter2"))
        self.assertEqual(records[1]["target"], "file explorer")
        self.assertTrue(all("ts" in record for record in records))

    def test_no_trace_file_by_default(self):
        self.assertIsNone(control.Trace().path)


if __name__ == "__main__":
    unittest.main()
