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
        self.chat_mode = "auto"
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
        self.assertEqual(rec.events[0][1], {"busy": True, "persona": "teto", "mode": "auto", "status": None})
        self.assertEqual(rec.events[1][1], ["echo hello"])
        self.assertEqual(rec.events[2][1], {"busy": False, "persona": "teto", "mode": "auto", "status": "teto"})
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

    def test_chat_mode_in_state_follows_the_session(self):
        engine, rec, _, _, session = build(lambda t: ["ok"])
        session.chat_mode = "miku"
        engine.submit("hi")
        rec.wait_for("state", 2)
        self.assertEqual(rec.events[-1][1]["mode"], "miku")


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


COLORS = {"teto": "#e", "miku": "#m", "neru": "#n", "you": "#y", "ok": "#o", "fail": "#f", "note": "#d",
          "plain": "#p", "bg": "#b"}  # fmt: skip


class RenderTests(unittest.TestCase):
    def test_a_persona_line_gets_a_name_chip_and_escaped_text(self):
        out = gui_core.render_line("Teto > <b>hi</b> & bye", "teto", COLORS, "Bahnschrift")
        self.assertIn("background-color:#e", out)
        self.assertIn("&nbsp;Teto&nbsp;", out)
        self.assertIn("&lt;b&gt;hi&lt;/b&gt; &amp; bye", out)
        self.assertNotIn("<b>hi", out)

    def test_done_and_not_done_become_words(self):
        self.assertIn(">Done</span>", gui_core.render_line("[done] opened notepad", "ok", COLORS))
        self.assertIn(">Not done</span>", gui_core.render_line("[not done] no such button", "fail", COLORS))
        self.assertIn("color:#d", gui_core.render_line("(a note)", "note", COLORS))
        self.assertIn("line one<br>line two", gui_core.render_line("line one\nline two", "plain", COLORS))


