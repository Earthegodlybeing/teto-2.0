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

import apps
import config
import control
import hands
import llm
import screen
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

    def __init__(self, changes=True, elements=None):
        self.changes = changes
        self.elements = elements
        self.calls = 0
        self.kwargs = []

    def __call__(self, **kwargs):
        self.calls += 1
        self.kwargs.append(kwargs)
        image = Image.new("RGB", SIZE, (0, 0, 0))
        if self.calls > 1 and self.changes:
            image.paste((255, 255, 255), (0, 0, 500, 400))
        shown = [] if kwargs.get("use_uia") is False else list(self.elements or ELEMENTS)
        return Snapshot(image, shown)


OWN_HWND = 666  # Teto's own control panel in these tests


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
    elements=None,
    planner=None,
    notify=None,
    clock=None,
    sleeps=None,
    screen_factory=None,
    app_index=None,
    type_char=None,
    moved=None,
):
    backend = FakeBackend(size=SIZE)
    moved = [] if moved is None else moved  # windows the controller moved to Teto's screen (never real ones here)
    manager = hands.Hands(backend, confirm=confirm, dry_run=dry_run, abort_hotkey=None, type_char=type_char,
                          sleep=lambda seconds: None)  # fmt: skip
    sequence = list(titles or [title])

    def foreground():  # successive calls walk through titles; the last one repeats
        return sequence.pop(0) if len(sequence) > 1 else sequence[0]

    def find_windows(pattern):
        found = enumerate(windows, 1)
        return [(n, t) for n, t in found if re.search(pattern, t, re.IGNORECASE)]

    controller = control.Controller(
        manager,
        snapshot=(screen_factory or FakeScreen)(changes, elements)
        if screen_factory
        else FakeScreen(changes, elements),
        foreground_title=foreground,
        find_windows=find_windows,
        sites=SITES,
        trace=trace,
        settle=0,
        sleep=(lambda seconds: sleeps.append(seconds)) if sleeps is not None else (lambda _: None),
        pick=pick,
        window_at=window_at,
        planner=planner,
        notify=notify,
        app_index=app_index,
        **({"clock": clock} if clock else {}),
        move_window=lambda hwnd: (moved.append(hwnd), True)[1],
        own_window=lambda hwnd: hwnd == OWN_HWND,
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
        patcher = mock.patch.object(config, "NORMAL_APPS_TRUSTED", False)  # these test the "ask" rules themselves
        patcher.start()
        self.addCleanup(patcher.stop)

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

    def test_an_autopilot_run_picks_with_the_agent_model_and_typed_requests_with_the_picker_model(self):
        # miku browses, teto chats: a typed click must not load miku, and an agent step must not load teto
        seen = []

        def pick(target, elements, **kwargs):
            seen.append(kwargs)
            return ELEMENTS[1]

        with mock.patch.multiple(config, AGENT_MODEL="miku", PICKER_MODEL="teto"):
            controller, _, _ = build(pick=pick)
            controller.handle("click the folders thing")
            controller.begin_agent()
            controller.act("click the folders thing", "open the folder")
        self.assertEqual(seen, [{}, {"model": "miku"}])
        seen.clear()
        with mock.patch.multiple(config, AGENT_MODEL="teto", PICKER_MODEL="teto"):  # one model: nothing to pass
            controller, _, _ = build(pick=pick)
            controller.begin_agent()
            controller.act("click the folders thing", "open the folder")
        self.assertEqual(seen, [{}])

    def test_teto_is_chat_agent_and_picker_so_nothing_swaps(self):  # since 2026-11-09 (Gemma 4 26B A4B)
        self.assertEqual((config.AGENT_MODEL, config.PICKER_MODEL), ("teto", "teto"))
        self.assertGreaterEqual(config.TIMEOUT_BY_ALIAS["teto"], 120)  # her first call after a load includes it
        self.assertEqual(config.MODEL_ALIASES["teto"][0], "teto@q4_k_m")  # exact id first: never an MTP drafter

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
        self.assertTrue(report.refused)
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

    def test_a_negated_action_word_in_the_goal_does_not_unlock_the_click(self):
        # "...message hi, but don't send it" contains the word "send": it must not allow the Send button
        blocked = control.ai_blocked_word
        for goal in (
            "text knoxy on instagram, message hi, but don't send it",
            "message hi, but do not send it",
            "message hi without sending it",
            "message hi and stop sending",
            "never send anything",
            "you can't send it",
        ):
            with self.subTest(goal=goal):
                self.assertEqual(blocked("Send", goal), "send")
        self.assertIsNone(blocked("Send", "message hi and send it"))
        self.assertIsNone(blocked("Send", "send hi to knoxy"))
        self.assertEqual(blocked("Post", "message hi and send it, don't post it"), "post")  # per word, not per goal
        self.assertIsNone(blocked("Send", "message hi and send it, don't post it"))

    def test_asked_for(self):
        asked = control.asked_for
        self.assertTrue(asked("send", "send hi to knoxy"))
        self.assertTrue(asked("delete", "deleting the draft"))  # other forms of the word count
        self.assertTrue(asked("sign out", "sign out of github"))
        self.assertTrue(asked("stop", "click stop"))
        self.assertFalse(asked("stop", "don't stop the video"))
        self.assertFalse(asked("send", "text knoxy on instagram, message teto worked!, but don't press enter"))  # absent
        self.assertFalse(asked("synchronize", "git changes"))
        self.assertFalse(asked("send", "he said no but then send the pic"))  # unsure counts as "not asked"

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

    def test_a_window_named_at_the_end_is_used_when_it_is_open(self):
        controller, backend, _ = build(windows=self.TITLES)
        report = controller.handle("can you click start in opera?")  # like "click File in Visual Studio"
        self.assertTrue(report.ok, report.message)
        self.assertEqual(controller._snapshot.kwargs[:2], [{}, {"hwnds": [1]}])  # the screen, then that window
        self.assertEqual(backend.calls, [("click", 30, 775, 1, "left")])

    def test_a_name_with_in_is_tried_whole_first_and_a_missing_window_changes_nothing(self):
        elements = [*ELEMENTS, Element(7, "Sign in with Google", "Button", (300, 300, 400, 330))]
        controller, backend, _ = build(windows=self.TITLES, elements=elements)
        self.assertTrue(controller.handle("click sign in with google").ok)
        self.assertEqual(controller._snapshot.kwargs[0], {})  # read the screen, not a window called "with google"
        controller, backend, _ = build(windows=self.TITLES)
        report = controller.handle("click play in spotify")
        self.assertFalse(report.ok)
        self.assertIn("'play in spotify'", report.message)
        self.assertEqual(backend.calls, [])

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
        self.assertEqual(asked, [])  # a known site is safe: no popup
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
    def test_known_site_opens_in_a_new_tab_without_asking(self):
        asked = []

        def confirm(description):
            asked.append(description)
            return True

        controller, backend, _ = build(confirm=confirm, title="Claude - Opera")
        report = controller.handle("open soundcloud")
        self.assertTrue(report.ok)
        self.assertEqual(asked, [])  # known site = safe = automatic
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

    def test_an_unknown_address_asks_and_can_be_cancelled(self):
        controller, backend, _ = build(confirm=lambda _: False, title="Claude - Opera")
        report = controller.handle("go to example.org")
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
        patcher = mock.patch.object(config, "NORMAL_APPS_TRUSTED", False)  # these test the "ask" rules themselves
        patcher.start()
        self.addCleanup(patcher.stop)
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
        controller, backend, _ = build()  # a keyboard without Unicode typing (not Windows)
        report = controller.handle("type zażółć")
        self.assertFalse(report.ok)
        self.assertIn("Could not do that", report.message)
        self.assertEqual(backend.calls, [])

    def test_polish_text_is_typed_where_unicode_typing_exists(self):
        typed = []
        controller, backend, _ = build(type_char=typed.append)
        report = controller.handle("type zażółć gęślą jaźń")
        self.assertTrue(report.ok, report.message)
        self.assertEqual("".join(typed), "zażółć gęślą jaźń")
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


FORM = [
    Element(1, "Search", "Edit", (100, 10, 400, 40)),
    Element(2, "Play", "Button", (420, 10, 470, 40)),
    Element(3, "Delete", "Button", (480, 10, 540, 40)),
    Element(4, "Message", "Edit", (100, 60, 400, 90)),
    Element(5, "Password", "Edit", (100, 110, 400, 140)),
]


class AutonomyTests(unittest.TestCase):
    """Safe things run by themselves, a bit dangerous things ask."""

    def setUp(self):
        self.asked = []
        self.notes = []

    def confirm(self, question):
        self.asked.append(question)
        return True

    def make(self, **kwargs):
        kwargs.setdefault("confirm", self.confirm)
        kwargs.setdefault("elements", FORM)
        kwargs.setdefault("notify", self.notes.append)
        return build(**kwargs)

    def test_a_search_chain_runs_without_a_single_question(self):
        controller, backend, _ = self.make()
        report = controller.handle("click search, type lo-fi and press enter")
        self.assertTrue(report.ok, report.message)
        self.assertEqual(self.asked, [])
        self.assertEqual(
            [call[0] for call in backend.calls], ["click", "write", "press"]
        )
        self.assertIn("Chain done (3/3)", report.message)

    def test_typing_into_a_message_box_asks(self):
        controller, _backend, _ = self.make()
        report = controller.handle("click message, type hello there")
        self.assertTrue(report.ok)
        self.assertEqual(len(self.asked), 1)
        self.assertIn("hello there", self.asked[0])
        self.assertIn("not a search box", self.asked[0])

    def test_a_denied_question_stops_the_chain(self):
        controller, backend, _ = self.make(confirm=lambda q: not q.startswith("type"))
        report = controller.handle("click message, type hello there, click play")
        self.assertFalse(report.ok)
        self.assertIn("Stopped after 1/3", report.message)
        self.assertEqual([c[0] for c in backend.calls], ["click"])  # no write, no 'play' click

    def test_typing_into_a_password_field_asks_even_in_a_search_looking_chain(self):
        controller, _backend, _ = self.make()
        controller.handle("click password and type hunter2")
        self.assertEqual(len(self.asked), 1)

    def test_enter_after_a_confirmed_non_search_text_still_asks(self):
        patcher = mock.patch.object(config, "NORMAL_APPS_TRUSTED", False)  # these test the "ask" rules themselves
        patcher.start()
        self.addCleanup(patcher.stop)
        controller, _backend, _ = self.make()
        controller.handle("click message, type hi and press enter")
        self.assertEqual(len(self.asked), 2)  # the typing and the Enter

    def test_a_lone_type_with_no_field_asks(self):
        controller, _, _ = self.make()
        controller.handle("type hello")
        self.assertEqual(len(self.asked), 1)

    def test_risky_click_inside_a_chain_asks(self):
        controller, _backend, _ = self.make()
        report = controller.handle("click play then click delete")
        self.assertTrue(report.ok)
        self.assertEqual(len(self.asked), 1)
        self.assertIn("Delete", self.asked[0])

    def test_navigation_keys_are_automatic(self):
        controller, _, _ = self.make()
        self.assertTrue(controller.handle("press tab and press esc").ok)
        self.assertEqual(self.asked, [])

    def test_known_site_chain_waits_for_the_page(self):
        sleeps = []
        controller, _backend, _ = self.make(title="Claude - Opera", sleeps=sleeps)
        report = controller.handle("go to soundcloud, click search")
        self.assertTrue(report.ok, report.message)
        self.assertIn(config.PAGE_LOAD_WAIT, sleeps)
        self.assertEqual(self.asked, [])

    def test_auto_approve_can_be_switched_off(self):
        controller, _, _ = self.make()
        with mock.patch.object(config, "AUTO_APPROVE_SAFE", False):
            controller.handle("click search and type lo-fi")
        self.assertEqual(len(self.asked), 1)

    def test_sensitive_window_asks_for_the_search_typing_too(self):
        controller, _, _ = self.make(title="mBank - Opera")
        controller.handle("click search and type lo-fi")
        self.assertTrue(any("sensitive" in q for q in self.asked))


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.notes = []

    def make(self, **kwargs):
        kwargs.setdefault("confirm", lambda q: self.asked.append(q) or True)
        kwargs.setdefault("elements", FORM)
        kwargs.setdefault("notify", self.notes.append)
        return build(**kwargs)

    def test_stops_at_the_first_failure_and_does_nothing_after_it(self):
        sleeps = []
        controller, backend, _ = self.make(sleeps=sleeps)
        report = controller.handle("click nothing like this, click play")
        self.assertFalse(report.ok)
        self.assertIn("Stopped after 0/2", report.message)
        self.assertEqual(backend.calls, [])
        self.assertEqual(sleeps.count(config.CHAIN_RETRY_WAIT), config.CHAIN_RETRIES)

    def test_a_target_that_appears_late_is_found_by_retrying(self):
        class Late(FakeScreen):
            def __call__(self, **kwargs):
                snap = super().__call__(**kwargs)
                if kwargs.get("use_uia") is not False and self.uia_calls < 2:
                    snap.elements[:] = [e for e in snap.elements if e.name != "Play"]
                if kwargs.get("use_uia") is not False:
                    self.uia_calls += 1
                return snap

            uia_calls = 0

        controller, backend, _ = self.make(screen_factory=Late)
        report = controller.handle("click search then click play")
        self.assertTrue(report.ok, report.message)
        self.assertEqual([c[0] for c in backend.calls], ["click", "click"])
        self.assertTrue(any("waiting" in n for n in self.notes))

    def test_ambiguous_target_does_not_retry(self):
        sleeps = []
        elements = [Element(1, "Play", "Button", (0, 0, 10, 10)), Element(2, "Play", "Button", (20, 0, 30, 10))]
        controller, _, _ = self.make(elements=elements, sleeps=sleeps)
        report = controller.handle("click play and click play")
        self.assertFalse(report.ok)
        self.assertNotIn(config.CHAIN_RETRY_WAIT, sleeps)

    def test_stop_between_steps(self):
        controller, backend, manager = self.make()
        controller._notify = lambda text: manager.abort() if text.startswith("(1/3)") else None
        report = controller.handle("click search, click play, click play")
        self.assertFalse(report.ok)
        self.assertIn("Stopped after 1/3", report.message)
        self.assertIn("stopped", report.message)
        self.assertEqual(len(backend.calls), 1)

    def test_time_limit(self):
        ticks = iter([0, 1, 500, 501, 502, 503])
        controller, _backend, _ = self.make(clock=lambda: next(ticks))
        report = controller.handle("click search, click play")
        self.assertFalse(report.ok)
        self.assertIn("longer than", report.message)

    def test_too_many_steps_run_nothing(self):
        controller, backend, _ = self.make()
        text = " and ".join(["press tab"] * (config.CHAIN_MAX_STEPS + 1))
        report = controller.handle(text)
        self.assertFalse(report.ok)
        self.assertIn("at most", report.message)
        self.assertEqual(backend.calls, [])

    def test_dry_run_describes_every_step_and_asks_nothing(self):
        controller, backend, _ = self.make(dry_run=True)
        report = controller.handle("click search, type lo-fi and press enter")
        self.assertTrue(report.ok)
        self.assertEqual(backend.calls, [])
        self.assertEqual(self.asked, [])
        self.assertEqual(len([n for n in self.notes if n.startswith("(")]), 3)

    def test_typed_text_is_not_in_the_summary_or_the_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.jsonl"
            controller, _, _ = self.make(trace=control.Trace(path))
            report = controller.handle("click search and type hunter2 and press enter")
            self.assertNotIn("hunter2", report.message)
            self.assertIn("text hidden", report.message)
            self.assertNotIn("hunter2", path.read_text(encoding="utf-8"))

    def test_progress_is_announced_step_by_step(self):
        controller, _, _ = self.make()
        controller.handle("click search, click play")
        self.assertTrue(self.notes[0].startswith("(1/2) ok"))
        self.assertTrue(self.notes[1].startswith("(2/2) ok"))


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.notes = []
        self.requests = []

    def planner(self, steps):
        def plan(text):
            self.requests.append(text)
            if isinstance(steps, Exception):
                raise steps
            return steps

        return plan

    def make(self, steps):
        return build(
            elements=FORM, planner=self.planner(steps), notify=self.notes.append, confirm=lambda q: True
        )

    def test_unclear_requests_go_to_the_planner_and_the_plan_is_announced(self):
        controller, backend, _ = self.make(["click search", "type lo-fi", "press enter"])
        report = controller.handle("look up lo-fi for me")
        self.assertTrue(report.ok, report.message)
        self.assertTrue(self.notes[0].startswith("(plan: click search -> type lo-fi"))
        self.assertEqual([c[0] for c in backend.calls], ["click", "write", "press"])

    def test_a_click_that_swallowed_more_steps_goes_to_the_planner(self):
        controller, backend, _ = self.make(["click search", "type lo-fi", "press enter", "click play"])
        text = "in opera, click the search box, type lo-fi and press enter then pick one song and click"
        report = controller.handle(text)
        self.assertEqual(self.requests, [text])  # the planner got the whole request
        self.assertTrue(report.ok, report.message)
        self.assertEqual(len(backend.calls), 4)  # not one giant click

    def test_without_a_planner_a_normal_click_still_works(self):
        controller, backend, _ = build(elements=FORM)
        self.assertTrue(controller.handle("click save and close").ok is False)  # not found, no crash
        self.assertEqual(backend.calls, [])

    def test_and_inside_a_name_is_not_compound(self):
        controller, _, _ = self.make(["click play"])
        controller.handle("click terms and conditions")
        self.assertEqual(self.requests, [])

    def test_clear_requests_never_call_the_planner(self):
        controller, _, _ = self.make(["click play"])
        controller.handle("click play")
        controller.handle("click search and click play")
        self.assertEqual(self.requests, [])

    def test_an_empty_plan_falls_back_to_the_help_text(self):
        controller, backend, _ = self.make([])
        report = controller.handle("tell me a joke")
        self.assertFalse(report.ok)
        self.assertIn("I can open or click", report.message)
        self.assertEqual(backend.calls, [])

    def test_a_bad_plan_is_reported_and_nothing_runs(self):
        import chain

        controller, backend, _ = self.make(chain.PlanError("the plan was not JSON"))
        report = controller.handle("do something clever")
        self.assertFalse(report.ok)
        self.assertIn("not JSON", report.message)
        self.assertEqual(backend.calls, [])

    def test_a_model_outage_is_reported(self):
        controller, _, _ = self.make(llm.LLMError("server down"))
        report = controller.handle("do something clever")
        self.assertFalse(report.ok)
        self.assertIn("server down", report.message)

    def test_planned_steps_still_go_through_the_policy(self):
        asked = []
        controller, _, _ = build(
            elements=FORM,
            planner=self.planner(["click message", "type hi"]),
            confirm=lambda q: asked.append(q) or True,
        )
        controller.handle("write hi in the message box please")  # planner decides the steps
        self.assertEqual(len(asked), 1)


ACTIONS = [
    Element(1, "Play", "Button", (10, 10, 60, 40)),
    Element(2, "Send", "Button", (70, 10, 120, 40)),
    Element(3, "Buy now", "Button", (130, 10, 200, 40)),
    Element(4, "Search", "Edit", (210, 10, 400, 40)),
]


class FakeAutopilot:
    def __init__(self):
        self.goals = []

    def run(self, goal):
        self.goals.append(goal)
        return control.Report(True, "autopilot ran")


class AgentModeTests(unittest.TestCase):
    """Model-chosen steps: same rules as typed requests, plus the action-word block."""

    def make(self, **kwargs):
        return build(elements=ACTIONS, confirm=lambda q: True, **kwargs)

    def test_act_refuses_action_words_the_goal_does_not_mention(self):
        controller, backend, _ = self.make()
        for step in ("click send", "click buy now"):
            report = controller.act(step, "play a lo-fi song")
            self.assertFalse(report.ok, step)
            self.assertIn("doesn't mention it", report.message)
        self.assertEqual(backend.calls, [])

    def test_act_allows_an_action_word_the_goal_contains(self):
        controller, backend, _ = self.make()
        self.assertTrue(controller.act("click send", "send the message").ok)
        self.assertEqual(len(backend.calls), 1)

    def test_act_allows_normal_clicks_and_resets_the_goal(self):
        controller, _, _ = self.make()
        self.assertTrue(controller.act("click play", "play a song").ok)
        self.assertIsNone(controller._agent_goal)
        # a typed request afterwards is not subject to the goal rule
        self.assertTrue(controller.handle("click buy now").ok)

    def test_agent_cannot_type_before_clicking_a_field(self):
        controller, backend, _ = self.make()
        report = controller.act("type lo-fi", "search")
        self.assertFalse(report.ok)
        self.assertIn("click a text field first", report.message)
        self.assertEqual(backend.calls, [])

    def test_the_agent_types_exactly_what_the_step_says_but_a_spoken_request_loses_its_punctuation(self):
        controller, backend, _ = self.make()
        controller.begin_agent()
        controller.act("click search", "search")
        controller.act("type teto worked!", "search")
        self.assertIn(("write", "teto worked!"), backend.calls)
        controller.handle("click search")
        controller.handle("type hello?")
        self.assertIn(("write", "hello"), backend.calls)

    def test_a_new_agent_run_forgets_an_old_click(self):
        controller, _backend, _ = self.make()
        controller.handle("click search")
        controller.begin_agent()
        self.assertFalse(controller.act("type lo-fi", "search").ok)
        controller.act("click search", "search")
        self.assertTrue(controller.act("type lo-fi", "search").ok)

    def test_keys_are_refused_while_teto_herself_is_in_front(self):
        controller, backend, _ = self.make(title="Teto 2.0")
        for text in ("type hello", "press enter"):
            report = controller.handle(text)
            self.assertFalse(report.ok, text)
            self.assertIn("own window", report.message)
        self.assertEqual(backend.calls, [])

    def test_own_window_rule_does_not_apply_to_clicks_or_dry_runs(self):
        controller, _backend, _ = self.make(title="Teto 2.0")
        self.assertTrue(controller.handle("click play").ok)
        dry, _, _ = build(title="Teto 2.0", dry_run=True)
        self.assertTrue(dry.handle("type hello").ok)

    def test_observe_returns_title_and_elements(self):
        controller, _, _ = self.make(title="YouTube - Opera")
        title, elements = controller.observe()
        self.assertEqual(title, "YouTube - Opera")
        self.assertEqual([e.name for e in elements], [e.name for e in ACTIONS])

    def test_observe_a_named_window_and_a_missing_one(self):
        controller, _, _ = self.make(windows=("YouTube - Opera",))
        title, _ = controller.observe("opera")
        self.assertEqual(title, "YouTube - Opera")
        with self.assertRaises(screen.ScreenError):
            controller.observe("firefox")

    def test_observe_reads_with_the_bigger_budget_and_reports_truncation(self):
        class Big(FakeScreen):
            def __call__(self, **kwargs):
                snap = super().__call__(**kwargs)
                snap.truncated = True
                return snap

        controller, _, _ = self.make(windows=("YouTube - Opera",), screen_factory=Big)
        controller.observe("opera")
        self.assertEqual(controller._snapshot.kwargs[-1]["max_nodes"], config.AGENT_UIA_MAX_NODES)
        self.assertEqual(controller._snapshot.kwargs[-1]["timeout"], config.AGENT_UIA_TIMEOUT)
        self.assertTrue(controller.last_view.truncated)
        self.assertEqual(controller.last_view.title, "YouTube - Opera")

    def test_with_several_matching_windows_the_one_in_front_is_read(self):
        controller, _, _ = self.make(
            windows=("Opera Sidebar", "YouTube - Opera"), title="YouTube - Opera"
        )
        title, _ = controller.observe("opera")
        self.assertEqual(title, "YouTube - Opera")

    def test_unclear_requests_go_to_the_autopilot_when_there_is_one(self):
        controller, backend, _ = self.make()
        controller.autopilot = FakeAutopilot()
        text = "in opera, click the search box, type lo-fi then pick one song and click"
        self.assertEqual(controller.handle(text).message, "autopilot ran")
        self.assertEqual(controller.autopilot.goals, [text])
        self.assertEqual(backend.calls, [])

    def test_open_then_do_something_inside_the_app_goes_to_the_autopilot(self):
        # the real request: the target of "open" swallowed "and text ... then send"
        controller, backend, _ = self.make()
        controller.autopilot = FakeAutopilot()
        text = "in opera, open instagram and text knoxy :3 ( i love you ) then send"
        self.assertEqual(controller.handle(text).message, "autopilot ran")
        self.assertEqual(controller.autopilot.goals, [text])
        self.assertEqual(backend.calls, [])

    def test_names_with_and_in_them_are_still_one_request(self):
        controller, _, _ = self.make()
        controller.autopilot = FakeAutopilot()
        for text in ("open Tom and Jerry", "click Save and Close", "click Find and Replace"):
            with self.subTest(text=text):
                controller.handle(text)
        self.assertEqual(controller.autopilot.goals, [])

    def test_clear_requests_and_clear_chains_never_use_the_autopilot(self):
        controller, _, _ = self.make()
        controller.autopilot = FakeAutopilot()
        controller.handle("click play")
        controller.handle("click play, click search")
        self.assertEqual(controller.autopilot.goals, [])

    def test_agent_flag_forces_the_autopilot_even_for_a_clear_request(self):
        controller, _, _ = self.make()
        controller.autopilot = FakeAutopilot()
        self.assertTrue(controller.handle("click play", agent=True).ok)
        self.assertEqual(controller.autopilot.goals, ["click play"])

    def test_agent_flag_without_an_autopilot_says_so(self):
        controller, _, _ = self.make()
        report = controller.handle("anything", agent=True)
        self.assertFalse(report.ok)
        self.assertIn("not available", report.message)



class SpelledAlikeClickTests(unittest.TestCase):
    """2026-10-14 review: "click play" clicked "Pay now" with no question, as if it were the name."""

    def test_a_click_found_only_by_spelling_asks_first_and_says_so(self):
        patcher = mock.patch.object(config, "NORMAL_APPS_TRUSTED", False)  # these test the "ask" rules themselves
        patcher.start()
        self.addCleanup(patcher.stop)
        asked = []
        slave = [Element(1, "Slave mode", "Button", (10, 10, 50, 30)), Element(2, "Help", "Button", (60, 10, 99, 30))]
        controller, backend, _ = build(elements=slave, confirm=lambda q: asked.append(q) or False)
        report = controller.handle("click save")
        self.assertFalse(report.ok)
        self.assertEqual(backend.calls, [])  # you said no, so nothing was clicked
        self.assertIn("'Slave mode'", asked[0])
        self.assertIn("only spelled alike", asked[0])

    def test_an_action_word_found_only_by_spelling_is_refused_without_asking(self):
        asked = []
        pay = [Element(1, "Pay now", "Button", (10, 10, 50, 30)), Element(2, "Settings", "Button", (60, 10, 99, 30))]
        controller, backend, _ = build(elements=pay, confirm=lambda q: asked.append(q) or True)
        report = controller.handle("click play")
        self.assertTrue(report.refused)
        self.assertIn("'pay'", report.message)
        self.assertEqual((backend.calls, asked), ([], []))

    def test_in_agent_mode_an_action_word_found_by_spelling_is_refused_outright(self):
        pay = [Element(1, "Pay now", "Button", (10, 10, 50, 30))]
        controller, backend, _ = build(elements=pay)
        report = controller.act("click play", "play lo-fi on youtube")
        self.assertTrue(report.refused)
        self.assertIn("'pay'", report.message)
        self.assertEqual(backend.calls, [])

    def test_an_exact_name_still_clicks_without_asking(self):
        asked = []
        controller, backend, _ = build(confirm=lambda q: asked.append(q) or True)
        self.assertTrue(controller.handle("click start").ok)
        self.assertEqual(asked, [])
        self.assertEqual(len(backend.calls), 1)

if __name__ == "__main__":
    unittest.main()


class FakeIndex:
    """Stands in for apps.AppIndex: a fixed list, and a record of what was started."""

    def __init__(self, names=("Spotify", "Visual Studio Code", "Windows PowerShell", "Notepad"), fail=None, broken=False):
        self.list = [apps.App(name, f"id-{i}") for i, name in enumerate(names)]
        self.started = []
        self.fail = fail
        self.broken = broken

    def find(self, query):
        if self.broken:
            raise apps.AppError("no list")
        return apps.match(query, self.list)

    def start(self, app):
        if self.fail:
            raise apps.AppError(self.fail)
        self.started.append(app.name)


class AppLaunchTests(unittest.TestCase):
    def test_an_app_that_is_not_on_screen_is_started_by_name(self):
        index = FakeIndex()
        controller, backend, _ = build(app_index=index, titles=["Notes", "Spotify Free"])
        report = controller.handle("open spotify")
        self.assertTrue(report.ok, report.message)
        self.assertEqual(index.started, ["Spotify"])
        self.assertEqual(backend.calls, [])  # started by code, no clicking
        self.assertIn("started 'Spotify'", report.message)
        self.assertIn("its window is up", report.message)

    def test_a_button_on_screen_still_wins(self):
        index = FakeIndex(names=("File Explorer",))
        controller, backend, _ = build(app_index=index)
        report = controller.handle("open file explorer")
        self.assertTrue(report.ok)
        self.assertEqual(index.started, [])
        self.assertEqual(len(backend.calls), 1)

    def test_aliases_work(self):
        index = FakeIndex()
        controller, _, _ = build(app_index=index)
        self.assertTrue(controller.handle("open vs code").ok)
        self.assertEqual(index.started, ["Visual Studio Code"])

    def test_a_window_that_never_shows_is_reported_honestly(self):
        index = FakeIndex()
        controller, _, _ = build(app_index=index)
        report = controller.handle("open notepad")
        self.assertTrue(report.ok)
        self.assertIn("can't see its window yet", report.message)

    def test_the_window_is_found_by_its_title(self):
        index = FakeIndex()
        controller, _, _ = build(app_index=index, windows=["Untitled - Notepad"])
        self.assertIn("its window is up", controller.handle("open notepad").message)

    def test_shells_and_admin_tools_ask_first(self):
        asked = []
        index = FakeIndex()
        controller, _, _ = build(app_index=index, confirm=lambda q: asked.append(q) or False)
        report = controller.handle("open windows powershell")
        self.assertFalse(report.ok)
        self.assertTrue(report.refused)
        self.assertEqual(index.started, [])
        self.assertIn("PowerShell", asked[0])
        self.assertIn("can change the PC", asked[0])

    def test_saying_yes_starts_it(self):
        index = FakeIndex()
        controller, _, _ = build(app_index=index, confirm=lambda q: True)
        self.assertTrue(controller.handle("open windows powershell").ok)
        self.assertEqual(index.started, ["Windows PowerShell"])

    def test_a_spelling_guess_asks_first(self):
        asked = []
        index = FakeIndex()
        controller, _, _ = build(app_index=index, confirm=lambda q: asked.append(q) or False)
        report = controller.handle("open spotfy")
        self.assertFalse(report.ok)
        self.assertIn("spelled alike", asked[0])
        self.assertEqual(index.started, [])

    def test_several_matches_ask_which(self):
        index = FakeIndex(names=("Microsoft Word", "Microsoft Excel", "Notepad"))
        controller, _, _ = build(app_index=index)
        report = controller.handle("open microsoft")
        self.assertFalse(report.ok)
        self.assertEqual(set(report.choices), {"Microsoft Word", "Microsoft Excel"})
        self.assertEqual(index.started, [])

    def test_dry_run_starts_nothing(self):
        index = FakeIndex()
        controller, _, _ = build(app_index=index, dry_run=True)
        report = controller.handle("open spotify")
        self.assertTrue(report.ok)
        self.assertIn("dry run", report.message)
        self.assertEqual(index.started, [])

    def test_a_path_or_command_is_never_started(self):
        index = FakeIndex()
        picks = []
        controller, _, _ = build(app_index=index, pick=lambda target, elements: picks.append(target))
        for request in (r"open C:\Windows\System32\cmd.exe", "open cmd /c calc", "open ..\\evil.exe"):
            controller.handle(request)
        self.assertEqual(index.started, [])

    def test_unknown_names_fall_through_to_the_picker(self):
        index = FakeIndex()
        picked = []

        def pick(target, elements):
            picked.append(target)

        controller, _, _ = build(app_index=index, pick=pick)
        report = controller.handle("open the weather widget")
        self.assertFalse(report.ok)
        self.assertEqual(picked, ["weather widget"])

    def test_an_unreadable_list_falls_back_to_the_old_behaviour(self):
        controller, _, _ = build(app_index=FakeIndex(broken=True))
        report = controller.handle("open spotify")
        self.assertFalse(report.ok)
        self.assertIn("couldn't find 'spotify' on screen", report.message)

    def test_a_failed_start_is_reported(self):
        controller, _, _ = build(app_index=FakeIndex(fail="it is not installed any more"))
        report = controller.handle("open spotify")
        self.assertFalse(report.ok)
        self.assertIn("not installed any more", report.message)

    def test_inside_a_named_window_the_launcher_is_not_used(self):
        index = FakeIndex()
        controller, _, _ = build(app_index=index, windows=["Notes"])
        controller.handle("in notes, open spotify")
        self.assertEqual(index.started, [])

    def test_the_switch_in_config_turns_it_off(self):
        index = FakeIndex()
        controller, _, _ = build(app_index=index)
        with mock.patch.object(config, "APPS_ENABLED", False):
            controller.handle("open spotify")
        self.assertEqual(index.started, [])

    def test_in_agent_mode_the_user_must_have_named_the_app(self):
        asked = []
        index = FakeIndex()
        controller, _, _ = build(app_index=index, confirm=lambda q: asked.append(q) or False)
        controller._agent_goal = "play something on youtube"
        report = controller.handle("open spotify")
        self.assertFalse(report.ok)
        self.assertIn("you did not name it", asked[0])
        controller._agent_goal = "play lo-fi on spotify"
        self.assertTrue(controller.handle("open spotify").ok)


class WorkScreenTests(unittest.TestCase):
    """Teto's workspace is her own screen (Dawid 2026-10-23): the windows she works in are moved there."""

    TITLES = ("Clover - YouTube - Opera", "Home - File Explorer")

    def test_a_named_window_is_moved_to_her_screen_first(self):
        moved = []
        controller, _, _ = build(windows=self.TITLES, moved=moved)
        self.assertTrue(controller.handle("in opera, click start").ok)
        self.assertEqual(moved, [1])

    def test_a_dry_run_moves_nothing(self):
        moved = []
        controller, _, _ = build(windows=self.TITLES, moved=moved, dry_run=True)
        controller.handle("in opera, click start")
        self.assertEqual(moved, [])

    def test_the_setting_can_switch_it_off(self):
        moved = []
        controller, _, _ = build(windows=self.TITLES, moved=moved)
        with mock.patch.object(config, "WORK_SCREEN_MOVE_WINDOWS", False):
            controller.handle("in opera, click start")
        self.assertEqual(moved, [])

    def test_an_app_she_starts_goes_to_her_screen(self):
        moved = []
        index = FakeIndex()
        controller, _, _ = build(app_index=index, windows=["Untitled - Notepad", "Notepad++"], moved=moved)
        report = controller.handle("open notepad")
        self.assertIn("its window is up on my screen", report.message)
        self.assertEqual(moved, [1, 2])  # every window with its name

    def test_a_window_that_will_not_move_is_not_claimed(self):
        index = FakeIndex()
        controller, _, _ = build(app_index=index, windows=["Untitled - Notepad"])
        controller._move_window = lambda hwnd: False  # an administrator's window
        report = controller.handle("open notepad")
        self.assertIn("its window is up)", report.message)


class OwnWindowTests(unittest.TestCase):
    """She ignores her control panel (Dawid 2026-10-23: "how about she ignore her control panel")."""

    def test_a_spot_under_her_own_window_is_never_clicked(self):
        for dry in (False, True):
            controller, backend, _ = build(window_at=lambda x, y: OWN_HWND, dry_run=dry)
            report = controller.handle("click start")
            self.assertFalse(report.ok)
            self.assertIn("Teto control panel", report.message)
            self.assertEqual(backend.calls, [])

    def test_her_window_is_never_a_target_or_moved(self):
        moved = []
        controller, backend, _ = build(windows=("Teto 2.0  ·  LIVE", "Notes - Notepad"), moved=moved)
        report = controller.handle("in teto, click play")
        self.assertFalse(report.ok)
        self.assertIn("couldn't find a window called 'teto'", report.message)
        self.assertEqual((moved, backend.calls), ([], []))

    def test_an_app_named_like_her_is_placed_but_she_is_not(self):
        moved = []
        index = FakeIndex(names=("Teto",))
        controller, _, _ = build(app_index=index, windows=("Teto 2.0", "Teto - fan wiki - Opera"), moved=moved)
        controller.handle("open teto")
        self.assertEqual(moved, [2])


class NormalAppTests(unittest.TestCase):
    """Dawid 2026-10-26: "allow her to use apps like normal" (normal keys + clicks, except core system apps and VS Code).
    The default test window is "Notes", an ordinary app."""

    def setUp(self):
        self.asked = []

    def confirm(self, question):
        self.asked.append(question)
        return True

    def pick(self, target, elements):
        return ELEMENTS[1]

    def test_a_guessed_click_in_a_normal_app_runs_without_a_question(self):
        controller, backend, _ = build(confirm=self.confirm, pick=self.pick)
        report = controller.handle("click the folders thing")
        self.assertTrue(report.ok)
        self.assertEqual(self.asked, [])
        self.assertEqual(backend.calls, [("click", 80, 775, 1, "left")])
        self.assertIn("[AI pick]", report.message)  # still said in the report

    def test_a_guessed_click_in_vs_code_still_asks(self):
        controller, _backend, _ = build(confirm=self.confirm, pick=self.pick, title="main.py - teto2 - Visual Studio Code")
        controller.handle("click the folders thing")
        self.assertEqual(len(self.asked), 1)
        self.assertIn("picked by the AI", self.asked[0])

    def test_an_everyday_key_in_a_normal_app_runs_without_a_question(self):
        controller, backend, _ = build(confirm=self.confirm)
        report = controller.handle("press ctrl+s")
        self.assertTrue(report.ok)
        self.assertEqual((self.asked, backend.calls), ([], [("hotkey", "ctrl", "s")]))

    def test_the_same_key_in_a_terminal_or_a_browser_asks(self):
        for title in ("Windows PowerShell", "Claude - Opera"):
            self.asked.clear()
            controller, _backend, _ = build(confirm=self.confirm, title=title)
            controller.handle("press ctrl+s")
            self.assertEqual(len(self.asked), 1, title)

    def test_typing_text_into_a_normal_app_field_still_asks(self):
        controller, _, _ = build(confirm=self.confirm)
        controller.handle("type hello")
        self.assertEqual(len(self.asked), 1)  # "I don't know which field": typing is not part of this change

