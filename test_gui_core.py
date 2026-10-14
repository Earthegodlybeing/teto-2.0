"""test_gui_core.py - threads and fakes, no Qt, no server.

Run with:  python -m unittest -v
"""
import threading
import unittest

import gui_core


class FakeHands:
    def __init__(self):
        self.calls = []

    def abort(self):
        self.calls.append("abort")

    def reset_abort(self):
        self.calls.append("reset")


class FakeSession:
    def __init__(self, handler=None):
        self.current = "teto"
        self.handler = handler or (lambda text: [f"echo {text}"])
        self.seen = []

    def handle(self, text):
        self.seen.append(text)
        return self.handler(text)


class Recorder:
    def __init__(self):
        self.events = []
        self.cond = threading.Condition()

    def __call__(self, kind, payload):
        with self.cond:
            self.events.append((kind, payload))
            self.cond.notify_all()

    def wait_for(self, kind, count=1, timeout=3):
        with self.cond:
            ok = self.cond.wait_for(
                lambda: sum(k == kind for k, _ in self.events) >= count, timeout
            )
        assert ok, f"timed out waiting for {kind}: {self.events}"

    def kinds(self):
        return [k for k, _ in self.events]


def build(handler=None, status=None):
    rec = Recorder()
    hands = FakeHands()
    bridge = gui_core.ConfirmBridge(lambda d: rec("confirm", d), timeout=0.3)
    session = FakeSession(handler)
    engine = gui_core.Engine(session, hands, bridge, rec, status=status)
    return engine, rec, hands, bridge, session


class ConfirmBridgeTests(unittest.TestCase):
    def ask_in_thread(self, bridge):
        result = []
        thread = threading.Thread(target=lambda: result.append(bridge.confirm("click X")))
        thread.start()
        return thread, result

    def test_yes_and_no(self):
        for answer in (True, False):
            asked = []
            bridge = gui_core.ConfirmBridge(asked.append, timeout=3)
            thread, result = self.ask_in_thread(bridge)
            while not asked:
                pass
            bridge.answer(answer)
            thread.join(3)
            self.assertEqual(result, [answer])
            self.assertEqual(asked, ["click X"])

    def test_no_answer_means_no(self):
        bridge = gui_core.ConfirmBridge(lambda d: None, timeout=0.05)
        self.assertFalse(bridge.confirm("anything"))

    def test_cancel_denies(self):
        asked = []
        bridge = gui_core.ConfirmBridge(asked.append, timeout=3)
        thread, result = self.ask_in_thread(bridge)
        while not asked:
            pass
        bridge.cancel()
        thread.join(3)
        self.assertEqual(result, [False])

    def test_stale_answers_are_ignored(self):
        bridge = gui_core.ConfirmBridge(lambda d: None, timeout=0.05)
        bridge.answer(True)  # arrived when nothing was being asked
        self.assertFalse(bridge.confirm("x"))