class JobTests(unittest.TestCase):
    def test_every_job_has_a_script_that_exists_and_unique_ids(self):
        self.assertEqual(len({job.id for job in gui_core.JOBS}), len(gui_core.JOBS))
        for job in gui_core.JOBS:
            self.assertTrue((gui_core.HERE / job.script).is_file(), job.script)

    def test_chat_job_arguments(self):
        job = gui_core.JOB_BY_ID["chat"]
        self.assertEqual(gui_core.job_argv(job, gui_core.defaults(job)), ["--minutes", "10"])
        values = {"ask": True, "minutes": "30", "no_signature": True}
        self.assertEqual(gui_core.job_argv(job, values), ["--ask", "--minutes", "30", "--no-signature"])

    def test_the_watch_time_is_hours_plus_minutes_up_to_24_hours(self):
        for job in (gui_core.JOB_BY_ID["chat"],):
            hours = next(option for option in job.options if option.key == "hours")
            self.assertEqual((hours.flag, hours.default, hours.low, hours.high), ("--hours", 0, 0, 24))
            self.assertEqual(gui_core.job_argv(job, {"hours": 2, "minutes": 30}), ["--hours", "2", "--minutes", "30"])
            self.assertEqual(gui_core.job_argv(job, {"hours": 99, "minutes": 0}), ["--hours", "24", "--minutes", "0"])
            self.assertEqual(gui_core.job_argv(job, {"hours": 0}), ["--minutes", "10"])  # no hours: not on the command line
            self.assertEqual(gui_core.job_argv(job, {"hours": "lots"}), ["--minutes", "10"])

    def test_reply_style_includes_ese_ai_for_discord(self):
        for job in (gui_core.JOB_BY_ID["chat"],):
            style = next(option for option in job.options if option.key == "style")
            self.assertEqual((style.kind, style.flag, style.default, style.choices),
                             ("choice", "--style", "teto", ("teto", "miku", "ese-ai", "neru")))
            self.assertEqual(gui_core.job_argv(job, {"style": "miku"}), ["--minutes", "10", "--style", "miku"])
            self.assertEqual(gui_core.job_argv(job, {"style": "teto"}), ["--minutes", "10"])
            self.assertEqual(gui_core.job_argv(job, {"style": "neru"}), ["--minutes", "10"])  # Discord-only style
            self.assertEqual(gui_core.job_argv(job, {"app": "discord", "style": "neru"}),
                             ["--app", "discord", "--minutes", "10", "--style", "neru"])
            self.assertIn("Miku will answer", gui_core.start_question(job, {"style": "miku"}))
            self.assertIn("Teto will answer", gui_core.start_question(job, {"style": "teto"}))
            self.assertIn("Teto browser", gui_core.start_question(job, {"style": "miku"}))  # the browser keeps its name
            self.assertIn("Miku drafts every reply", gui_core.start_question(job, {"style": "miku", "ask": True}))
        self.assertFalse(any(option.kind == "choice" for option in gui_core.JOB_BY_ID["checks"].options))

    def test_numbers_are_clamped_and_bad_numbers_fall_back(self):
        job = gui_core.JOB_BY_ID["chat"]
        self.assertEqual(gui_core.job_argv(job, {"minutes": 99999}), ["--minutes", "59"])
        self.assertEqual(gui_core.job_argv(job, {"minutes": "lots"})[-2:], ["--minutes", "10"])

    def test_problem_text_is_one_argument_and_empty_means_the_default(self):
        job, nobody = gui_core.JOB_BY_ID["meetup"], {"chatgpt": False, "deepseek": False}
        self.assertEqual(gui_core.job_argv(job, {**nobody, "problem": "  write\n fizzbuzz  "}), ["write fizzbuzz"])
        self.assertEqual(gui_core.job_argv(job, {**nobody, "problem": "   "}), [])
        self.assertNotIn("wiki", gui_core.JOB_BY_ID)  # Dawid 2026-11-06: the Wikipedia test is not needed any more

    def test_the_start_question_says_what_happens_by_itself(self):
        job = gui_core.JOB_BY_ID["chat"]
        self.assertIn("by herself", gui_core.start_question(job, {}))
        self.assertIn("waits for your answer", gui_core.start_question(job, {"ask": True}))
        self.assertEqual(gui_core.start_question(gui_core.JOB_BY_ID["checks"], {}), "")

    def test_one_chat_job_for_every_app_and_the_app_is_named_in_the_question(self):
        import run_chat

        job = gui_core.JOB_BY_ID["chat"]
        for gone in ("whatsapp", "instagram", "messenger", "discord"):
            self.assertNotIn(gone, gui_core.JOB_BY_ID)
        app = next(option for option in job.options if option.key == "app")
        self.assertEqual(app.choices, ("whatsapp", "instagram", "messenger", "discord"))
        self.assertEqual(gui_core.job_argv(job, {"app": "discord", "kind": "group"}),
                         ["--app", "discord", "--minutes", "10", "--kind", "group"])  # fmt: skip
        self.assertIn("in the Discord chat", gui_core.start_question(job, {"app": "discord"}))
        self.assertIn("Start Chat in an app (Instagram)?", gui_core.start_question(job, {"app": "instagram"}))
        self.assertIn("in the WhatsApp chat", gui_core.start_question(job, {}))
        self.assertEqual(run_chat.split(["--app", "discord", "--kind", "group", "--once"]),
                         ("discord", ["--kind", "group", "--once"]))  # fmt: skip
        self.assertEqual(run_chat.split(["--kind", "group", "--minutes", "5"]), ("whatsapp", ["--minutes", "5"]))
        with self.assertRaises(ValueError):
            run_chat.split(["--app", "telegram"])
        self.assertEqual(run_chat.main(["--app", "telegram"]), 2)

    def test_ese_ai_is_a_reply_style_and_only_passed_for_discord(self):
        job = gui_core.JOB_BY_ID["chat"]
        style = next(option for option in job.options if option.key == "style")
        self.assertIn("ese-ai", style.choices)
        self.assertEqual(gui_core.choice_label("ese-ai"), "Ese AI")
        self.assertEqual(
            gui_core.job_argv(job, {"app": "discord", "style": "ese-ai"}),
            ["--app", "discord", "--minutes", "10", "--style", "ese-ai"],
        )
        for app in ("whatsapp", "instagram", "messenger"):
            self.assertNotIn("--style", gui_core.job_argv(job, {"app": app, "style": "ese-ai"}))
        self.assertIn("Ese AI will answer", gui_core.start_question(job, {"app": "discord", "style": "ese-ai"}))
        self.assertNotIn("Ese AI", gui_core.start_question(job, {"app": "whatsapp", "style": "ese-ai"}))

    def test_the_chat_job_opens_the_newest_log_of_any_app(self):
        import os
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            logs = Path(folder)
            older, newer = logs / "whatsapp-1.md", logs / "discord-2.md"
            older.write_text("a")
            newer.write_text("b")
            os.utime(older, (1, 1))
            self.assertEqual(gui_core.latest_log(gui_core.JOB_BY_ID["chat"], logs), newer)

    def test_one_meetup_job_for_any_mix_of_ais(self):
        import meetup

        job = gui_core.JOB_BY_ID["meetup"]
        for gone in ("trio", "chatgpt", "deepseek"):  # Dawid 2026-11-06: one meetup, tick who joins
            self.assertNotIn(gone, gui_core.JOB_BY_ID)
        self.assertEqual([j.id for j in gui_core.JOBS if j.group == "Chats and AIs"], ["chat", "meetup"])  # + the code duel
        self.assertEqual(gui_core.job_argv(job, gui_core.defaults(job)), ["--chatgpt", "--deepseek"])
        argv = gui_core.job_argv(job, {"chatgpt": False, "deepseek": False, "codex": True, "neru": True, "miku": True,
                                       "problem": "  what is  2+2 "})  # fmt: skip
        self.assertEqual(argv, ["--codex", "--neru", "--miku", "what is 2+2"])
        self.assertEqual(meetup.parse(argv), (["codex", "neru", "miku"], "what is 2+2"))
        question = gui_core.start_question(job, {})
        self.assertIn("Codex limits", question)
        self.assertIn("Neru is big", question)
        self.assertTrue(job.browser)

    def test_the_jobs_page_has_four_short_groups(self):
        groups = []
        for job in gui_core.JOBS:
            if not groups or groups[-1] != job.group:
                groups.append(job.group)
        self.assertEqual(groups, ["Chats and AIs", "Teto herself"])  # each group once
        for gone in ("claude", "claudepacket", "claudeverdict", "growcodex"):  # no auto-paste job; one grow job
            self.assertNotIn(gone, gui_core.JOB_BY_ID)

    def test_the_grow_job_runs_auto_by_default_and_a_diff_on_request(self):
        import run_grow

        job = gui_core.JOB_BY_ID["grow"]
        argv = gui_core.job_argv(job, gui_core.defaults(job))
        self.assertEqual(argv, ["--idea", "logs/idea.txt", "--diff", "logs/change.diff", "--neru"])
        self.assertEqual(run_grow.grow_argv(argv), ["auto", "--idea", "logs/idea.txt", "--neru"])  # the diff unused
        self.assertEqual(run_grow.grow_argv(gui_core.job_argv(job, {"by": "codex", "no_review": True, "neru": False})),
                         ["codex", "--idea", "logs/idea.txt", "--no-review"])  # fmt: skip
        self.assertIn("Neru loads", gui_core.start_question(job, {}))
        argv = gui_core.job_argv(job, {"by": "diff", "slug": "unit convert", "no_baseline": True, "probe": True,
                                       "neru": False})  # fmt: skip
        self.assertEqual(run_grow.grow_argv(argv), ["check", "--idea", "logs/idea.txt", "--slug", "unit convert",
                                                    "--no-baseline", "--diff", "logs/change.diff"])  # fmt: skip
        self.assertEqual(run_grow.grow_argv(gui_core.job_argv(job, {"probe": True}))[-1], "--probe")
        argv = gui_core.job_argv(job, {"by": "antigravity", "probe": True, "neru": False})
        self.assertEqual(run_grow.grow_argv(argv), ["antigravity", "--idea", "logs/idea.txt", "--probe"])
        self.assertIn("Antigravity", gui_core.start_question(job, {"by": "antigravity"}))
        question = gui_core.start_question(job, {})
        self.assertIn("uses your Codex limits", question)
        self.assertIn("never touched", question)
        self.assertEqual(gui_core.start_question(job, {"probe": True}), "")  # only finding Codex sends nothing
        self.assertFalse(job.browser)

    def test_the_code_duel_is_a_kind_of_meetup_and_the_review_box_sits_on_the_grow_job(self):  # Dawid 2026-11-09
        import run_meetup

        meetup = gui_core.JOB_BY_ID["meetup"]
        self.assertEqual(gui_core.job_argv(meetup, {"kind": "duel", "problem": "fizzbuzz"})[:2], ["--kind", "duel"])
        self.assertEqual(gui_core.choice_label("duel"), "Code duel")
        self.assertEqual(run_meetup.split_kind(["--kind", "duel", "--chatgpt", "fizz"]), ("duel", ["--chatgpt", "fizz"]))
        self.assertEqual(run_meetup.split_kind(["--neru", "2+2"]), ("talk", ["--neru", "2+2"]))
        grow = gui_core.JOB_BY_ID["grow"]
        self.assertTrue(grow.paste_box)
        self.assertIn("NEW Claude chat", grow.about)
        for gone in ("code", "review"):
            self.assertNotIn(gone, gui_core.JOB_BY_ID)
        self.assertEqual([j.id for j in gui_core.JOBS], ["chat", "meetup", "grow", "voiceid", "checks"])

    def test_only_one_browser_job_at_a_time(self):
        job = gui_core.JOB_BY_ID["meetup"]
        self.assertEqual(gui_core.browser_conflict(job, ["chat"]), "Chat in an app")
        self.assertEqual(gui_core.browser_conflict(job, ["checks"]), "")
        self.assertEqual(gui_core.browser_conflict(gui_core.JOB_BY_ID["checks"], ["chat"]), "")

    def test_latest_log_is_the_newest_file(self):
        import os
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            logs = Path(folder)
            job = gui_core.JOB_BY_ID["meetup"]  # a talk or a code duel: the newest of both
            self.assertIsNone(gui_core.latest_log(job, logs))
            old, new = logs / "code_challenge-1.md", logs / "meetup-2.md"
            old.write_text("a")
            new.write_text("b")
            os.utime(old, (1, 1))
            self.assertEqual(gui_core.latest_log(job, logs), new)
            (logs / "checks.txt").write_text("x")
            self.assertEqual(gui_core.latest_log(gui_core.JOB_BY_ID["checks"], logs).name, "checks.txt")

    def test_elapsed_text_and_pick_font(self):
        self.assertEqual(gui_core.elapsed_text(9), "9 s")
        self.assertEqual(gui_core.elapsed_text(184), "3 min 04 s")
        self.assertEqual(gui_core.elapsed_text(3900), "1 h 05 min")
        self.assertEqual(gui_core.pick_font(["Bahnschrift", "Segoe UI"], ["segoe ui", "Arial"]), "segoe ui")
        self.assertEqual(gui_core.pick_font(["Nope", "Fallback"], []), "Fallback")


