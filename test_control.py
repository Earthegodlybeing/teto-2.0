"""test_control.py - the whole control flow, with a fake screen and a fake mouse.

Run with:  python -m unittest -v
"""
import json
import logging
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import config
import control
import hands
import llm
from screen import Element, Snapshot
from test_hands import FakeBackend

SIZE = (1000, 800)
SITES = {"soundcloud": "https://soundcloud.com"}
ELEMENTS = [
    Element(1, "Start", "Button", (10, 760, 50, 790)),
    Element(2, "File Explorer pinned", "Button", (60, 760, 100, 790)),
    Element(3, "Show Desktop", "Button", (900, 760, 940, 790)),
    Element(4, "Show Hidden Icons", "Button", (800, 760, 840, 790)),
    Element(5, "Claude chat", "Button", (200, 760, 260, 790)),
    Element(6, "Close", "Button", (960, 10, 990, 30)),
]


class FakeScreen:
    """Stands in for screen.snapshot. Later calls show a changed screen if asked to."""

    def __init__(self, changes=True):
        self.changes = changes
        self.calls = 0
        self.kwargs = []

    def __call__(self, **kwargs):
        self.calls += 1
        self.kwargs.append(kwargs)
        image = Image.new("RGB", SIZE, (0, 0, 0))
        if self.calls > 1 and self.changes:
            image.paste((255, 255, 255), (0, 0, 500, 400))
        shown = [] if kwargs.get("use_uia") is False else list(ELEMENTS)
        return Snapshot(image, shown)