class EngineTests(unittest.TestCase):
    def test_request_runs_in_background_and_reports_in_order(self):
        engine, rec, hands, _, session = build(status=lambda: "teto")
        self.assertTrue(engine.submit("  hello  "))
        rec.wait_for("state", 2)
        self.assertEqual(session.seen, ["hello"])
        self.assertEqual(rec.kinds(), ["state", "lines", "state"])
        self.assertEqual(rec.events[0][1], {"busy": True, "persona": "teto", "status": None})
        self.assertEqual(rec.events[1][1], ["echo hello"])
        self.assertEqual(rec.events[2][1], {"busy": False, "persona": "teto", "status": "teto"})
        self.assertEqual(hands.calls, ["reset"])  # an earlier STOP never blocks a new request
        self.assertFalse(engine.busy)

    def test_empty_text_is_refused(self):
        engine, rec, _, _, _ = build()
        self.assertFalse(engine.submit("   "))
        self.assertEqual(rec.events, [])

    def test_second_request_is_refused_while_busy(self):
        release = threading.Event()
        engine, rec, _, _, session = build(lambda t: (release.wait(3), ["done"])[1])
        self.assertTrue(engine.submit("one"))
        rec.wait_for("state", 1)
        self.assertTrue(engine.busy)
        self.assertFalse(engine.submit("two"))
        release.set()
        rec.wait_for("state", 2)
        self.assertEqual(session.seen, ["one"])
        self.assertTrue(engine.submit("three"))  # free again

    def test_exception_in_the_session_becomes_an_error_line(self):
        def boom(text):
            raise RuntimeError("kaboom")

        engine, rec, _, _, _ = build(boom)
        engine.submit("x")
        rec.wait_for("state", 2)
        lines = next(p for k, p in rec.events if k == "lines")
        self.assertIn("kaboom", lines[0])
        self.assertTrue(lines[0].startswith("[error]"))
        self.assertFalse(engine.busy)

    def test_broken_status_check_does_not_break_the_window(self):
        def bad():
            raise OSError("nope")

        engine, rec, _, _, _ = build(status=bad)
        engine.submit("x")
        rec.wait_for("state", 2)
        self.assertEqual(rec.events[-1][1]["status"], "unknown")

    def test_stop_aborts_hands_denies_questions_and_says_so(self):
        engine, rec, hands, bridge, _ = build()
        engine.stop()
        self.assertEqual(hands.calls, ["abort"])
        self.assertIn("notice", rec.kinds())
        self.assertFalse(bridge.confirm("x"))  # the cancel answer was waiting

    def test_refresh_updates_status_only_when_idle(self):
        engine, rec, _, _, session = build(status=lambda: "miku")
        engine.refresh()
        rec.wait_for("state", 1)
        self.assertEqual(rec.events[0][1]["status"], "miku")
        self.assertEqual(session.seen, [])  # no request was made
        self.assertEqual(rec.kinds(), ["state"])

    def test_persona_in_state_follows_the_session(self):
        engine, rec, _, _, session = build(lambda t: ["ok"])
        session.current = "miku"
        engine.submit("hi")
        rec.wait_for("state", 2)
        self.assertEqual(rec.events[-1][1]["persona"], "miku")


class BusyTextTests(unittest.TestCase):
    def test_step_number_reads_progress_lines_only(self):
        self.assertEqual(gui_core.step_number("(step 3) click Search -> ok: clicked"), 3)
        self.assertEqual(gui_core.step_number("(step 12) waiting for the page: x"), 12)
        self.assertIsNone(gui_core.step_number("(looking at 'Instagram': 71 named elements)"))
        self.assertIsNone(gui_core.step_number("You > (step 3) is what it says"))

    def test_busy_text(self):
        self.assertEqual(gui_core.busy_text(0), "working...")
        self.assertEqual(gui_core.busy_text(0.9), "working...")
        self.assertEqual(gui_core.busy_text(34.7), "working... 34 s")
        self.assertEqual(gui_core.busy_text(34, 3), "working... step 3 done - 34 s")
        self.assertEqual(gui_core.busy_text(0, 1), "working... step 1 done")
        self.assertEqual(gui_core.busy_text(125, 8), "working... step 8 done - 2 min 05 s")
        self.assertEqual(gui_core.busy_text(-5), "working...")


class ClassifyTests(unittest.TestCase):
    def test_lines(self):
        cases = {
            "Teto > hey": "teto",
            "Miku > print('a > b')": "miku",
            "Neru > hmm": "neru",
            "[done] clicked": "ok",
            "[not done] nope": "fail",
            "[error] boom": "fail",
            "(now talking to Miku)": "note",
            "teto  gemma: LOADED": "plain",
            "Someone > x": "plain",
        }
        for line, expected in cases.items():
            with self.subTest(line=line):
                self.assertEqual(gui_core.classify(line), expected)


if __name__ == "__main__":
    unittest.main()