class JobRunnerTests(unittest.TestCase):
    """Real child processes (a tiny script), so reading, answering and stopping are tested for real."""

    SCRIPT = (
        "import sys, time\n"
        "print('hello from the job')\n"
        "sys.stdout.write('Send? [y/n]: ')\n"
        "sys.stdout.flush()\n"
        "answer = sys.stdin.readline().strip()\n"
        "print('got ' + answer + ' \u00e9')\n"
        "if answer == 'wait':\n"
        "    time.sleep(60)\n"
    )

    def setUp(self):
        import tempfile
        from pathlib import Path

        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        Path(self.folder.name, "job.py").write_text(self.SCRIPT, encoding="utf-8")
        self.events = []
        self.done = threading.Event()

        def emit(kind, payload):
            self.events.append((kind, payload))
            if "exit" in payload:
                self.done.set()

        self.runner = gui_core.JobRunner(emit, root=self.folder.name)
        self.job = gui_core.Job("t", "Test job", "Checks", "job.py", "about", "", browser=False)

    def text(self):
        return "".join(p.get("text", "") for _, p in self.events)

    def wait_for(self, words, seconds=10.0):
        import time

        end = time.monotonic() + seconds
        while words not in self.text() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertIn(words, self.text())

    def test_output_streams_a_question_without_newline_is_shown_and_answered(self):
        self.assertTrue(self.runner.start(self.job, []))
        self.assertFalse(self.runner.start(self.job, []))  # already running
        self.wait_for("Send? [y/n]: ")  # shown before the line ends
        self.assertTrue(self.runner.answer("t", "y"))
        self.assertTrue(self.done.wait(10))
        self.assertIn("got y \u00e9", self.text())
        self.assertEqual(self.events[-1], ("job", {"id": "t", "exit": 0}))
        self.assertEqual(self.runner.running(), [])
        self.assertFalse(self.runner.answer("t", "y"))

    def test_stop_ends_the_process(self):
        self.runner.start(self.job, [])
        self.wait_for("Send?")
        self.runner.answer("t", "wait")
        self.wait_for("got wait")
        self.assertEqual(self.runner.stop_all(), ["t"])
        self.assertTrue(self.done.wait(10))
        self.assertNotEqual(self.events[-1][1]["exit"], 0)
        self.assertFalse(self.runner.stop("t"))