def build(
    *,
    changes=True,
    dry_run=False,
    confirm=lambda _: True,
    title="Notes",
    titles=None,
    windows=(),
    trace=None,
    pick=None,
    window_at=lambda x, y: 1,
):
    backend = FakeBackend(size=SIZE)
    manager = hands.Hands(backend, confirm=confirm, dry_run=dry_run, abort_hotkey=None)
    sequence = list(titles or [title])

    def foreground():  # successive calls walk through titles; the last one repeats
        return sequence.pop(0) if len(sequence) > 1 else sequence[0]

    def find_windows(pattern):
        found = enumerate(windows, 1)
        return [(n, t) for n, t in found if re.search(pattern, t, re.IGNORECASE)]

    controller = control.Controller(
        manager,
        snapshot=FakeScreen(changes),
        foreground_title=foreground,
        find_windows=find_windows,
        sites=SITES,
        trace=trace,
        settle=0,
        sleep=lambda _: None,
        pick=pick,
        window_at=window_at,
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


class AiPickTests(unittest.TestCase):
    """The model tier: only when no name matches, always confirmed, never trusted blindly."""

    def setUp(self):
        self.asked = []
        self.calls = []

    def confirm(self, question):
        self.asked.append(question)
        return True

    def pick_explorer(self, target, elements):
        self.calls.append((target, [e.id for e in elements]))
        return ELEMENTS[1]  # "File Explorer pinned"

    def test_pick_is_used_when_no_name_matches_and_is_confirmed(self):
        controller, backend, _ = build(confirm=self.confirm, pick=self.pick_explorer)
        report = controller.handle("click the folders thing")
        self.assertTrue(report.ok)
        self.assertEqual(backend.calls, [("click", 80, 775, 1, "left")])
        self.assertIn("[AI pick]", report.message)
        self.assertIn("picked by the AI", self.asked[0])
        self.assertIn("File Explorer pinned", self.asked[0])
        self.assertEqual(self.calls[0][0], "folders thing")

    def test_declined_pick_clicks_nothing(self):
        controller, backend, _ = build(confirm=lambda _: False, pick=self.pick_explorer)
        report = controller.handle("click the folders thing")
        self.assertFalse(report.ok)
        self.assertIn("Cancelled", report.message)
        self.assertEqual(backend.calls, [])

    def test_confirmation_can_be_switched_off_in_config(self):
        controller, backend, _ = build(confirm=self.confirm, pick=self.pick_explorer)
        with mock.patch.object(config, "CONFIRM_AI_PICKS", False):
            report = controller.handle("click the folders thing")
        self.assertTrue(report.ok)
        self.assertEqual(self.asked, [])
        self.assertEqual(len(backend.calls), 1)

    def test_action_sounding_picks_are_refused_even_if_confirmed(self):
        controller, backend, _ = build(confirm=self.confirm, pick=lambda t, e: ELEMENTS[5])
        report = controller.handle("click the thing that shuts this window")
        self.assertFalse(report.ok)
        self.assertIn("sounds like an action", report.message)
        self.assertIn("'close'", report.message)
        self.assertEqual(backend.calls, [])
        self.assertEqual(self.asked, [])  # not even asked

    def test_blocked_word_rules(self):
        blocked = control.ai_blocked_word
        self.assertEqual(blocked("teto2 (Git) - Synchronize Changes", "git changes"), "synchronize")
        self.assertEqual(blocked("Delete", "the bin"), "delete")
        self.assertIsNone(blocked("Source Control (Ctrl+Shift+G)", "git changes"))
        self.assertIsNone(blocked("Explorer (Ctrl+Shift+E)", "my downloads"))
        self.assertIsNone(blocked("Close", "close this"))  # the user's own words allow it

    def test_dry_run_shows_the_pick_without_clicking(self):
        controller, backend, _ = build(dry_run=True, pick=self.pick_explorer)
        report = controller.handle("click the folders thing")
        self.assertTrue(report.ok)
        self.assertIn("[AI pick]", report.message)
        self.assertEqual(backend.calls, [])

    def test_exact_and_ambiguous_matches_never_call_the_model(self):
        controller, _, _ = build(pick=self.pick_explorer)
        controller.handle("click start")
        controller.handle("click show")  # ambiguous: asks the user instead
        self.assertEqual(self.calls, [])

    def test_known_sites_open_without_the_model(self):
        controller, _, _ = build(title="Home - Opera", pick=self.pick_explorer)
        controller.handle("open soundcloud")
        self.assertEqual(self.calls, [])

    def test_model_finding_nothing_gives_the_normal_not_found(self):
        controller, backend, _ = build(pick=lambda t, e: None)
        report = controller.handle("click the folders thing")
        self.assertFalse(report.ok)
        self.assertIn("couldn't find 'folders thing'", report.message)
        self.assertEqual(backend.calls, [])

    def test_model_failure_is_reported_not_raised(self):
        def broken(target, elements):
            raise llm.LLMError("server down")

        controller, backend, _ = build(pick=broken)
        report = controller.handle("click the folders thing")
        self.assertFalse(report.ok)
        self.assertIn("AI helper failed: server down", report.message)
        self.assertEqual(backend.calls, [])

    def test_without_a_picker_nothing_changes(self):
        controller, _, _ = build()
        report = controller.handle("click the folders thing")
        self.assertIn("couldn't find", report.message)

    def test_open_requests_only_offer_clickable_kinds(self):
        controller, _, _ = build(pick=self.pick_explorer)
        mixed = [Element(1, "a", "Button", (0, 0, 9, 9)), Element(2, "b", "Edit", (0, 0, 9, 9))]
        offered = []
        controller._pick = lambda target, elements: offered.extend(e.id for e in elements)
        controller._ask_picker("x", mixed, control.OPEN_KINDS)
        self.assertEqual(offered, [1])


class WindowScopeTests(unittest.TestCase):
    """"in opera, click ...": read that window even when it is not in front."""

    TITLES = ("Clover - YouTube - Opera", "Home - File Explorer")

    def test_scoped_click_reads_only_that_window(self):
        controller, backend, _ = build(windows=self.TITLES)
        report = controller.handle("in opera, click start")
        self.assertTrue(report.ok)
        self.assertEqual(controller._snapshot.kwargs[0], {"hwnds": [1]})
        self.assertEqual(backend.calls, [("click", 30, 775, 1, "left")])
        self.assertIn("in 'Clover - YouTube - Opera'", report.message)

    def test_browser_alias_and_explorer_alias(self):
        controller, _, _ = build(windows=self.TITLES)
        controller.handle("in the browser, click start")
        self.assertEqual(controller._snapshot.kwargs[0], {"hwnds": [1]})
        controller, _, _ = build(windows=self.TITLES, window_at=lambda x, y: 2)
        controller.handle("in explorer, click start")
        self.assertEqual(controller._snapshot.kwargs[0], {"hwnds": [2]})

    def test_a_covered_spot_is_refused(self):
        controller, backend, _ = build(windows=self.TITLES, window_at=lambda x, y: 99)
        report = controller.handle("in opera, click start")
        self.assertFalse(report.ok)
        self.assertIn("another window is on top", report.message)
        self.assertEqual(backend.calls, [])

    def test_an_unknown_window_is_reported(self):
        controller, backend, _ = build(windows=self.TITLES)
        report = controller.handle("in spotify, click play")
        self.assertFalse(report.ok)
        self.assertIn("couldn't find a window called 'spotify'", report.message)
        self.assertEqual(backend.calls, [])

    def test_the_covered_check_also_applies_to_dry_runs(self):
        controller, _, _ = build(windows=self.TITLES, dry_run=True, window_at=lambda x, y: 99)
        self.assertFalse(controller.handle("in opera, click start").ok)

    def test_ai_picks_work_inside_a_window_and_the_trace_names_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = control.Trace(Path(tmp) / "t.jsonl")
            controller, backend, _ = build(
                windows=self.TITLES,
                trace=trace,
                pick=lambda target, elements: ELEMENTS[1],
            )
            report = controller.handle("in opera, click the folders thing")
            self.assertTrue(report.ok)
            self.assertIn("[AI pick]", report.message)
            line = json.loads(trace.path.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(line["window"], "opera")
        self.assertEqual(len(backend.calls), 1)

    def test_unscoped_requests_are_unchanged(self):
        controller, _, _ = build(windows=self.TITLES)
        controller.handle("click start")
        self.assertEqual(controller._snapshot.kwargs[0], {})


class RiskyClickTests(unittest.TestCase):
    def test_risky_names_need_confirmation(self):
        asked = []

        def confirm(question):
            asked.append(question)
            return False

        controller, backend, _ = build(confirm=confirm)
        report = controller.handle("click close")
        self.assertFalse(report.ok)
        self.assertIn("Cancelled", report.message)
        self.assertEqual(len(asked), 1)
        self.assertEqual(backend.calls, [])

    def test_confirmed_risky_click_goes_through(self):
        controller, backend, _ = build(confirm=lambda _: True)
        self.assertTrue(controller.handle("click close").ok)
        self.assertEqual(backend.calls, [("click", 975, 20, 1, "left")])

    def test_safe_names_and_dry_runs_never_ask(self):
        def must_not_be_called(_):
            raise AssertionError("asked")

        controller, backend, _ = build(confirm=must_not_be_called)
        self.assertTrue(controller.handle("click start").ok)
        controller, backend, _ = build(confirm=must_not_be_called, dry_run=True)
        self.assertTrue(controller.handle("click close").ok)
        self.assertEqual(backend.calls, [])

    def test_the_risk_words(self):
        for name in ("Close", "Delete file", "Shut down", "Sign out", "Uninstall Discord"):
            self.assertTrue(control._is_risky(name), name)
        for name in ("Start", "File Explorer pinned", "Closest match", "Sign in"):
            self.assertFalse(control._is_risky(name), name)


class BrowserFocusTests(unittest.TestCase):
    WINDOWS = ("Claude chat - Opera",)

    def test_the_browser_is_brought_forward_before_anything_is_typed(self):
        asked = []

        def confirm(description):
            asked.append(description)
            return True

        controller, backend, _ = build(
            confirm=confirm, titles=["Terminal", "Claude chat - Opera"], windows=self.WINDOWS
        )
        report = controller.handle("go to soundcloud")
        self.assertTrue(report.ok)
        self.assertEqual(len(asked), 1)
        self.assertIn("bring the browser forward", asked[0])
        self.assertEqual(
            backend.calls,
            [
                ("click", 230, 775, 1, "left"),
                ("hotkey", "ctrl", "t"),
                ("write", "https://soundcloud.com"),
                ("press", "enter"),
            ],
        )

    def test_nothing_is_typed_if_the_browser_never_comes_forward(self):
        controller, backend, _ = build(title="Terminal", windows=self.WINDOWS)
        report = controller.handle("go to soundcloud")
        self.assertFalse(report.ok)
        self.assertIn("did not come forward", report.message)
        self.assertEqual(len(backend.calls), 1)  # only the taskbar click
        self.assertFalse([c for c in backend.calls if c[0] in ("write", "press", "hotkey")])

    def test_no_browser_window_means_no_action(self):
        controller, backend, _ = build(title="Terminal", windows=())
        report = controller.handle("go to soundcloud")
        self.assertFalse(report.ok)
        self.assertIn("couldn't find an open browser", report.message)
        self.assertEqual(backend.calls, [])

    def test_missing_taskbar_button_means_no_action(self):
        other = ("Totally other title - Opera",)
        controller, backend, _ = build(title="Terminal", windows=other)
        report = controller.handle("go to soundcloud")
        self.assertFalse(report.ok)
        self.assertIn("taskbar button", report.message)
        self.assertEqual(backend.calls, [])

    def test_dry_run_describes_the_whole_plan(self):
        controller, backend, _ = build(title="Terminal", windows=self.WINDOWS, dry_run=True)
        report = controller.handle("go to soundcloud")
        self.assertTrue(report.ok)
        self.assertIn("Claude chat", report.message)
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
    @classmethod
    def setUpClass(cls):
        logging.getLogger("hands").setLevel(logging.CRITICAL)  # hide the expected abort log

    @classmethod
    def tearDownClass(cls):
        logging.getLogger("hands").setLevel(logging.NOTSET)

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