class JobNoteTests(unittest.TestCase):
    """A finished job reports to on_finish (for its note in her memory), after the exit event."""

    SCRIPT = "import sys, time\nprint('working')\nprint('all done: 3 sent')\nif len(sys.argv) > 1:\n    time.sleep(60)\n    sys.exit(2)\n"

    def setUp(self):
        import tempfile
        from pathlib import Path

        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.folder.cleanup)
        Path(self.folder.name, "job.py").write_text(self.SCRIPT, encoding="utf-8")
        self.finished = []
        self.called = threading.Event()

        def on_finish(*args):
            self.finished.append(args)
            self.called.set()

        self.events = []
        self.runner = gui_core.JobRunner(lambda kind, payload: self.events.append(payload), root=self.folder.name,
                                         on_finish=on_finish)  # fmt: skip
        self.job = gui_core.Job("n", "Note job", "Checks", "job.py", "about", "", browser=False)

    def test_a_job_that_ends_by_itself_reports_its_end(self):
        self.runner.start(self.job, [])
        self.assertTrue(self.called.wait(10))
        job_id, code, seconds, last, stopped = self.finished[0]
        self.assertEqual((job_id, code, stopped), ("n", 0, False))
        self.assertIn("all done: 3 sent", last)
        self.assertGreaterEqual(seconds, 0)
        self.assertIn({"id": "n", "exit": 0}, self.events)
        proc = self.runner._procs["n"]
        self.assertTrue(proc.stdout.closed and proc.stdin.closed)  # the pipes are given back when it ends
        self.assertFalse(self.runner.answer("n", "y"))  # an answer to an ended job is refused, not an error

    def test_a_job_stopped_by_you_says_so(self):
        self.runner.start(self.job, ["wait"])
        threading.Event().wait(1.0)
        self.assertTrue(self.runner.stop("n"))
        self.assertTrue(self.called.wait(10))
        _, code, _, _, stopped = self.finished[0]
        self.assertTrue(stopped)
        self.assertNotEqual(code, 0)

    def test_a_note_that_fails_does_not_break_the_end_of_the_job(self):
        def broken(*args):
            self.called.set()
            raise RuntimeError("disk full")

        runner = gui_core.JobRunner(lambda kind, payload: self.events.append(payload), root=self.folder.name,
                                    on_finish=broken)  # fmt: skip
        runner.start(self.job, [])
        self.assertTrue(self.called.wait(10))
        self.assertIn({"id": "n", "exit": 0}, self.events)


class VoiceListenerTests(unittest.TestCase):
    """The listener process is a tiny stand-in script printing what voice_worker.py would print."""

    def setUp(self):
        import tempfile

        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # Windows may hold a dying child's folder
        self.addCleanup(self.folder.cleanup)
        self.events = []
        self.cond = threading.Condition()

    def emit(self, kind, payload):
        with self.cond:
            self.events.append((kind, payload))
            self.cond.notify_all()

    def listener(self, script):
        import sys
        from pathlib import Path

        Path(self.folder.name, "voice_worker.py").write_text(script, encoding="utf-8")
        return gui_core.VoiceListener(self.emit, root=self.folder.name, python=sys.executable, args=["--x"])

    def wait_for(self, name, seconds=10.0):
        with self.cond:
            ok = self.cond.wait_for(lambda: any(p.get("event") == name for _, p in self.events), seconds)
        self.assertTrue(ok, f"no {name} event: {self.events}")
        return [p for _, p in self.events if p.get("event") == name][-1]

    def test_the_add_on_missing_says_how_to_install_it(self):
        listener = gui_core.VoiceListener(self.emit, root=self.folder.name)
        self.assertIn("setup_voice.py", listener.start())
        self.assertFalse(listener.running())

    def test_events_arrive_other_lines_become_the_tail_and_the_exit_is_reported(self):
        listener = self.listener(
            "print('loading junk')\n"
            "print('@voice {\"event\": \"ready\", \"device\": \"Mic\"}')\n"
            "print('@voice {\"event\": \"command\", \"text\": \"open notepad \u00e9\"}')\n"
            "print('boom')\n"
            "raise SystemExit(3)\n"
        )
        self.assertIsNone(listener.start())
        done = self.wait_for("exit")
        events = [p for k, p in self.events if k == "voice"]
        self.assertEqual([e["event"] for e in events], ["ready", "command", "exit"])
        self.assertEqual(events[1]["text"], "open notepad \u00e9")
        self.assertEqual((done["code"], done["tail"], done["current"]), (3, ["loading junk", "boom"], True))

    def test_words_sent_to_the_listener_arrive_on_its_input(self):
        listener = self.listener(
            "import sys\n"
            "print('@voice {\"event\": \"ready\"}', flush=True)\n"
            "for line in sys.stdin:\n"
            "    print('@voice {\"event\": \"got\", \"word\": \"%s\"}' % line.strip(), flush=True)\n"
        )
        self.assertFalse(listener.send("mute"))  # not running yet
        listener.start()
        self.wait_for("ready")
        self.assertTrue(listener.send("mute"))
        self.assertEqual(self.wait_for("got")["word"], "mute")
        self.assertTrue(listener.send("unmute"))
        listener.stop()
        self.assertFalse(listener.send("mute"))  # stopped

    def test_stop_kills_it_and_that_exit_is_not_the_current_one(self):
        listener = self.listener(
            "import time\nprint('@voice {\"event\": \"ready\"}', flush=True)\ntime.sleep(60)\n"
        )
        listener.start()
        self.wait_for("ready")
        self.assertTrue(listener.running())
        self.assertTrue(listener.stop())
        self.assertFalse(listener.running())
        self.assertFalse(self.wait_for("exit")["current"])
        self.assertFalse(listener.stop())  # nothing left to stop

    def test_starting_twice_runs_one_process(self):
        listener = self.listener(
            "import time\nprint('@voice {\"event\": \"ready\"}', flush=True)\ntime.sleep(60)\n"
        )
        self.addCleanup(listener.stop)
        self.assertIsNone(listener.start())
        self.assertIsNone(listener.start())
        self.wait_for("ready")
        self.assertEqual([p["event"] for _, p in self.events].count("ready"), 1)


class BackgroundTests(unittest.TestCase):
    def test_result_or_error_is_emitted(self):
        got, done = [], threading.Event()

        def emit(kind, payload):
            got.append((kind, payload))
            done.set()

        gui_core.in_background(lambda: ["teto LOADED"], emit, "models")
        self.assertTrue(done.wait(5))
        done.clear()

        def broken():
            raise RuntimeError("offline")

        gui_core.in_background(broken, emit, "models")
        self.assertTrue(done.wait(5))
        self.assertEqual(got, [("models", ["teto LOADED"]), ("models", ["[error] offline"])])


class FaceTests(unittest.TestCase):
    """Which of Dawid's faces the Home card shows (2026-11-09)."""

    def test_each_state_has_its_face(self):
        self.assertEqual(gui_core.face_name("idle", 3.0), "closed")  # asleep
        self.assertEqual(gui_core.face_name("alert", 3.0), "angry")
        self.assertEqual(gui_core.face_name("thinking", 3.0), "think")
        for state in ("ready", "listening", "working"):
            self.assertEqual(gui_core.face_name(state, 1.0), "open", state)

    def test_she_blinks_when_awake_but_not_while_listening(self):
        blink = gui_core.BLINK_EVERY - gui_core.BLINK_FOR / 2
        self.assertEqual(gui_core.face_name("ready", blink), "closed")
        self.assertEqual(gui_core.face_name("working", blink + gui_core.BLINK_EVERY), "closed")
        self.assertEqual(gui_core.face_name("listening", blink), "open")
        self.assertEqual(gui_core.face_name("ready", blink + gui_core.BLINK_FOR), "open")

    def test_her_mouth_moves_while_she_talks(self):
        shown = [gui_core.face_name("speaking", frame / gui_core.FACE_FPS + 0.01) for frame in range(20)]
        self.assertEqual(tuple(shown[:10]), gui_core.FACE_TALK)
        self.assertEqual(shown[:10], shown[10:])  # it repeats
        self.assertEqual(set(shown), {"open", "talk1", "talk2"})
        self.assertEqual(gui_core.face_name("speaking", -1.0), gui_core.FACE_TALK[0])

    def test_the_frame_glitches_in_dawids_order_then_calms_down(self):
        step = 1 / gui_core.GLITCH_FPS
        shown = [gui_core.frame_name(index * step + 0.001) for index in range(len(gui_core.FRAME_GLITCH) + 2)]
        self.assertEqual(shown, [*(f"frame_{name}" for name in gui_core.FRAME_GLITCH), "frame", "frame"])
        self.assertEqual(gui_core.frame_name(-0.5), "frame")
        for name in set(gui_core.FRAME_GLITCH):
            self.assertTrue((gui_core.UI_DIR / f"frame_{name}.png").is_file(), name)

    def test_every_face_has_its_drawing_in_the_repo(self):
        names = {"closed", "angry", "think", "open", *gui_core.FACE_TALK}
        for name in names:
            self.assertTrue((gui_core.UI_DIR / f"face_{name}.png").is_file(), name)
        self.assertTrue((gui_core.UI_DIR / "frame.png").is_file())


if __name__ == "__main__":
    unittest.main()


class HomeStateTests(unittest.TestCase):
    """The orb and the Home page (Dawid 2026-10-23): one state, strongest first, and her picture for it."""

    def test_the_strongest_state_wins(self):
        st = gui_core.teto_state
        self.assertEqual(st(), "idle")
        self.assertEqual(st(voice_on=True), "ready")
        self.assertEqual(st(voice_on=True, unread=2), "alert")
        self.assertEqual(st(voice_on=True, unread=2, jobs=1), "working")
        self.assertEqual(st(voice_on=True, unread=2, jobs=1, busy=True), "thinking")
        self.assertEqual(st(voice_on=True, busy=True, hearing=True), "listening")
        self.assertEqual(st(voice_on=True, busy=True, hearing=True, speaking=True), "speaking")
        self.assertEqual(set(gui_core.STATES), {"speaking", "listening", "thinking", "working", "alert", "ready", "idle"})

    def test_every_state_has_words(self):
        for state in gui_core.STATES:
            with self.subTest(state):
                label, detail = gui_core.state_text(state, jobs=2, unread=1)
                self.assertTrue(label and detail)
                self.assertTrue(gui_core.quip(state))
        self.assertEqual(gui_core.state_text("working", jobs=1)[1], "1 job running")
        self.assertEqual(gui_core.state_text("alert", unread=3)[1], "3 notifications for you")

    def test_quips_take_turns(self):
        lines = {gui_core.quip("idle", turn) for turn in range(6)}
        self.assertGreater(len(lines), 1)

    def test_theme_images_finds_pictures_only(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            for name in ("Idle.PNG", "thinking.jpg", "notes.txt", "playful.webp"):
                (Path(folder) / name).write_bytes(b"x")
            (Path(folder) / "sub.png").mkdir()
            found = gui_core.theme_images(folder)
            self.assertEqual(sorted(found), ["idle", "playful", "thinking"])
        self.assertEqual(gui_core.theme_images("/no/such/folder"), {})

    def test_each_state_falls_back_to_a_picture_that_fits(self):
        pics = {"idle": "i", "thinking": "t", "playful": "p"}
        self.assertEqual(gui_core.mood_image(pics, "idle"), "i")
        self.assertEqual(gui_core.mood_image(pics, "thinking"), "t")
        self.assertEqual(gui_core.mood_image(pics, "working"), "t")
        self.assertEqual(gui_core.mood_image(pics, "listening"), "p")
        self.assertEqual(gui_core.mood_image(pics, "alert"), "p")
        self.assertEqual(gui_core.mood_image(pics, "speaking"), "i")
        self.assertEqual(gui_core.mood_image({"bread": "b"}, "speaking"), "b")  # any picture beats none
        self.assertIsNone(gui_core.mood_image({}, "idle"))

    def test_greeting_follows_the_clock(self):
        self.assertEqual(gui_core.greeting(3), "Still up, Dawid?")
        self.assertEqual(gui_core.greeting(9), "Good morning, Dawid")
        self.assertEqual(gui_core.greeting(15), "Good afternoon, Dawid")
        self.assertEqual(gui_core.greeting(21), "Good evening, Dawid")

    def test_recent_lines_skip_notes_and_trim(self):
        lines = ["You > hi", "(loading teto...)", "Teto > " + "x" * 300, "", "[done] opened notepad"]
        shown = gui_core.recent_lines(lines, count=5, width=40)
        self.assertEqual(shown[0], "You > hi")
        self.assertEqual(len(shown), 3)
        self.assertTrue(shown[1].endswith("…") and len(shown[1]) == 40)
        self.assertEqual(gui_core.recent_lines(lines, count=1), ["[done] opened notepad"])


class LiveSwitchTests(unittest.TestCase):
    """The Dry run / Live button (Dawid 2026-10-23): both flags flip together, never during a request."""

    def test_set_live_flips_the_hands_and_the_session(self):
        engine, _, hands, _, session = build()
        hands.dry_run = session.dry_run = True
        self.assertTrue(engine.set_live(True))
        self.assertEqual((hands.dry_run, session.dry_run), (False, False))
        self.assertTrue(engine.set_live(False))
        self.assertEqual((hands.dry_run, session.dry_run), (True, True))

    def test_not_while_a_request_runs(self):
        release = threading.Event()
        engine, rec, hands, _, _ = build(lambda t: (release.wait(3), ["done"])[1])
        hands.dry_run = True
        self.assertTrue(engine.submit("open notepad"))
        try:
            self.assertFalse(engine.set_live(True))
            self.assertTrue(hands.dry_run)  # it keeps the mode it started with
        finally:
            release.set()
            rec.wait_for("state", 2)


class MicrophoneTests(unittest.TestCase):
    """The microphone picker (Dawid 2026-10-23: "add the option to change input device")."""

    LISTING = """{"index": 0, "name": "Microsoft Sound Mapper - Input", "api": "MME"}
{"index": 1, "name": "Microphone (HD Pro Webcam C920", "api": "MME"}
{"index": 2, "name": "Headset Microphone (Wave Link)", "api": "MME"}
{"index": 5, "name": "Primary Sound Capture Driver", "api": "Windows DirectSound"}
{"index": 6, "name": "Microphone (HD Pro Webcam C920)", "api": "Windows DirectSound"}
{"index": 9, "name": "Microphone (HD Pro Webcam C920)", "api": "Windows WASAPI"}
not json at all
{"index": 1, "name": "Microphone (HD Pro Webcam C920", "api": "MME"}
"""

    def test_one_name_per_microphone_from_mme(self):
        self.assertEqual(gui_core.parse_microphones(self.LISTING),
                         ["Microphone (HD Pro Webcam C920", "Headset Microphone (Wave Link)"])  # fmt: skip

    def test_without_mme_every_system_counts(self):
        text = '{"index": 3, "name": "USB Mic", "api": "ALSA"}\n{"index": 4, "name": "USB  Mic", "api": "ALSA"}'
        self.assertEqual(gui_core.parse_microphones(text), ["USB Mic"])
        self.assertEqual(gui_core.parse_microphones(""), [])

    def test_the_setting_picks_like_the_listener(self):
        names = ["Microphone (HD Pro Webcam C920", "Headset Microphone (Wave Link)"]
        self.assertEqual(gui_core.match_microphone(names, "c920"), names[0])
        self.assertEqual(gui_core.match_microphone(names, "wave"), names[1])
        self.assertIsNone(gui_core.match_microphone(names, "Blue Yeti"))
        self.assertIsNone(gui_core.match_microphone(names, None))

    def test_list_microphones_asks_the_voice_venv(self):
        import subprocess
        import tempfile
        from pathlib import Path

        seen = []

        def run(cmd, **kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=self.LISTING)

        with tempfile.TemporaryDirectory() as folder:
            python = Path(folder) / "python.exe"
            python.write_text("")
            names = gui_core.list_microphones(folder, python=python, run=run)
            self.assertEqual(len(names), 2)
            self.assertEqual(seen[0][1:], [str(Path(folder) / "voice_worker.py"), "--list-microphones"])

            def broken(cmd, **kw):
                return subprocess.CompletedProcess(cmd, 1, stdout='@voice {"event": "error"}\nno sounddevice')

            with self.assertRaisesRegex(RuntimeError, "no sounddevice"):
                gui_core.list_microphones(folder, python=python, run=broken)
        with self.assertRaisesRegex(RuntimeError, "setup_voice"):
            gui_core.list_microphones("/no/such/place", python="/no/such/python")
