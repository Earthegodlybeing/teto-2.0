"""test_gui.py - widget smoke tests with a fake engine. Skipped if PySide6 is missing.

Run with:  python -m unittest -v
"""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no real window needed

try:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    import gui
except ImportError:  # PySide6 not installed
    gui = None

import aistack
import config
import notifications
import settings
from test_aistack import BAD_CODE, FakeLM


class FakeBridge:
    def __init__(self):
        self.answers = []

    def answer(self, yes):
        self.answers.append(yes)


class FakeSession:
    def __init__(self, memory=None, manager=None):
        self.memory, self.manager = memory, manager


class FakeManager:
    def status_lines(self):
        return ["teto  gemma: LOADED", "miku  qwen-miku: not loaded"]


class FakeRunner:
    def __init__(self):
        self.started, self.answers, self.stopped, self.live = [], [], [], set()

    def running(self):
        return sorted(self.live)

    def is_running(self, job_id):
        return job_id in self.live

    def start(self, job, argv):
        self.started.append((job.id, argv))
        self.live.add(job.id)
        return True

    def answer(self, job_id, text):
        self.answers.append((job_id, text))
        return job_id in self.live

    def stop(self, job_id):
        self.stopped.append(job_id)
        was = job_id in self.live
        self.live.discard(job_id)
        return was

    def stop_all(self):
        return [job_id for job_id in self.running() if self.stop(job_id)]


class FakeSpeaker:
    """Stands in for speech.Speaker: remembers what it was asked to say."""

    def __init__(self, can_say=True):
        self.can_say = can_say
        self.said = []
        self.stops = 0
        self.talking = False

    def say(self, text):
        self.said.append(text)
        self.talking = self.can_say
        return self.can_say

    def stop(self):
        was, self.talking = self.talking, False
        self.stops += 1
        return was


class FakeRvc:
    """Stands in for rvc_client.RvcClient."""

    def __init__(self, problem=None):
        self.problem = problem
        self.starts = 0
        self.stopped = 0

    def start(self):
        self.starts += 1
        return self.problem

    def stop(self):
        self.stopped += 1
        return True


class FakeVoice:
    def __init__(self, problem=None):
        self.problem = problem
        self.started = 0
        self.stops = 0
        self.sent = []
        self.args = None  # what set_args() got last (the options of the next start)
        self._running = False

    def set_args(self, args):
        self.args = list(args)

    def send(self, word):
        self.sent.append(word)
        return self._running

    def start(self):
        self.started += 1
        if self.problem:
            return self.problem
        self._running = True
        return None

    def stop(self):
        was, self._running = self._running, False
        self.stops += 1
        return was

    def running(self):
        return self._running


class FakeEngine:
    def __init__(self, accept=True, session=None):
        self.accept = accept
        self.submitted = []
        self.stopped = 0
        self.bridge = FakeBridge()
        if session is not None:
            self.session = session

    def submit(self, text):
        self.submitted.append(text)
        return self.accept

    def set_live(self, live):
        self.lives = [*getattr(self, "lives", []), live]
        return getattr(self, "can_switch", True)

    def stop(self):
        self.stopped += 1


@unittest.skipIf(gui is None, "PySide6 is not installed")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, accept=True, live=False, session=None, voice=None):
        engine = FakeEngine(accept, session)
        played = []
        window = gui.MainWindow(engine, gui.Signals(), live=live, runner=FakeRunner(), voice=voice or FakeVoice(),
                                play=lambda: played.append(1), speaker=FakeSpeaker())  # fmt: skip
        window.played = played
        self.addCleanup(window.deleteLater)
        return window, engine

    def text(self, window):
        return window.log_text()

    def test_send_submits_shows_the_text_and_clears_the_box(self):
        window, engine = self.make()
        window.prompt.setPlainText("hello there")
        window.send()
        self.assertEqual(engine.submitted, ["hello there"])
        self.assertIn("You > hello there", self.text(window))
        self.assertEqual(window.prompt.toPlainText(), "")

    def test_busy_engine_keeps_the_text_and_says_so(self):
        window, _ = self.make(accept=False)
        window.prompt.setPlainText("hello")
        window.send()
        self.assertEqual(window.prompt.toPlainText(), "hello")
        self.assertIn("still working", self.text(window))

    def test_empty_prompt_is_not_submitted(self):
        window, engine = self.make()
        window.prompt.setPlainText("   ")
        window.send()
        self.assertEqual(engine.submitted, [])

    def test_lines_notices_are_shown_and_html_is_escaped(self):
        window, _ = self.make()
        window.on_event("lines", ["Miku > use <b>bold</b> & more"])
        window.on_event("notice", "(loading miku - a model swap, about 20 s...)")
        shown = self.text(window)
        self.assertIn("<b>bold</b> & more", shown)  # shown literally, not as markup
        self.assertIn("<b>bold</b> & more", window.transcript.toPlainText())  # on screen too, not as markup
        self.assertIn("loading miku", shown)

    def test_busy_state_disables_input_and_idle_state_restores_it(self):
        window, _ = self.make()
        window.on_event("state", {"busy": True, "persona": "teto", "status": None})
        self.assertFalse(window.prompt.isEnabled())
        self.assertFalse(window.send_button.isEnabled())
        self.assertEqual(window.busy.text(), "working...")
        window.on_event("state", {"busy": False, "persona": "miku", "mode": "miku", "status": "miku"})
        self.assertTrue(window.prompt.isEnabled())
        self.assertTrue(window.mode_buttons["miku"].isChecked())
        self.assertIn("miku", window.status.text())

    def test_copy_log_puts_the_whole_transcript_on_the_clipboard(self):
        window, _ = self.make()
        window.on_event("lines", ["Teto > hello", "[done] it worked"])
        window.copy_log()
        copied = QApplication.clipboard().text()
        self.assertIn("Teto > hello", copied)
        self.assertIn("[done] it worked", copied)
        self.assertIn("copied the log", self.text(window))

    def test_busy_label_shows_the_time_and_the_last_finished_step(self):
        window, _ = self.make()
        with mock.patch.object(gui.time, "monotonic", return_value=100.0):
            window.on_event("state", {"busy": True, "persona": "teto", "status": None})
        window.on_event("notice", "(step 2) click Search -> ok: clicked 'Search'")
        with mock.patch.object(gui.time, "monotonic", return_value=134.0):
            window.tick()
        self.assertEqual(window.busy.text(), "working... step 2 done - 34 s")
        window.on_event("state", {"busy": False, "persona": "teto", "status": None})
        self.assertEqual(window.busy.text(), "")
        window.tick()  # idle: nothing to update
        self.assertEqual(window.busy.text(), "")

    def test_a_new_request_starts_the_step_count_again(self):
        window, _ = self.make()
        window.on_event("state", {"busy": True, "persona": "teto", "status": None})
        window.on_event("notice", "(step 5) press enter -> ok: pressed enter")
        window.on_event("state", {"busy": False, "persona": "teto", "status": None})
        window.on_event("state", {"busy": True, "persona": "teto", "status": None})
        window.tick()
        self.assertEqual(window.busy.text(), "working...")

    def test_chat_model_buttons_are_teto_miku_neru_auto_and_teto_starts_checked_when_the_session_says_so(self):
        window, _ = self.make()
        self.assertEqual(list(window.mode_buttons), ["teto", "miku", "neru", "auto"])
        self.assertTrue(window.mode_buttons["auto"].isChecked())  # a session that says nothing: the router decides
        teto_session = FakeSession(None, None)
        teto_session.chat_mode = "teto"
        window, _ = self.make(session=teto_session)
        self.assertTrue(window.mode_buttons["teto"].isChecked())
        self.assertIn("Teto only", window.voice_about.text())

    def test_chat_model_button_sends_the_mode_command(self):
        window, engine = self.make()
        for mode in ("miku", "teto", "auto"):
            window.mode_buttons[mode].click()
        self.assertEqual(engine.submitted, ["/mode miku", "/mode teto", "/mode auto"])

    def test_a_busy_engine_refuses_the_switch_and_the_old_button_stays_checked(self):
        window, _ = self.make(accept=False)
        window.mode_buttons["miku"].click()
        self.assertIn("wait for the current request", self.text(window))
        self.assertTrue(window.mode_buttons["auto"].isChecked())
        self.assertFalse(window.mode_buttons["miku"].isChecked())

    def test_the_state_picks_the_checked_button_and_says_who_answers(self):
        window, _ = self.make()
        window.on_event("state", {"busy": False, "persona": "miku", "mode": "miku", "status": None})
        self.assertTrue(window.mode_buttons["miku"].isChecked())
        self.assertIn("Miku only", window.voice_about.text())
        window.on_event("state", {"busy": False, "persona": "miku", "mode": "auto", "status": None})
        self.assertTrue(window.mode_buttons["auto"].isChecked())
        self.assertIn("Miku now", window.voice_about.text())

    def test_the_chat_model_buttons_are_locked_while_a_request_runs(self):
        window, _ = self.make()
        window.on_event("state", {"busy": True, "persona": "teto", "mode": "auto", "status": None})
        self.assertFalse(any(button.isEnabled() for button in window.mode_buttons.values()))
        window.on_event("state", {"busy": False, "persona": "teto", "mode": "auto", "status": None})
        self.assertTrue(all(button.isEnabled() for button in window.mode_buttons.values()))

    def test_confirm_dialog_answers_through_the_bridge(self):
        for pressed, expected in ((QMessageBox.StandardButton.Yes, True),
                                  (QMessageBox.StandardButton.No, False)):  # fmt: skip
            window, engine = self.make()
            with mock.patch.object(QMessageBox, "exec", return_value=pressed):
                window.on_event("confirm", "click 'Save'")
            self.assertEqual(engine.bridge.answers, [expected])

    def test_the_question_is_plain_text_so_a_web_page_cannot_style_it(self):
        window, engine = self.make()
        with (
            mock.patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.No),
            mock.patch.object(QMessageBox, "setTextFormat", create=True) as text_format,
        ):
            window.on_event("confirm", "click '<b style=\"color:green\">Safe</b>'")
        text_format.assert_called_once_with(gui.Qt.TextFormat.PlainText)
        self.assertEqual(engine.bridge.answers, [False])

    def test_mode_label_and_stop(self):
        window, engine = self.make(live=True)
        self.assertEqual(window.mode.text(), "Live")
        window.stop_button.click()
        self.assertEqual(engine.stopped, 1)
        self.assertEqual(self.make(live=False)[0].mode.text(), "Dry run")

    def test_chips_put_the_command_in_the_box(self):
        window, engine = self.make()
        window.prompt.setPlainText("open notepad")
        window.chips["/do"].click()
        self.assertEqual(window.prompt.toPlainText(), "/do open notepad")
        window.chips["/models"].click()
        self.assertEqual(window.prompt.toPlainText(), "/models")
        self.assertEqual(engine.submitted, [])  # nothing is sent until Enter

    def test_the_pages_switch(self):
        window, _ = self.make()
        for name in gui.PAGES:
            window.nav[name].click()
            self.assertEqual(window.pages.currentIndex(), gui.PAGES.index(name))


@unittest.skipIf(gui is None, "PySide6 is not installed")
class JobsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self):
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), speaker=FakeSpeaker())
        self.addCleanup(window.deleteLater)
        return window

    def test_every_job_has_a_view_and_a_list_entry(self):
        window = self.make()
        self.assertEqual(set(window.job_views), {job.id for job in gui.gui_core.JOBS})
        window.select_job("meetup")
        self.assertIs(window.job_stack.currentWidget(), window.job_views["meetup"].page)
        self.assertEqual(len(window.job_views), 5)  # Dawid 2026-11-09: related jobs are one job now

    def test_start_asks_first_and_no_means_nothing_starts(self):
        window = self.make()
        asked = []
        self.assertFalse(window.start_job("chat", confirm=lambda q: asked.append(q) or False))
        self.assertIn("by herself", asked[0])
        self.assertEqual(window.runner.started, [])

    def test_start_passes_the_options_and_marks_it_running(self):
        window = self.make()
        view = window.job_views["chat"]
        view.inputs["ask"].setChecked(True)
        view.inputs["minutes"].setValue(30)
        self.assertTrue(window.start_job("chat", confirm=lambda q: True))
        self.assertEqual(window.runner.started, [("chat", ["--ask", "--minutes", "30"])])
        self.assertFalse(view.start_button.isEnabled())
        self.assertTrue(view.stop_button.isEnabled())
        self.assertIn("1 running", window.nav["Jobs"].text())
        self.assertIn("run_chat.py --ask --minutes 30", view.console.toPlainText())

    def test_the_app_and_the_reply_style_are_drop_downs(self):
        window = self.make()
        view = window.job_views["chat"]
        combo = view.inputs["style"]
        self.assertEqual([combo.itemText(i) for i in range(combo.count())], ["Teto", "Miku"])
        apps = view.inputs["app"]
        self.assertEqual([apps.itemText(i) for i in range(apps.count())], ["WhatsApp", "Instagram", "Messenger", "Discord"])
        self.assertEqual(window.job_values("chat")["style"], "teto")  # the default
        view.inputs["style"].setCurrentIndex(1)
        apps.setCurrentIndex(3)
        self.assertEqual([combo.itemText(i) for i in range(combo.count())], ["Teto", "Miku", "Ese AI", "Neru"])
        asked = []
        self.assertTrue(window.start_job("chat", confirm=lambda q: asked.append(q) or True))
        self.assertIn("Miku will answer new messages by herself in the Discord chat", asked[0])
        self.assertEqual(window.runner.started, [("chat", ["--app", "discord", "--minutes", "10", "--style", "miku"])])

    def test_ese_ai_is_a_reply_style_only_for_discord(self):
        window = self.make()
        view = window.job_views["chat"]
        style, app = view.inputs["style"], view.inputs["app"]
        app.setCurrentIndex(3)
        self.assertEqual([style.itemText(i) for i in range(style.count())], ["Teto", "Miku", "Ese AI", "Neru"])
        style.setCurrentIndex(2)
        asked = []
        self.assertTrue(window.start_job("chat", confirm=lambda q: asked.append(q) or True))
        self.assertIn("Ese AI will answer new messages by herself in the Discord chat", asked[0])
        self.assertEqual(window.runner.started[-1],
                         ("chat", ["--app", "discord", "--minutes", "10", "--style", "ese-ai"]))
        app.setCurrentIndex(0)
        self.assertEqual([style.itemText(i) for i in range(style.count())], ["Teto", "Miku"])
        self.assertEqual(style.currentData(), "teto")

    def test_neru_is_a_reply_style_only_for_discord(self):
        window = self.make()
        view = window.job_views["chat"]
        style, app = view.inputs["style"], view.inputs["app"]
        self.assertEqual([style.itemText(i) for i in range(style.count())], ["Teto", "Miku"])
        app.setCurrentIndex(3)
        self.assertEqual([style.itemText(i) for i in range(style.count())], ["Teto", "Miku", "Ese AI", "Neru"])
        style.setCurrentIndex(style.findData("neru"))
        asked = []
        self.assertTrue(window.start_job("chat", confirm=lambda q: asked.append(q) or True))
        self.assertIn("Neru will answer new messages by herself in the Discord chat", asked[0])
        self.assertEqual(window.runner.started[-1],
                         ("chat", ["--app", "discord", "--minutes", "10", "--style", "neru"]))
        app.setCurrentIndex(1)
        self.assertEqual([style.itemText(i) for i in range(style.count())], ["Teto", "Miku"])
        self.assertEqual(style.currentData(), "teto")

    def test_the_watch_time_has_hours_and_minutes(self):
        window = self.make()
        hours, minutes = window.job_views["chat"].inputs["hours"], window.job_views["chat"].inputs["minutes"]
        self.assertEqual((hours.minimum(), hours.maximum(), hours.value()), (0, 24, 0))
        self.assertEqual((minutes.minimum(), minutes.maximum(), minutes.value()), (0, 59, 10))
        hours.setValue(2)
        minutes.setValue(30)
        self.assertTrue(window.start_job("chat", confirm=lambda q: True))
        self.assertEqual(window.runner.started, [("chat", ["--hours", "2", "--minutes", "30"])])

    def test_a_second_browser_job_is_refused(self):
        window = self.make()
        window.start_job("chat", confirm=lambda q: True)
        self.assertFalse(window.start_job("meetup", confirm=lambda q: True))
        self.assertIn("Stop \"Chat in an app\" first", window.job_views["meetup"].console.toPlainText())
        self.assertTrue(window.start_job("checks"))  # no browser, no question

    def test_output_answers_and_the_end_of_a_job(self):
        window = self.make()
        window.start_job("chat", confirm=lambda q: True)
        window.on_event("job", {"id": "chat", "text": "Send? [y]es / [n]o: "})
        window.job_views["chat"].answer_buttons["y"].click()
        self.assertEqual(window.runner.answers, [("chat", "y")])
        window.runner.live.discard("chat")
        window.on_event("job", {"id": "chat", "exit": 0})
        view = window.job_views["chat"]
        self.assertIn("Send? [y]es / [n]o: y", view.console.toPlainText())
        self.assertEqual(view.state.text(), "Finished")
        self.assertTrue(view.start_button.isEnabled())
        self.assertEqual(window.nav["Jobs"].text(), "Jobs")

    def test_the_meetup_shows_its_result_while_it_runs_and_after(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        with tempfile.TemporaryDirectory() as folder:
            logs = Path(folder)
            with mock.patch.object(gui.gui_core, "LOGS", logs):
                window = self.make()
                view = window.job_views["meetup"]
                self.assertEqual(view.result.toPlainText(), "")
                self.assertIsNone(window.job_views["chat"].result)  # only the meetup has the box
                window.start_job("meetup", confirm=lambda q: True)
                log = logs / "meetup-20261107-190000.md"
                log.write_text("# AI meetup\n\nResult: RUNNING - the talk so far (2 lines)\n", encoding="utf-8")
                window.on_event("job", {"id": "meetup", "text": "Miku: it is 4\n"})
                self.assertIn("Result: RUNNING", view.result.toPlainText())
                self.assertIn("meetup-20261107-190000.md", view.result_name.text())
                log.write_text("# AI meetup\n\nResult: RESOLVED - all 2 agree\nFinal answer: 4\n", encoding="utf-8")
                window.runner.live.discard("meetup")
                window.on_event("job", {"id": "meetup", "exit": 0})
                self.assertIn("Final answer: 4", view.result.toPlainText())

    def test_a_meetup_log_cut_short_says_stopped_not_running(self):
        import tempfile
        from pathlib import Path

        job = gui.gui_core.JOB_BY_ID["meetup"]
        with tempfile.TemporaryDirectory() as folder:
            logs = Path(folder)
            self.assertEqual(gui.gui_core.result_text(job, False, logs), ("", ""))
            (logs / "meetup-1.md").write_text("Result: RUNNING - the talk so far (3 lines)\n## Miku\nhi", encoding="utf-8")
            name, text = gui.gui_core.result_text(job, False, logs)
            self.assertEqual(name, "meetup-1.md")
            self.assertTrue(text.startswith("Result: STOPPED - the job ended before the talk was over"), text)
            self.assertIn("## Miku", text)
            self.assertIn("Result: RUNNING", gui.gui_core.result_text(job, True, logs)[1])

    def test_the_claude_review_page_copies_the_packet_and_reads_the_pasted_answer(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        with tempfile.TemporaryDirectory() as folder:
            logs = Path(folder) / "logs"
            logs.mkdir()
            with mock.patch.object(gui.gui_core, "LOGS", logs):
                window = self.make()
                view = window.job_views["grow"]  # the review box sits on the grow job's page
                self.assertFalse(view.start_button.isHidden())  # Start stays: it runs the grow job
                self.assertEqual(view.packet.toPlainText(), "")
                view.copy_button.click()
                self.assertIn("no packet to copy yet", view.console.toPlainText())
                (logs / "review_packet.md").write_text("You are the final reviewer ... PACKET", encoding="utf-8")
                window.on_event("job", {"id": "grow", "exit": 0})  # step 1 ended: the new packet shows
                self.assertIn("PACKET", view.packet.toPlainText())
                view.copy_button.click()
                self.assertEqual(QApplication.clipboard().text(), "You are the final reviewer ... PACKET")
                view.read_button.click()
                self.assertIn("paste Claude's answer into the box first", view.console.toPlainText())
                self.assertEqual(window.runner.started, [])
                view.reply.setPlainText("VERDICT: approve\nREASON: fine")
                view.read_button.click()
                self.assertEqual((logs / "claude_reply.txt").read_text(encoding="utf-8"), "VERDICT: approve\nREASON: fine")
                self.assertEqual(window.runner.started, [])  # read here at once, nothing started or sent
                self.assertIn("VERDICT: APPROVE", view.console.toPlainText().upper())

    def test_stop_everything_ends_the_jobs_too(self):
        window = self.make()
        window.start_job("checks")
        window.stop_button.click()
        self.assertEqual(window.runner.stopped, ["checks"])
        window.on_event("job", {"id": "checks", "exit": 1})
        self.assertEqual(window.job_views["checks"].state.text(), "Stopped by you")
        self.assertIn("stopped the jobs: Tests and lint", window.log_text())

    def test_one_clock_runs_while_a_job_or_a_chat_request_runs_and_stops_after(self):
        window = self.make()
        self.assertFalse(window.clock.isActive())
        window.start_job("checks")
        self.assertTrue(window.clock.isActive())
        window.apply_state({"busy": True, "persona": "teto", "mode": "teto", "status": None})
        window.runner.live.discard("checks")
        window.on_event("job", {"id": "checks", "exit": 0})
        self.assertTrue(window.clock.isActive())  # the chat request still runs
        window.apply_state({"busy": False, "persona": "teto", "mode": "teto", "status": "teto"})
        self.assertFalse(window.clock.isActive())
        self.assertFalse(hasattr(window, "job_clock"))  # there used to be a second timer doing the same


@unittest.skipIf(gui is None, "PySide6 is not installed")
class MemoryAndModelsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, memory=None, manager=None):
        window = gui.MainWindow(FakeEngine(session=FakeSession(memory, manager)), gui.Signals(), live=False,
                                runner=FakeRunner(), speaker=FakeSpeaker())  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window

    def store(self):
        import tempfile
        from pathlib import Path

        import memory

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = memory.MemoryStore(Path(folder.name) / "m.sqlite3")
        self.addCleanup(store.close)
        return store

    def test_an_empty_table_says_what_will_be_there_and_how_to_fill_it(self):  # Dawid 2026-11-09: decorate the pages
        store = self.store()
        window = self.make(memory=store)
        window.refresh_memories()
        hint = window.memory_hint
        self.assertFalse(hint.isHidden())
        self.assertIn("Nothing saved yet", hint.hint)
        store.add("Dawid likes techno", "fact")
        window.refresh_memories()
        self.assertTrue(hint.isHidden())  # there is something: no hint over it
        window.memory_search.setText("zebra <b>")
        window.refresh_memories()
        self.assertFalse(hint.isHidden())
        self.assertEqual(hint.hint, 'Nothing in her memory matches "zebra <b>".')
        self.assertIn("&lt;b&gt;", hint.text())  # typed text never becomes markup
        self.assertFalse(window.notification_hint.isHidden())
        self.assertIn("Nothing for you yet", window.notification_hint.hint)
        self.assertIn("press Run", window.stack_hint.hint)

    def test_memory_page_lists_adds_changes_and_forgets(self):
        store = self.store()
        store.add("Dawid likes techno")
        window = self.make(memory=store)
        window.show_page("Memory")
        self.assertEqual(window.memory_table.rowCount(), 1)
        window.memory_text.setText("Voice comes last")
        window.memory_kind.setCurrentText("decision")
        window.add_memory()
        self.assertEqual(store.count(), 2)
        self.assertIn("Remembered as #2", window.memory_note.text())
        window.memory_table.setCurrentCell(0, 0)
        window.fix_memory(ask=lambda: ("Dawid likes techno and lo-fi", True))
        self.assertEqual(store.get(1).text, "Dawid likes techno and lo-fi")
        window.memory_table.setCurrentCell(0, 0)
        window.forget_memory(confirm=lambda q: False)
        self.assertEqual(store.count(), 2)
        window.forget_memory(confirm=lambda q: True)
        self.assertEqual(store.count(), 1)

    def test_memory_page_mass_select_all_and_automatic_to_delete(self):
        store = self.store()
        store.add("A user note 1", "note")
        store.add("Auto chat 1", "chat")
        store.add("A user fact 2", "fact")
        store.add("Auto job 2", "job")
        window = self.make(memory=store)
        window.show_page("Memory")
        self.assertEqual(window.memory_table.rowCount(), 4)

        # Test select automatic memories
        window.select_automatic_memories()
        self.assertIn("Selected 2 automatic memories", window.memory_note.text())
        selected_ids = window.selected_memories()
        self.assertEqual(selected_ids, [2, 4])

        # Test fix_memory refuses multiple selections
        window.fix_memory()
        self.assertIn("Pick only one memory", window.memory_note.text())

        # Test forget_memory on multiple items (cancel)
        window.forget_memory(confirm=lambda q: False)
        self.assertEqual(store.count(), 4)

        # Test forget_memory on multiple items (confirm)
        window.forget_memory(confirm=lambda q: True)
        self.assertEqual(store.count(), 2)
        self.assertIn("Forgot 2 memories", window.memory_note.text())

        # Test select all
        window.select_all_memories()
        self.assertIn("Selected all 2 memories", window.memory_note.text())
        self.assertEqual(window.selected_memories(), [1, 3])
        window.forget_memory(confirm=lambda q: True)
        self.assertEqual(store.count(), 0)
        self.assertIn("Forgot 2 memories", window.memory_note.text())

    def test_a_memory_that_vanished_in_the_background_is_handled(self):
        store = self.store()
        store.add("an automatic note", kind="chat")
        store.add("Dawid likes techno")
        window = self.make(memory=store)
        window.show_page("Memory")
        window.memory_table.setCurrentCell(0, 0)
        store.delete(1)  # trimmed or expired by automemory while the list was on screen
        window.fix_memory(ask=lambda: self.fail("must not ask about a memory that is gone"))
        self.assertIn("not in the memory any more", window.memory_note.text())
        self.assertEqual(window.memory_table.rowCount(), 1)
        store.add("another automatic note", kind="chat")
        window.refresh_memories()
        window.memory_table.setCurrentCell(1, 0)
        store.delete(window.selected_memory())
        window.forget_memory(confirm=lambda q: self.fail("must not ask about a memory that is gone"))
        self.assertIn("not in the memory any more", window.memory_note.text())
        self.assertEqual(store.count(), 1)

    def test_a_secret_is_refused_with_the_reason(self):
        window = self.make(memory=self.store())
        window.memory_text.setText("my password is hunter2")
        window.add_memory()
        self.assertIn("Not saved", window.memory_note.text())

    def test_without_memory_the_page_says_so(self):
        window = self.make()
        self.assertFalse(window.memory_add.isEnabled())
        self.assertIn("memory is off", window.memory_note.text())

    def test_models_page_shows_the_status_lines(self):
        window = self.make(manager=FakeManager())
        window.on_event("models", FakeManager().status_lines())
        self.assertIn("LOADED", window.models_text.toPlainText())
        self.assertTrue(window.models_button.isEnabled())
        self.assertIn("not running", self.make().models_text.toPlainText())


@unittest.skipIf(gui is None, "PySide6 is not installed")
class VoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, accept=True, voice=None):
        voice = voice or FakeVoice()
        engine = FakeEngine(accept)
        played = []
        window = gui.MainWindow(engine, gui.Signals(), live=False, runner=FakeRunner(), voice=voice,
                                play=lambda: played.append(1), speaker=FakeSpeaker())  # fmt: skip
        window.played = played
        self.addCleanup(window.deleteLater)
        return window, engine, voice

    def on(self, window):
        """Press Voice and let the listener report that it is ready."""
        window.voice_button.click()
        window.on_event("voice", {"event": "ready", "device": "Razer Seiren"})

    def text(self, window):
        return window.log_text()

    def test_not_my_voice_asks_stops_her_and_tells_the_listener(self):  # Dawid 2026-11-07: family woke her
        window, engine, voice = self.make()
        self.assertFalse(window.not_me_button.isEnabled())  # not listening
        window.voice_button.click()
        window.on_event("voice", {"event": "ready", "device": "Razer Seiren"})
        self.assertFalse(window.not_me_button.isEnabled())  # listening, but no voice ID: nothing to learn from
        window.on_event("voice", {"event": "ready", "device": "Razer Seiren", "voice_id": True})
        self.assertTrue(window.not_me_button.isEnabled())
        asked = []
        self.assertFalse(window.not_my_voice(confirm=lambda q: asked.append(q) or False))
        self.assertIn("refused from now on", asked[0])
        self.assertNotIn("notme", voice.sent)  # No: nothing happens
        self.assertTrue(window.not_my_voice(confirm=lambda q: True))
        self.assertEqual(voice.sent[-1], "notme")
        self.assertGreaterEqual(engine.stopped, 1)
        window.on_event("voice", {"event": "not_me", "stored": 2, "kept": 3})
        self.assertIn("learned: that voice is not you - 2 call(s) stored, 3", self.text(window))
        window.on_event("voice", {"event": "not_me", "stored": 0, "kept": 3})
        self.assertIn("no voice call got through in the last 2 minutes", self.text(window))
        window.voice_button.click()  # off
        self.assertFalse(window.not_me_button.isEnabled())
        self.assertFalse(window.not_my_voice(confirm=lambda q: True))

    def test_the_button_starts_the_listener_and_ready_turns_it_on(self):
        window, _, voice = self.make()
        window.voice_button.click()
        self.assertEqual(voice.started, 1)
        self.assertEqual(window.voice_button.text(), "Voice: starting...")
        window.on_event("voice", {"event": "ready", "device": "Razer Seiren"})
        self.assertEqual(window.voice_button.text(), "Voice: on")
        self.assertIn("hey Teto", window.voice_state.text())
        self.assertIn("Razer Seiren", self.text(window))

    def test_a_missing_add_on_leaves_the_button_off_and_says_why(self):
        window, _, _ = self.make(voice=FakeVoice("the voice add-on is not installed yet: run  python setup_voice.py  once"))
        window.voice_button.click()
        self.assertFalse(window.voice_button.isChecked())
        self.assertEqual(window.voice_button.text(), "Voice: off")
        self.assertIn("setup_voice.py", self.text(window))

    def test_pressing_the_button_again_switches_the_microphone_off(self):
        window, _, voice = self.make()
        self.on(window)
        window.voice_button.click()
        self.assertEqual(voice.stops, 1)
        self.assertFalse(window.voice_button.isChecked())
        self.assertEqual(window.voice_state.text(), "")

    def test_hey_teto_plays_the_sound_and_waits_for_a_command(self):
        window, _, _ = self.make()
        self.on(window)
        window.on_event("voice", {"event": "wake"})
        self.assertEqual(window.played, [1])
        self.assertIn("listening", window.voice_state.text())
        window.on_event("voice", {"event": "listening", "seconds": 8})
        self.assertIn("8 s", window.voice_state.text())

    def test_start_voice_does_what_pressing_the_button_does(self):
        window, _, voice = self.make()
        window.start_voice()
        self.assertEqual(voice.started, 1)
        self.assertTrue(window.voice_button.isChecked())
        self.assertEqual(window.voice_button.text(), "Voice: starting...")

    def test_start_voice_with_a_missing_add_on_says_why_and_stays_off(self):
        window, _, _ = self.make(voice=FakeVoice("the voice add-on is not installed yet: run  python setup_voice.py  once"))
        window.start_voice()
        self.assertFalse(window.voice_button.isChecked())
        self.assertIn("setup_voice.py", self.text(window))

    def test_voice_is_on_by_default_with_the_webcam_microphone(self):
        self.assertTrue(gui.config.VOICE_AUTOSTART)
        self.assertEqual(gui.config.VOICE_DEVICE, "C920")
        self.assertEqual(gui.voice_args()[gui.voice_args().index("--device") + 1], "C920")

    def test_a_voice_command_is_sent_like_typed_text_and_shown_as_voice(self):
        window, engine, _ = self.make()
        self.on(window)
        window.on_event("voice", {"event": "command", "text": "open notepad"})
        self.assertEqual(engine.submitted, ["open notepad"])
        self.assertIn("You (voice) > open notepad", self.text(window))
        self.assertIn("hey Teto", window.voice_state.text())

    def test_a_voice_command_while_busy_is_refused_and_says_so(self):
        window, _engine, _ = self.make(accept=False)
        self.on(window)
        window.on_event("voice", {"event": "command", "text": "open notepad"})
        self.assertIn("did not take", self.text(window))
        self.assertNotIn("You (voice)", self.text(window))

    def test_the_word_stop_ends_actions_without_asking_a_model_and_keeps_listening(self):
        window, engine, voice = self.make()
        self.on(window)
        window.on_event("voice", {"event": "command", "text": "Stop."})
        self.assertEqual(engine.submitted, [])
        self.assertEqual(engine.stopped, 1)
        self.assertTrue(window.voice_button.isChecked())
        self.assertEqual(voice.stops, 0)

    def test_the_red_button_stops_everything_and_the_microphone(self):
        window, engine, voice = self.make()
        self.on(window)
        window.stop_button.click()
        self.assertEqual(engine.stopped, 1)
        self.assertEqual(voice.stops, 1)
        self.assertFalse(window.voice_button.isChecked())

    def test_events_after_switching_off_are_ignored(self):
        window, engine, _ = self.make()
        self.on(window)
        window.voice_button.click()
        window.on_event("voice", {"event": "command", "text": "open notepad"})
        window.on_event("voice", {"event": "wake"})
        self.assertEqual(engine.submitted, [])
        self.assertEqual(window.played, [])

    def test_timeout_and_ignored_keep_it_listening(self):
        window, _, _ = self.make()
        self.on(window)
        window.on_event("voice", {"event": "wake"})
        window.on_event("voice", {"event": "timeout"})
        self.assertIn("no command", self.text(window))
        self.assertIn("hey Teto", window.voice_state.text())
        window.on_event("voice", {"event": "ignored"})
        self.assertTrue(window.voice_button.isChecked())

    def test_an_error_event_switches_off_and_shows_the_message(self):
        window, _, _ = self.make()
        self.on(window)
        window.on_event("voice", {"event": "error", "message": "microphone problem: no device"})
        self.assertFalse(window.voice_button.isChecked())
        self.assertIn("microphone problem: no device", self.text(window))

    def test_the_listener_dying_by_itself_is_reported_with_its_last_lines(self):
        window, _, _ = self.make()
        self.on(window)
        window.on_event("voice", {"event": "exit", "code": 1, "tail": ["Traceback", "ImportError: x"], "current": True})
        self.assertFalse(window.voice_button.isChecked())
        self.assertIn("ImportError: x", self.text(window))

    def test_the_exit_of_a_listener_we_stopped_is_not_an_error(self):
        window, _, _ = self.make()
        self.on(window)
        window.on_event("voice", {"event": "exit", "code": 1, "tail": [], "current": False})
        self.assertTrue(window.voice_button.isChecked())
        self.assertNotIn("[error]", self.text(window))

    def test_listener_options_come_from_the_config(self):
        args = gui.voice_args()
        self.assertEqual(args[:2], ["--model", gui.config.VOICE_MODEL])
        self.assertIn("--language", args)
        with mock.patch.object(gui.config, "VOICE_DEVICE", "seiren"), mock.patch.object(gui.config, "VOICE_NEEDS_HEY", False):
            args = gui.voice_args()
        self.assertEqual(args[args.index("--device") + 1], "seiren")
        self.assertIn("--no-hey", args)
        self.assertIn("--control", args)  # the window mutes the microphone while Teto talks

    def test_vietnamese_never_wakes_her_unless_it_is_switched_off(self):
        args = gui.voice_args()
        self.assertIn("--english-only", args)
        self.assertTrue(args[args.index("--gate-log") + 1].endswith("voice_gate.log"))
        with mock.patch.object(gui.config, "VOICE_ENGLISH_ONLY", False):
            self.assertNotIn("--english-only", gui.voice_args())


@unittest.skipIf(gui is None, "PySide6 is not installed")
class SpeakTests(unittest.TestCase):
    """Teto reads her chat answers aloud, and the microphone is muted meanwhile."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, can_say=True):
        voice, speaker = FakeVoice(), FakeSpeaker(can_say)
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=voice,
                                play=lambda: None, speaker=speaker)  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window, voice, speaker

    def test_speaking_is_on_by_default(self):
        window, _, _ = self.make()
        self.assertTrue(gui.config.SPEAK)
        self.assertTrue(window.speak_button.isChecked())
        self.assertEqual(window.speak_button.text(), "Speak: on")

    def test_a_chat_answer_is_shown_and_read_aloud_with_the_microphone_muted_first(self):
        window, voice, speaker = self.make()
        window.on_event("lines", ["Teto > Hi there :)"])
        self.assertIn("Teto > Hi there :)", window.log_text())
        self.assertEqual(speaker.said, ["Hi there :)"])  # speech.speakable removes the smiley
        self.assertEqual(voice.sent, ["mute"])

    def test_miku_and_neru_answers_are_read_too_but_notes_and_results_are_not(self):
        window, _, speaker = self.make()
        window.on_event("lines", ["(loading miku...)", "Miku > Use a list.", "[done] opened notepad", "Neru > Fix the loop."])
        self.assertEqual(speaker.said, ["Use a list.\nFix the loop."])

    def test_lines_without_a_chat_answer_say_nothing_and_do_not_mute(self):
        window, voice, speaker = self.make()
        window.on_event("lines", ["[done] opened notepad", "(note)"])
        self.assertEqual(speaker.said, [])
        self.assertEqual(voice.sent, [])

    def test_with_speak_off_nothing_is_said(self):
        window, voice, speaker = self.make()
        window.speak_button.click()
        self.assertEqual(window.speak_button.text(), "Speak: off")
        window.on_event("lines", ["Teto > Hello"])
        self.assertEqual(speaker.said, [])
        self.assertNotIn("mute", voice.sent)

    def test_when_she_is_done_the_microphone_comes_back(self):
        window, voice, _ = self.make()
        window.on_event("lines", ["Teto > Hello"])
        window.on_event("speech", {"event": "done"})
        self.assertEqual(voice.sent, ["mute", "unmute"])
        window.on_event("speech", {"event": "done"})  # a late second report changes nothing
        self.assertEqual(voice.sent, ["mute", "unmute"])

    def test_text_that_cannot_be_said_gives_the_microphone_back_at_once(self):
        window, voice, _ = self.make(can_say=False)
        window.on_event("lines", ["Teto > Hello"])
        self.assertEqual(voice.sent, ["mute", "unmute"])

    def test_a_speech_problem_is_shown_once(self):
        window, _, _ = self.make()
        for _ in range(2):
            window.on_event("lines", ["Teto > Hello"])
            window.on_event("speech", {"event": "error", "message": "no voice installed"})
        self.assertEqual(window.log_text().count("speech problem: no voice installed"), 1)

    def test_the_stop_words_and_the_red_button_cut_her_off(self):
        window, voice, speaker = self.make()
        window.on_event("lines", ["Teto > A very long answer"])
        window.stop_button.click()
        self.assertEqual(speaker.stops, 1)
        self.assertEqual(voice.sent[-1], "unmute")

    def test_switching_speak_off_while_she_talks_stops_her(self):
        window, voice, speaker = self.make()
        window.on_event("lines", ["Teto > Hello"])
        window.speak_button.click()
        self.assertFalse(speaker.talking)
        self.assertEqual(voice.sent, ["mute", "unmute"])

    def test_closing_the_window_stops_her(self):
        window, _, speaker = self.make()
        window.close()
        self.assertGreaterEqual(speaker.stops, 1)


@unittest.skipIf(gui is None, "PySide6 is not installed")
@unittest.skipIf(gui is None, "PySide6 is not installed")
class ThinkButtonTests(unittest.TestCase):
    """The Think button: Teto thinks before her chat answers."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self):
        from main import Session

        session = Session(None, lambda name: None)
        window = gui.MainWindow(FakeEngine(session=session), gui.Signals(), live=False, runner=FakeRunner(),
                                voice=FakeVoice(), play=lambda: None, speaker=FakeSpeaker(True))  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window, session

    def test_off_at_the_start_and_the_click_switches_the_session(self):
        window, session = self.make()
        self.assertEqual((window.think_button.isChecked(), window.think_button.text()), (False, "Think: off"))
        window.think_button.click()
        self.assertTrue(session.think)
        self.assertEqual(window.think_button.text(), "Think: on")
        self.assertIn("thinking: on", window.log_lines[-1])
        window.think_button.click()
        self.assertFalse(session.think)

    def test_the_switches_are_not_cut_off_beside_the_voice_buttons(self):  # Dawid 2026-11-09: "peak: o", "hink: o"
        window, _ = self.make()
        window.resize(1180, 760)
        window.show_page("Chat")
        window.show()
        self.app.processEvents()
        for button in (window.voice_button, window.not_me_button, window.speak_button, window.think_button,
                       window.copy_button, *window.mode_buttons.values()):  # fmt: skip
            self.assertGreaterEqual(button.width(), button.sizeHint().width(), button.text())
        self.assertGreater(window.voice_button.y(), window.mode_buttons["teto"].y())  # a row of their own
        window.hide()

    def test_think_typed_in_the_box_moves_the_button_too(self):
        window, session = self.make()
        session.handle("/think on")
        window.apply_state({"busy": False, "mode": "auto", "persona": "teto", "status": None})
        self.assertEqual((window.think_button.isChecked(), window.think_button.text()), (True, "Think: on"))


class RealVoiceTests(unittest.TestCase):
    """Her real voice (RVC): loaded in the background, reported in the log, and never required."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, rvc=None):
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=FakeVoice(),
                                play=lambda: None, speaker=FakeSpeaker(), rvc=rvc)  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window

    def test_without_a_real_voice_starting_it_does_nothing(self):
        window = self.make()
        before = window.log_text()
        window.start_rvc()
        self.assertEqual(window.log_text(), before)

    def test_it_is_started_in_the_background(self):
        rvc = FakeRvc()
        self.make(rvc).start_rvc()
        self.assertEqual(rvc.starts, 1)

    def test_a_start_problem_is_shown_and_the_plain_voice_stays(self):
        window = self.make(FakeRvc("the real voice is not installed yet: run  python setup_rvc.py  once"))
        window.start_rvc()
        self.assertIn("setup_rvc.py", window.log_text())
        self.assertIn("plain voice", window.log_text())

    def test_its_events_are_told_in_plain_words(self):
        window = self.make(FakeRvc())
        window.on_event("rvc", {"event": "loading", "device": "cuda:0"})
        window.on_event("rvc", {"event": "ready", "device": "cuda:0"})
        window.on_event("rvc", {"event": "error", "message": "model broken"})
        window.on_event("rvc", {"event": "exit", "code": 1, "tail": ["boom"], "current": True})
        window.on_event("rvc", {"event": "exit", "code": 0, "tail": [], "current": False})  # an old worker: silent
        text = window.log_text()
        self.assertIn("loading Teto's real voice", text)
        self.assertIn("real voice is ready, on cuda:0", text)
        self.assertIn("real voice problem: model broken", text)
        self.assertIn("the real voice stopped, code 1: boom", text)
        self.assertEqual(text.count("stopped"), 1)

    def test_a_fallback_is_a_note_and_does_not_end_the_speech(self):
        window = self.make(FakeRvc())
        voice = window.voice
        window.on_event("lines", ["Teto > Hello"])
        window.on_event("speech", {"event": "fallback", "message": "the real voice is still loading"})
        self.assertIn("still loading", window.log_text())
        self.assertEqual(voice.sent, ["mute"])  # still talking, the microphone stays muted
        window.on_event("speech", {"event": "done"})
        self.assertEqual(voice.sent, ["mute", "unmute"])

    def test_a_late_fallback_after_the_speech_was_stopped_says_nothing(self):
        window = self.make(FakeRvc())
        before = window.log_text()
        window.on_event("speech", {"event": "fallback", "message": "the real voice is still loading"})
        self.assertEqual(window.log_text(), before)

    def test_closing_the_window_stops_the_worker(self):
        rvc = FakeRvc()
        self.make(rvc).close()
        self.assertEqual(rvc.stopped, 1)

    def test_the_default_speaker_gets_the_converter(self):
        rvc = FakeRvc()
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=FakeVoice(), rvc=rvc)
        self.addCleanup(window.deleteLater)
        self.assertIs(window.speaker.converter, rvc)

    def test_the_config_builds_a_client_or_nothing(self):
        emitted = []
        client = gui.build_rvc(lambda kind, event: emitted.append((kind, event)))
        self.assertIsInstance(client, gui.rvc_client.RvcClient)
        old = gui.config.SPEAK_RVC
        gui.config.SPEAK_RVC = False
        try:
            self.assertIsNone(gui.build_rvc(lambda *a: None))
        finally:
            gui.config.SPEAK_RVC = old


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(gui is None, "PySide6 is not installed")
class AIStacksPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import test_aistack  # the same fixed three-model team as the AI Stacks tests
        cls._team = mock.patch.multiple(gui.config, **test_aistack.TEST_TEAM)
        cls._team.start()
        cls.addClassCleanup(cls._team.stop)
        cls.app = QApplication.instance() or QApplication([])

    def make(self, with_stack=True):
        self.lm = FakeLM()
        self.chat_events = []
        session = FakeSession()
        self.stack = None
        if with_stack:
            self.stack = aistack.Stack(
                self.lm.chat, emit=lambda kind, payload: self.chat_events.append((kind, payload)),
                settings=aistack.Settings(None), available=self.lm.available, loaded=self.lm.loaded,
                resolve=self.lm.resolve, autostart=False,
            )  # fmt: skip
            self.addCleanup(self.stack.close)
            session.stack = self.stack
        window = gui.MainWindow(gui_engine(session), gui.Signals(), live=False, runner=FakeRunner(),
                                voice=FakeVoice(), play=lambda: None, speaker=FakeSpeaker())  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window

    def type_task(self, window, text, tier="Auto"):
        window.stack_input.setText(text)
        window.stack_tier.setCurrentText(tier)
        window.stack_run.click()

    def select(self, window, number):
        for row in range(window.stack_table.rowCount()):
            if window.stack_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == number:
                window.stack_table.selectRow(row)
                return
        self.fail(f"task #{number} is not in the table")

    def test_it_is_the_sixth_page_with_its_own_button(self):
        window = self.make()
        self.assertEqual(gui.PAGES[5], "AI Stacks")
        window.nav["AI Stacks"].click()
        self.assertEqual(window.pages.currentIndex(), gui.PAGES.index("AI Stacks"))
        self.assertEqual([window.stack_tabs.tabText(i) for i in range(4)], ["Pipeline", "Models", "Routing", "Approvals"])

    def test_opening_the_page_starts_no_task_and_calls_no_model(self):
        window = self.make()
        window.nav["AI Stacks"].click()
        window.fill_stack_models(self.stack.roster())
        self.assertEqual(self.stack.tasks(), [])
        self.assertEqual(self.lm.calls, [])
        self.assertEqual(window.stack_table.rowCount(), 0)

    def test_run_sends_a_task_and_the_page_shows_the_real_result(self):
        window = self.make()
        self.type_task(window, "what is the capital of Poland?")
        self.assertEqual(window.stack_input.text(), "")
        self.assertEqual(window.stack_table.rowCount(), 1)
        self.assertEqual(window.stack_table.item(0, 1).text(), "queued")
        self.stack.drain()
        window.refresh_stack()
        self.assertEqual([window.stack_table.item(0, c).text() for c in range(4)], ["1", "done", "easy", "teto"])
        self.select(window, 1)
        details = window.stack_details.toPlainText()
        for part in ("REQUEST", "what is the capital of Poland?", "easy tasks go to teto", "sent to teto", "RESULT"):
            self.assertIn(part, details)

    def test_the_tier_box_forces_the_tier_and_an_empty_box_runs_nothing(self):
        window = self.make()
        self.type_task(window, "   ")
        self.assertEqual(self.stack.tasks(), [])
        self.type_task(window, "what is the capital of Poland?", "Medium")
        self.assertEqual(self.stack.task(1).tier_reason, "you chose the tier")
        self.stack.drain()
        self.assertEqual(self.stack.task(1).answered_by, "miku")

    def test_a_vague_task_shows_the_question_and_you_answer_it_here(self):
        window = self.make()
        self.type_task(window, "fix it")
        self.select(window, 1)
        self.assertEqual(window.stack_table.item(0, 1).text(), "needs your answer")
        self.assertTrue(window.stack_answer_button.isEnabled())
        self.assertIn("TETO ASKS YOU", window.stack_details.toPlainText())
        self.assertEqual(window.nav["AI Stacks"].text(), "AI Stacks  (1)")
        window.answer_stack(ask=lambda: ("my python script prints nothing", True))
        self.assertEqual(self.stack.task(1).status, "queued")
        self.assertEqual(window.nav["AI Stacks"].text(), "AI Stacks")
        self.stack.drain()
        window.refresh_stack()
        self.assertEqual(window.stack_table.item(0, 1).text(), "done")

    def test_a_model_that_asks_first_waits_for_the_buttons_on_the_approvals_tab(self):
        window = self.make()
        self.type_task(window, "why does my loop crash at the end?")
        self.stack.drain()
        window.refresh_stack()
        self.assertEqual(window.stack_table.item(0, 1).text(), "waits for your approval")
        self.assertEqual(self.lm.calls, [])
        self.assertEqual(window.stack_tabs.tabText(3), "Approvals (1)")
        self.assertEqual(window.stack_approval_list.count(), 1)
        self.assertIn("WAITING", window.stack_approval_list.item(0).text())
        self.assertFalse(window.stack_allow_button.isEnabled())  # nothing is chosen yet
        window.stack_approval_list.setCurrentRow(0)
        self.assertTrue(window.stack_allow_button.isEnabled())
        window.stack_allow_button.click()
        self.assertEqual(self.stack.approvals()[0].status, "approved")
        self.stack.drain()
        window.refresh_stack()
        self.assertEqual(window.stack_table.item(0, 1).text(), "done")
        self.assertFalse(window.stack_allow_button.isEnabled())

    def test_refusing_keeps_the_big_model_out(self):
        window = self.make()
        self.type_task(window, "why does my loop crash at the end?")
        self.stack.drain()
        window.refresh_stack()
        window.stack_approval_list.setCurrentRow(0)
        window.stack_refuse_button.click()
        self.stack.drain()
        self.assertNotIn("neru", self.lm.models_called())
        self.assertEqual(self.stack.task(1).answered_by, "miku")

    def test_cancel_and_retry_buttons_follow_the_state_of_the_selected_task(self):
        window = self.make()
        self.type_task(window, "what is the capital of Poland?")
        self.select(window, 1)
        self.assertTrue(window.stack_cancel_button.isEnabled())
        self.assertFalse(window.stack_retry_button.isEnabled())
        window.stack_cancel_button.click()
        self.assertEqual(window.stack_table.item(0, 1).text(), "cancelled")
        self.assertFalse(window.stack_cancel_button.isEnabled())
        self.assertTrue(window.stack_retry_button.isEnabled())
        window.stack_retry_button.click()
        self.stack.drain()
        window.refresh_stack()
        self.assertEqual(window.stack_table.item(0, 1).text(), "done")

    def test_a_failed_task_shows_why_it_escalated_and_why_it_failed(self):
        window = self.make()
        self.stack.set_ask_first("neru", False)
        for alias in ("teto", "miku", "neru"):
            self.lm.replies[alias] = [BAD_CODE]
        self.type_task(window, "what is the capital of Poland?")
        self.stack.drain()
        window.refresh_stack()
        self.select(window, 1)
        details = window.stack_details.toPlainText()
        self.assertEqual(window.stack_table.item(0, 1).text(), "failed")
        self.assertIn("escalating to the medium tier", details)
        self.assertIn("syntax error on line 1", details)
        self.assertIn("ENDED: gave up", details)

    def test_the_models_tab_shows_the_real_state_and_the_switches_work(self):
        window = self.make()
        self.lm.offered = ["id-teto", "id-miku"]
        window.fill_stack_models(self.stack.roster())
        table = window.stack_models
        self.assertEqual(table.rowCount(), 3)
        self.assertEqual([table.item(r, 3).text() for r in range(3)],
                         ["available, loaded", "available, not loaded (a swap first)", "not found in LM Studio"])  # fmt: skip
        self.assertEqual(table.item(2, 5).checkState(), Qt.CheckState.Checked)  # neru asks first
        table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
        self.assertFalse(self.stack.settings.enabled["miku"])
        table.item(2, 5).setCheckState(Qt.CheckState.Unchecked)
        self.assertFalse(self.stack.settings.ask_first["neru"])

    def test_filling_the_table_is_not_taken_for_a_click(self):
        window = self.make()
        window.fill_stack_models(self.stack.roster())
        self.assertTrue(all(self.stack.settings.enabled.values()))
        self.assertTrue(self.stack.settings.ask_first["neru"])

    def test_the_routing_tab_changes_the_routes_and_the_second_opinion(self):
        window = self.make()
        self.assertEqual({t: b.currentText() for t, b in window.route_boxes.items()},
                         {"easy": "teto", "medium": "miku", "hard": "neru"})  # fmt: skip
        window.route_boxes["easy"].setCurrentText("miku")
        window.route_boxes["easy"].activated.emit(window.route_boxes["easy"].currentIndex())
        self.assertEqual(self.stack.settings.routes["easy"], "miku")
        window.review_box.setCurrentIndex(window.review_box.findData("all"))
        window.review_box.activated.emit(window.review_box.currentIndex())
        self.assertEqual(self.stack.settings.review, "all")

    def test_stack_events_redraw_the_page_and_lines_reach_the_chat(self):
        window = self.make()
        self.stack.submit("what is the capital of Poland?")
        window.on_event("stack", {"task": 1})
        self.assertEqual(window.stack_table.rowCount(), 1)
        window.on_event("lines", ["Teto > AI Stacks task #1 is done (teto): Warsaw"])
        self.assertIn("AI Stacks task #1 is done", self.text(window))
        window.on_event("stackroster", self.stack.roster())
        self.assertEqual(window.stack_models.rowCount(), 3)
        window.on_event("stackroster", ["[error] boom"])
        self.assertIn("boom", window.stack_note.text())

    def text(self, window):
        return window.log_text()

    def test_without_a_stack_the_page_says_so_and_nothing_breaks(self):
        window = self.make(with_stack=False)
        window.nav["AI Stacks"].click()
        self.assertFalse(window.stack_tabs.isEnabled())
        self.assertIn("not running", window.stack_note.text())
        window.run_stack_task()
        window.refresh_stack()

    def test_the_stack_chip_puts_the_command_in_the_box(self):
        window = self.make()
        window.chips["/stack"].click()
        self.assertEqual(window.prompt.toPlainText(), "/stack ")


@unittest.skipIf(gui is None, "PySide6 is not installed")
class SettingsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import tempfile
        from pathlib import Path

        before = {s.key: getattr(config, s.key) for s in settings.SETTINGS}  # Save changes config: put it back
        self.addCleanup(lambda: [setattr(config, key, value) for key, value in before.items()])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "settings.json"
        self.made = []  # real-voice clients made after a settings change

        def make_rvc():
            self.made.append(FakeRvc())
            return self.made[-1]

        self.rvc, self.speaker, self.voice = FakeRvc(), FakeSpeaker(), FakeVoice()
        self.window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=self.voice,
                                     speaker=self.speaker, rvc=self.rvc, settings_store=settings.Store(self.path),
                                     make_rvc=make_rvc)  # fmt: skip
        self.addCleanup(self.window.deleteLater)
        self.page = self.window.settings_page

    def test_scrolling_over_a_field_scrolls_the_page_and_never_changes_the_value(self):  # Dawid 2026-11-09
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QScrollArea, QSpinBox

        self.window.resize(1000, 500)
        self.window.nav["Settings"].click()
        self.window.show()
        self.app.processEvents()
        box = self.page.findChildren(QSpinBox)[0]
        bar = self.page.findChild(QScrollArea, "settingsScroll").verticalScrollBar()
        before, top = box.value(), bar.value()

        def wheel(target):
            event = QWheelEvent(QPointF(5, 5), QPointF(box.mapToGlobal(QPoint(5, 5))), QPoint(0, 0), QPoint(0, -120),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase,
                                False)  # fmt: skip
            self.app.sendEvent(target, event)
            self.app.processEvents()

        wheel(box)
        self.assertEqual(box.value(), before)  # not clicked: the value stays
        self.assertGreater(bar.value(), top)  # the page scrolled instead
        with mock.patch.object(box, "hasFocus", return_value=True):  # clicked: the wheel belongs to the field
            wheel(box)
        self.assertNotEqual(box.value(), before)

    def test_the_status_dot_moves_like_before_but_is_a_flat_circle(self):  # Dawid 2026-11-09, twice
        from PySide6.QtGui import QImage, QPainter

        orb = self.window.orb
        self.assertTrue(hasattr(orb, "_timer"))  # breathing, pulses, rings: animated again
        orb.set_state("listening", "#ff0000")
        self.assertEqual(orb.state, "listening")
        image = QImage(orb.width(), orb.height(), QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        orb._paint(painter, 0.0)
        painter.end()
        middle = orb.width() // 2
        for x, y in ((middle, middle), (middle - 4, middle - 4), (middle + 4, middle + 4)):
            pixel = image.pixelColor(x, y)
            self.assertEqual((pixel.red(), pixel.green(), pixel.blue()), (255, 0, 0), (x, y))  # no light spot, no shade

    def test_it_is_the_last_page_with_its_own_button(self):
        self.assertEqual(gui.PAGES[-1], "Settings")
        self.window.nav["Settings"].click()
        self.assertIs(self.window.pages.currentWidget(), self.page)

    def test_the_page_shows_what_is_in_effect_and_nothing_waits_for_save(self):
        values = self.page.values()
        self.assertEqual(values["SPEAK_RATE"], config.SPEAK_RATE)
        self.assertEqual(values["CHAT_MODE"], config.CHAT_MODE)
        self.assertEqual(values["TRUSTED_SITES"], ", ".join(config.TRUSTED_SITES))
        self.assertEqual(self.page.pending(), [])
        self.assertFalse(self.page.save_button.isEnabled())

    def test_save_keeps_the_change_applies_it_and_says_when_it_works(self):
        self.page.widgets["SPEAK_RATE"].setValue(5)
        self.page.widgets["CHAT_MODE"].setCurrentIndex(self.page.widgets["CHAT_MODE"].findData("auto"))
        self.assertTrue(self.page.save_button.isEnabled())
        self.page.save_button.click()
        import json

        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"CHAT_MODE": "auto", "SPEAK_RATE": 5})
        self.assertEqual((config.SPEAK_RATE, config.CHAT_MODE), (5, "auto"))
        self.assertEqual(self.speaker.rate, 5)  # the speaking voice changes at once
        self.assertIn("Saved 2 changes", self.page.status.text())
        self.assertIn("after a restart", self.page.status.text().lower())
        self.assertFalse(self.page.save_button.isEnabled())

    def test_a_value_that_does_not_fit_is_refused_and_nothing_is_written(self):
        sites = config.TRUSTED_SITES
        self.page.widgets["TRUSTED_SITES"].setText("instagram.com, not a site")
        self.page.save_button.click()
        self.assertIn("Not saved", self.page.status.text())
        self.assertFalse(self.path.exists())
        self.assertEqual(config.TRUSTED_SITES, sites)

    def test_undo_and_defaults(self):
        self.page.widgets["SPEAK_VOLUME"].setValue(30)
        self.page.undo_button.click()
        self.assertEqual(self.page.values()["SPEAK_VOLUME"], config.SPEAK_VOLUME)
        self.page.widgets["SPEAK_VOLUME"].setValue(30)
        self.page.save()
        self.page._confirm = lambda text: True
        self.page.defaults_button.click()
        self.assertEqual(self.page.values()["SPEAK_VOLUME"], self.page.store.defaults["SPEAK_VOLUME"])
        self.assertEqual(config.SPEAK_VOLUME, 30)  # only shown, not kept, until Save
        self.page.save()
        self.assertEqual(config.SPEAK_VOLUME, self.page.store.defaults["SPEAK_VOLUME"])

    def test_a_new_pitch_reloads_her_real_voice(self):
        self.page.widgets["RVC_PITCH"].setValue(3)
        self.page.save()
        self.assertEqual(config.RVC_PITCH, 3)
        self.assertEqual(self.rvc.stopped, 1)  # the old one is stopped
        self.assertEqual(len(self.made), 1)  # a new one with the new pitch
        self.assertIs(self.window.rvc, self.made[0])
        self.assertTrue(self.window.speak_button.isChecked())  # Speak is on by default, so it loads at once
        self.assertEqual(self.made[0].starts, 1)
        self.assertIn("reloading her real voice", self.window.log_text())

    def test_switching_the_real_voice_off_stops_it(self):
        self.page.widgets["SPEAK_RVC"].setChecked(False)
        self.page.save()
        self.assertEqual(self.rvc.stopped, 1)
        self.assertIsNone(self.window.rvc)
        self.assertEqual(self.made, [])
        self.assertIn("real voice is off", self.window.log_text())

    def test_test_voice_says_one_sentence_even_with_speak_off(self):
        self.window.speak_button.setChecked(False)
        self.window.toggle_speak(False)
        self.page.test_button.click()
        self.assertEqual(self.speaker.said, [gui.gui_settings.TEST_SENTENCE])
        self.assertIn("mute", self.voice.sent)

    def test_listening_settings_are_used_the_next_time_voice_is_switched_on(self):
        language = self.page.widgets["VOICE_LANGUAGE"]
        language.setCurrentIndex(language.findData("pl"))
        self.page.save()
        self.window.toggle_voice(True)
        self.assertIn("pl", self.voice.args)
        self.assertEqual(self.voice.args[self.voice.args.index("--language") + 1], "pl")

    def test_without_a_file_the_page_still_works_and_writes_nothing(self):
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=FakeVoice(),
                                speaker=FakeSpeaker())  # fmt: skip
        self.addCleanup(window.deleteLater)
        self.assertIsNone(window.settings_store.path)
        self.assertIn("no settings file", window.settings_page.about.text())
        self.assertIn("settings.json", self.page.about.text())  # the window with a file says where it is
        window.settings_page.widgets["SPEAK_RATE"].setValue(-2)
        self.assertEqual(window.settings_page.save(), ["SPEAK_RATE"])
        self.assertEqual(config.SPEAK_RATE, -2)  # applied (and put back by the clean-up), but kept nowhere


@unittest.skipIf(gui is None, "PySide6 is not installed")
class NotificationsPageTests(unittest.TestCase):
    """"I'll tell Dawid": the page, the count and the red glow of its button."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, store=None):
        store = store if store is not None else notifications.Store(None)
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=FakeVoice(),
                                speaker=FakeSpeaker(), notification_store=store)  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window, store

    @staticmethod
    def look(window):
        """What a job leaves in the file shows up after a few ticks of the window's own clock."""
        for _ in range(3):
            window.inbox_tick()

    def test_the_page_sits_before_settings(self):
        self.assertEqual(gui.PAGES[-2:], ("Notifications", "Settings"))

    def test_nothing_new_means_no_glow_and_no_count(self):
        window, _ = self.make()
        button = window.nav["Notifications"]
        self.assertEqual((button.text(), button.property("alert")), ("Notifications", "0"))

    def test_a_new_notification_makes_the_button_glow_red_and_count(self):
        window, store = self.make()
        store.add("WhatsApp", "Anna", "ask Dawid about Friday", "ok - by teto", "Anna asks about Friday")
        self.look(window)
        button = window.nav["Notifications"]
        self.assertEqual(button.text(), "Notifications  (1)")
        self.assertIn(button.property("alert"), ("1", "2"))
        shades = set()
        for _ in range(4):
            window.inbox_tick()
            shades.add(button.property("alert"))
        self.assertEqual(shades, {"1", "2"})  # it pulses between two reds

    def test_the_glow_is_in_the_style_sheet(self):
        window, _ = self.make()
        self.assertIn('QPushButton#nav[alert="1"]', window.styleSheet())
        self.assertIn('QPushButton#nav[alert="2"]', window.styleSheet())

    def test_opening_the_page_lists_them_and_stops_the_glow(self):
        window, store = self.make()
        store.add("Messenger", "Bo", "tell Dawid hi", "ok", "Bo says hi")
        store.add("Instagram", "Cy", "ask him", "ok", "")
        window.nav["Notifications"].click()
        table = window.notification_table
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual([table.item(row, 3).text() for row in range(2)], ["Cy", "Bo"])  # newest first
        self.assertEqual(table.item(0, 4).text(), "(see what they wrote)")
        self.assertEqual(table.item(0, 0).text(), "NEW")
        self.assertEqual(window.nav["Notifications"].property("alert"), "0")
        table.selectRow(1)
        self.assertIn("Bo says hi", window.notification_details.toPlainText())
        self.assertIn("tell Dawid hi", window.notification_details.toPlainText())
        self.assertEqual(store.unread(), 2)  # still new while you are looking

    def test_leaving_the_page_marks_what_it_showed_as_seen(self):
        window, store = self.make()
        store.add("Messenger", "Bo", "x", "y", "n")
        window.nav["Notifications"].click()
        window.nav["Chat"].click()
        self.assertEqual(store.unread(), 0)
        self.assertEqual(window.nav["Notifications"].text(), "Notifications")
        self.assertEqual(window.nav["Notifications"].property("alert"), "0")

    def test_one_that_arrives_while_you_are_away_glows_again(self):
        window, store = self.make()
        window.nav["Notifications"].click()
        window.nav["Chat"].click()
        store.add("WhatsApp", "Dee", "x", "y", "n")
        self.look(window)
        self.assertEqual(window.nav["Notifications"].text(), "Notifications  (1)")

    def test_a_job_in_another_process_is_seen_through_the_file(self):
        import tempfile
        from pathlib import Path

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "n.jsonl"
        window, _ = self.make(notifications.Store(path))
        notifications.Store(path).add("WhatsApp", "Eve", "x", "y", "n")  # the job
        self.look(window)
        self.assertEqual(window.nav["Notifications"].text(), "Notifications  (1)")

    def test_mark_all_delete_selected_and_delete_the_seen_ones(self):
        window, store = self.make()
        for chat in ("A", "B", "C"):
            store.add("WhatsApp", chat, "x", "y", "n")
        window.nav["Notifications"].click()
        window.mark_notifications_read()
        self.assertEqual(store.unread(), 0)
        window.notification_table.selectRow(0)  # C
        window.delete_notifications(confirm=lambda text: False)
        self.assertEqual(len(store.all()), 3)  # asked, and you said no
        window.delete_notifications(confirm=lambda text: True)
        self.assertEqual([e["chat"] for e in store.all()], ["B", "A"])
        window.clear_seen_notifications(confirm=lambda text: True)
        self.assertEqual(store.all(), [])
        self.assertEqual(window.notification_table.rowCount(), 0)


@unittest.skipIf(gui is None, "PySide6 is not installed")
class RailIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_every_page_has_a_drawing_that_is_not_empty(self):
        for name in gui.PAGES:
            with self.subTest(name):
                image = gui.gui_icons.pixmap(name, "#ffffff").toImage()
                drawn = sum(image.pixelColor(x, y).alpha() > 0 for x in range(image.width()) for y in range(image.height()))
                self.assertGreater(drawn, 30)  # some lines, not an empty square
                self.assertFalse(gui.gui_icons.icon(name, dim="#555555", bright="#ffffff").isNull())

    def test_the_rail_buttons_show_them(self):
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=FakeVoice(),
                                speaker=FakeSpeaker())  # fmt: skip
        self.addCleanup(window.deleteLater)
        for name in gui.PAGES:
            self.assertFalse(window.nav[name].icon().isNull(), name)


@unittest.skipIf(gui is None, "PySide6 is not installed")
class HomePageTests(unittest.TestCase):
    """The Home page and the status orb (Dawid 2026-10-23: Teto-themed, with a Home page and a status orb)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, store=None, images=None):
        runner = FakeRunner()
        with mock.patch.object(gui.gui_core, "theme_images", return_value=images or {}):
            window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=runner, voice=FakeVoice(),
                                    play=lambda: None, speaker=FakeSpeaker(),
                                    notification_store=store or notifications.Store(None))  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window, runner

    def test_the_window_opens_on_home(self):
        window, _ = self.make()
        self.assertEqual(gui.PAGES[0], "Home")
        self.assertEqual(window.pages.currentIndex(), 0)
        self.assertTrue(window.nav["Home"].isChecked())
        self.assertEqual(window.orb.state, "idle")
        self.assertEqual(window.orb_text.text(), "Idle")
        self.assertTrue(window.home.hello.text().endswith(("Dawid", "Dawid?")))

    def test_the_orb_follows_what_she_does(self):
        window, runner = self.make()
        window.home.voice_button.click()  # Start listening on Home = the Voice button
        self.assertTrue(window.voice_button.isChecked())
        self.assertEqual(window.voice.started, 1)
        window.on_voice({"event": "ready", "device": "mic"})
        self.assertEqual(window.orb.state, "ready")
        self.assertEqual(window.home.voice_button.text(), "Stop listening")
        window.on_voice({"event": "wake"})
        self.assertEqual(window.orb.state, "listening")
        self.assertEqual(window.home.cards["Voice"].value.text(), "Listening")
        window.on_voice({"event": "command", "text": "hello"})
        self.assertEqual(window.orb.state, "ready")  # (the fake engine never says it is busy)
        window.on_event("state", {"busy": True, "persona": "teto", "status": None})
        self.assertEqual(window.orb.state, "thinking")
        window.on_event("state", {"busy": False, "persona": "teto", "status": "gemma"})
        self.assertEqual(window.orb.state, "ready")
        self.assertEqual(window.home.cards["Brain"].value.text(), "gemma")
        runner.live.add("chat")
        window._job_running("chat", True)
        self.assertEqual(window.orb.state, "working")
        self.assertEqual(window.home.cards["Jobs"].value.text(), "1")
        runner.live.clear()
        window._job_running("chat", False)
        window.toggle_voice(False)
        self.assertEqual(window.orb.state, "idle")

    def test_unread_notifications_turn_the_orb_red(self):
        store = notifications.Store(None)
        window, _ = self.make(store)
        store.add("Instagram", "Anna", "tell Dawid hi", "Sure, I'll tell him", "Anna says hi")
        window.refresh_notifications()
        self.assertEqual(window.orb.state, "alert")
        self.assertEqual(window.home.cards["Notifications"].value.text(), "1")
        self.assertEqual(window.home.cards["Notifications"].property("tone"), "alert")

    def test_talking_shows_on_the_orb(self):
        window, _ = self.make()
        window.say_aloud("hello")
        self.assertEqual(window.orb.state, "speaking")
        window._stop_speech()
        self.assertEqual(window.orb.state, "idle")

    def test_the_cards_open_their_pages(self):
        window, _ = self.make()
        for card, page in (("Jobs", "Jobs"), ("Notifications", "Notifications"), ("Brain", "Models"), ("Voice", "Chat")):
            with self.subTest(card):
                window.show_page("Home")
                window.home.cards[card].clicked.emit()
                self.assertEqual(gui.PAGES[window.pages.currentIndex()], page)
        window.show_page("Home")
        window.home.chat_button.click()
        self.assertEqual(gui.PAGES[window.pages.currentIndex()], "Chat")

    def test_the_latest_chat_lines_show_on_home(self):
        window, _ = self.make()
        self.assertIn("Nothing yet", window.home.recent.text())
        window.on_event("lines", ["Teto > hey there :)"])
        window.on_event("notice", "(loading miku...)")
        self.assertIn("Teto > hey there :)", window.home.recent.text())
        self.assertNotIn("loading miku", window.home.recent.text())

    def test_her_pictures_and_the_fallback_heart(self):
        import tempfile
        from pathlib import Path

        from PySide6.QtGui import QColor, QPixmap

        with tempfile.TemporaryDirectory() as folder:
            framed = QPixmap(64, 64)
            framed.fill(QColor("#3cc4ec"))
            framed.save(str(Path(folder) / "thinking.png"))
            sticker = QPixmap(64, 64)
            sticker.fill(QColor(0, 0, 0, 0))
            sticker.save(str(Path(folder) / "idle.png"))
            window, _ = self.make(images=gui.gui_core.theme_images(folder))
            self.assertTrue(window.home.mascot.has_picture())
            self.assertTrue(window.home.mascot._sticker)  # see-through corners: drawn as a sticker
            window.on_event("state", {"busy": True, "persona": "teto", "status": None})
            self.assertEqual(Path(window.home.mascot.path).name, "thinking.png")
            self.assertFalse(window.home.mascot._sticker)  # a plain picture: in a rounded frame
            self.assertFalse(window.home.mascot.grab().isNull())
            self.assertFalse(window.avatar.grab().isNull())
        empty, _ = self.make()
        self.assertFalse(empty.home.mascot.has_picture())
        self.assertFalse(empty.home.mascot.grab().isNull())  # the heart

    def test_the_card_is_dawids_frame_with_a_live_face(self):  # Dawid 2026-11-09
        home = gui.gui_home
        window, _ = self.make()
        card = window.home.mascot
        self.assertEqual((card.art("frame").width(), card.art("frame").height()), home.FRAME_SIZE)
        for name in ("open", "closed", "angry", "think", "talk1", "talk2"):
            face = card.art(f"face_{name}")
            self.assertEqual((face.width(), face.height()), home.FACE_SIZE, name)
        self.assertEqual((card.state, card.label), ("idle", "Idle"))
        self.assertEqual(card.face()[0], "closed")  # asleep while idle
        card.set_state("alert", "#ff4d5e", "Something new", "2 notifications for you")
        self.assertEqual(card.face()[0], "angry")
        card.phase = lambda: 0.0
        card.set_state("speaking", "#ff5fa2", "Talking", "reading her answer aloud")
        self.assertEqual(card.face()[0], "talk1")
        card.resize(300, 412)
        self.assertFalse(card.grab().isNull())

    def test_her_face_sits_beside_the_message_box_and_follows_her_state(self):  # Dawid 2026-11-09
        window, _ = self.make()
        face = window.chat_face
        self.assertFalse(face.isHidden())
        self.assertEqual((face.state, face.face()[0]), ("idle", "closed"))
        window.resize(1180, 760)
        window.show_page("Chat")
        window.show()
        self.app.processEvents()
        self.assertLess(face.x(), window.prompt.x())  # left of the box you write in
        self.assertEqual(face.y(), window.prompt.y())
        window.hide()
        face.phase = lambda: 1.0
        window.on_event("state", {"busy": True, "persona": "teto", "status": None})
        self.assertEqual((face.state, face.face()[0]), ("thinking", "think"))
        self.assertIsNotNone(face.face()[1])
        self.assertFalse(face.grab().isNull())

    def test_the_small_face_hides_when_the_drawings_are_missing(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            face = gui.gui_home.FaceView(100, 80, folder)
            self.addCleanup(face.deleteLater)
            self.assertTrue(face.isHidden())
            face.set_state("speaking")
            self.assertFalse(face.grab().isNull())  # nothing to draw, nothing breaks

    def test_the_frame_glitches_when_her_state_changes_and_now_and_then(self):  # his animation, 2026-11-09
        core = gui.gui_core
        card = gui.gui_home.TetoCard()
        self.addCleanup(card.deleteLater)
        now = [100.0]
        card.phase = lambda: now[0]
        card._next_glitch = 150.0
        self.assertEqual(card.frame()[0], "frame")  # calm
        card.set_state("listening", "#ff3d6a", "Listening", "say your command")
        self.assertEqual(card.frame()[0], f"frame_{core.FRAME_GLITCH[0]}")
        self.assertIsNotNone(card.frame()[1])
        now[0] += 1.5 / core.GLITCH_FPS
        self.assertEqual(card.frame()[0], f"frame_{core.FRAME_GLITCH[1]}")
        card.resize(300, 414)
        self.assertFalse(card.grab().isNull())  # with her picture and face jumping sideways
        now[0] += 1.0
        self.assertEqual(card.frame()[0], "frame")
        card.set_state("listening", "#ff3d6a", "Listening", "say your command")  # the same state: no new burst
        self.assertEqual(card.frame()[0], "frame")
        now[0] = card._next_glitch + 0.01  # ... but one comes by itself after a pause
        self.assertEqual(card.frame()[0], f"frame_{core.FRAME_GLITCH[0]}")
        self.assertGreater(card._next_glitch, now[0] + 5)

    def test_the_card_keeps_the_frames_shape_and_leaves_room_for_the_words(self):
        home = gui.gui_home
        window, _ = self.make()
        card = window.home.mascot
        size = card.card_size(1000, 400)
        self.assertEqual(size.height(), 400)
        self.assertAlmostEqual(size.width() / size.height(), home.FRAME_SIZE[0] / home.FRAME_SIZE[1], places=2)
        window.resize(1180, 760)
        window.show_page("Home")
        window.show()
        self.app.processEvents()
        self.assertLessEqual(card.width(), window.home.width() * window.home.CARD_SHARE + 1)
        self.assertGreater(card.height(), 400)
        window.hide()

    def test_without_the_drawings_the_card_still_draws(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            card = gui.gui_home.TetoCard(folder)
            self.addCleanup(card.deleteLater)
            card.resize(226, 310)
            card.set_state("speaking", "#ff5fa2", "Talking", "reading her answer aloud")
            self.assertIsNone(card.art("frame"))
            self.assertIsNone(card.face()[1])
            self.assertFalse(card.grab().isNull())  # a plain border, no face

    def test_every_orb_state_draws(self):
        orb = gui.gui_home.Orb(40)
        self.addCleanup(orb.deleteLater)
        for state, color in gui.STATE_COLORS.items():
            with self.subTest(state):
                orb.set_state(state, color)
                image = orb.grab().toImage()
                self.assertGreater(image.pixelColor(20, 20).alpha(), 0)  # the ball is in the middle


@unittest.skipIf(gui is None, "PySide6 is not installed")
class LiveButtonTests(unittest.TestCase):
    """Dry run / Live from the rail (Dawid 2026-10-23: "change into live mode button")."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, live=False):
        engine = FakeEngine()
        window = gui.MainWindow(engine, gui.Signals(), live=live, runner=FakeRunner(), voice=FakeVoice(),
                                play=lambda: None, speaker=FakeSpeaker())  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window, engine

    def test_going_live_asks_first(self):
        window, engine = self.make()
        self.assertEqual((window.mode.text(), window.windowTitle()), ("Dry run", "Teto 2.0"))
        with mock.patch.object(gui, "ask_yes_no", return_value=True) as ask:
            window.mode.click()
        ask.assert_called_once()
        self.assertTrue(window.live)
        self.assertEqual(engine.lives, [True])
        self.assertEqual(window.mode.text(), "Live")
        self.assertEqual(window.mode.property("live"), "1")
        self.assertIn("LIVE", window.windowTitle())
        self.assertIn("Live: chat requests really click", window.log_text())

    def test_saying_no_keeps_the_dry_run(self):
        window, engine = self.make()
        with mock.patch.object(gui, "ask_yes_no", return_value=False):
            window.mode.click()
        self.assertFalse(window.live)
        self.assertFalse(window.mode.isChecked())
        self.assertEqual(getattr(engine, "lives", []), [])

    def test_back_to_dry_run_never_asks(self):
        window, engine = self.make(live=True)
        self.assertEqual(window.mode.text(), "Live")
        with mock.patch.object(gui, "ask_yes_no", side_effect=AssertionError("must not ask")):
            window.mode.click()
        self.assertFalse(window.live)
        self.assertEqual(engine.lives, [False])
        self.assertEqual(window.mode.text(), "Dry run")

    def test_not_while_she_works(self):
        window, engine = self.make()
        engine.can_switch = False
        with mock.patch.object(gui, "ask_yes_no", return_value=True):
            window.mode.click()
        self.assertFalse(window.live)
        self.assertEqual(window.mode.text(), "Dry run")
        self.assertIn("still working on a request", window.log_text())


@unittest.skipIf(gui is None, "PySide6 is not installed")
class MicrophonePickerTests(unittest.TestCase):
    """The microphone picker on the Chat page and in Settings (Dawid 2026-10-23: "change input device")."""

    NAMES = ("Microphone (HD Pro Webcam C920", "Headset Microphone (Wave Link)")

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        patcher = mock.patch.object(config, "VOICE_DEVICE", "C920")  # the saves below change config
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self):
        voice = FakeVoice()
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=voice,
                                play=lambda: None, speaker=FakeSpeaker(), settings_store=settings.Store(None))  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window, voice

    def items(self, window):
        return [window.mic_box.itemText(i) for i in range(window.mic_box.count())]

    def test_before_the_list_arrives_it_shows_the_setting(self):
        window, _ = self.make()
        self.assertEqual(self.items(window), ["Windows default microphone", "C920"])
        self.assertEqual(window.mic_box.currentText(), "C920")
        window.find_microphones()  # no finder in this window: nothing runs
        self.assertTrue(window.mic_refresh.isEnabled())

    def test_the_list_fills_both_pickers_and_selects_what_the_setting_picks(self):
        window, _ = self.make()
        window.got_microphones(("ok", self.NAMES))
        self.assertEqual(self.items(window), ["Windows default microphone", *self.NAMES])
        self.assertEqual(window.mic_box.currentText(), self.NAMES[0])
        box = window.settings_page.widgets["VOICE_DEVICE"]
        self.assertEqual([box.itemText(i) for i in range(box.count())], list(self.NAMES))
        self.assertEqual(box.text(), "C920")  # the saved text stays as it is

    def test_choosing_one_saves_it_and_restarts_the_listener(self):
        window, voice = self.make()
        window.start_voice()
        window.on_voice({"event": "ready", "device": "C920"})
        window.got_microphones(("ok", self.NAMES))
        window.mic_box.setCurrentIndex(2)
        window.mic_box.activated.emit(2)
        self.assertEqual(config.VOICE_DEVICE, self.NAMES[1])
        self.assertEqual(window.settings_page.widgets["VOICE_DEVICE"].text(), self.NAMES[1])
        self.assertEqual(voice.started, 2)  # off and on again with the new microphone
        self.assertIn("--device", voice.args)
        self.assertEqual(voice.args[voice.args.index("--device") + 1], self.NAMES[1])
        self.assertIn("microphone: Headset", window.log_text())
        window.mic_box.setCurrentIndex(0)
        window.mic_box.activated.emit(0)  # the Windows default
        self.assertIsNone(config.VOICE_DEVICE)
        self.assertNotIn("--device", voice.args)

    def test_choosing_what_is_already_used_does_nothing(self):
        window, voice = self.make()
        window.got_microphones(("ok", self.NAMES))
        window.mic_box.activated.emit(1)  # the C920 the setting already picks
        self.assertEqual(config.VOICE_DEVICE, "C920")
        self.assertEqual(voice.started, 0)

    def test_a_missing_microphone_is_marked_and_a_failed_search_is_said(self):
        window, _ = self.make()
        with mock.patch.object(config, "VOICE_DEVICE", "Blue Yeti"):
            window.got_microphones(("ok", self.NAMES))
            self.assertEqual(window.mic_box.currentText(), "Blue Yeti  (not found)")
        window.got_microphones(["[error] the voice add-on is not installed yet"])
        self.assertIn("(microphones: the voice add-on is not installed yet)", window.log_text())


@unittest.skipIf(gui is None, "PySide6 is not installed")
class VoiceIdWindowTests(unittest.TestCase):
    """Voice ID (Dawid 2026-10-24: "only my voice wakes her"): the job and the listener's options."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self):
        voice = FakeVoice()
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=voice,
                                play=lambda: None, speaker=FakeSpeaker())  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window, voice

    def test_listening_pauses_while_he_records_and_comes_back_after(self):
        window, voice = self.make()
        window.start_voice()
        self.assertTrue(window.start_job("voiceid", confirm=lambda q: True))
        self.assertFalse(window.voice_button.isChecked())  # the "Hey Teto" samples are not calls
        self.assertEqual(voice.stops, 1)
        window.runner.live.discard("voiceid")
        window.on_event("job", {"id": "voiceid", "exit": 0})
        self.assertTrue(window.voice_button.isChecked())
        self.assertEqual(voice.started, 2)

    def test_with_voice_off_it_stays_off(self):
        window, voice = self.make()
        window.start_job("voiceid", confirm=lambda q: True)
        window.runner.live.discard("voiceid")
        window.on_event("job", {"id": "voiceid", "exit": 0})
        self.assertFalse(window.voice_button.isChecked())
        self.assertEqual(voice.started, 0)

    def test_the_listener_gets_voice_id_only_with_a_voice_print_and_the_model(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(gui.gui_core, "HERE", Path(folder)), \
                mock.patch.object(config, "VOICE_ID", True), mock.patch.object(config, "VOICE_ID_MIN", 0.0):
            self.assertNotIn("--voice-id", gui.voice_args())
            for name in (config.VOICE_ID_PROFILE, config.VOICE_ID_MODEL):
                (Path(folder) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(folder) / name).write_text("x")
            args = gui.voice_args()
            self.assertIn("--voice-id", args)
            self.assertIn("--speaker-model", args)
            self.assertNotIn("--voice-min", args)
            with mock.patch.object(config, "VOICE_ID_MIN", 0.5):
                args = gui.voice_args()
                self.assertEqual(args[args.index("--voice-min") + 1], "0.5")
            with mock.patch.object(config, "VOICE_ID", False):
                self.assertNotIn("--voice-id", gui.voice_args())

    def test_the_chat_says_when_voice_id_is_on(self):
        window, _ = self.make()
        window.start_voice()
        window.on_voice({"event": "ready", "device": "C920", "voice_id": True})
        self.assertIn("voice ID on: only your voice wakes her", window.log_text())


@unittest.skipIf(gui is None, "PySide6 is not installed")
class SpokenAnswerTests(unittest.TestCase):
    """Dawid 2026-10-26: "i'm tired of clicking yes, can i say yes instead?" Her "Allow Teto to ...?" box takes a yes / no."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, *, listening=True):
        voice = FakeVoice()
        engine = FakeEngine()
        window = gui.MainWindow(engine, gui.Signals(), live=False, runner=FakeRunner(), voice=voice,
                                play=lambda: None, speaker=FakeSpeaker())  # fmt: skip
        self.addCleanup(window.deleteLater)
        window.start_voice()
        window.on_voice({"event": "ready", "device": "C920", "voice_id": listening, "answers": listening})
        return window, engine, voice

    def say(self, window, *answers):
        """While the box is open (a real modal box, offscreen) the listener reports these answers, one after another."""
        for number, yes in enumerate(answers):
            QTimer.singleShot(50 + 50 * number, lambda yes=yes: window.on_voice({"event": "answer", "yes": yes}))
        QTimer.singleShot(2500, lambda: window._question is not None and window._question.done(0))  # never hang

    def test_voice_args_ask_for_spoken_answers_only_with_voice_id_and_the_setting(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(gui.gui_core, "HERE", Path(folder)), \
                mock.patch.object(config, "VOICE_ID", True), mock.patch.object(config, "VOICE_ANSWERS", True):
            self.assertNotIn("--answers", gui.voice_args())  # no voice print: nobody to tell his voice from
            for name in (config.VOICE_ID_PROFILE, config.VOICE_ID_MODEL):
                (Path(folder) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(folder) / name).write_text("x")
            self.assertIn("--answers", gui.voice_args())
            with mock.patch.object(config, "VOICE_ANSWERS", False):
                self.assertNotIn("--answers", gui.voice_args())

    def test_the_chat_says_when_answers_by_voice_work(self):
        window, _, _ = self.make()
        self.assertIn("answer her", window.log_text())
        window, _, _ = self.make(listening=False)
        self.assertNotIn("answer her", window.log_text())

    def test_saying_yes_answers_the_box(self):
        window, engine, voice = self.make()
        self.say(window, True)
        window.on_event("confirm", "click 'Save'")
        self.assertEqual(engine.bridge.answers, [True])
        self.assertEqual([w for w in voice.sent if w in ("ask", "unask")], ["ask", "unask"])
        self.assertIsNone(window._question)
        self.assertIn("you answered yes by voice", window.log_text())

    def test_saying_no_answers_the_box(self):
        window, engine, _ = self.make()
        self.say(window, False)
        window.on_event("confirm", "click 'Save'")
        self.assertEqual(engine.bridge.answers, [False])

    def test_a_yes_to_something_that_could_send_or_delete_must_be_a_click_but_a_no_works(self):
        window, engine, _ = self.make()
        self.say(window, True, False)  # the yes is refused, the no after it answers
        window.on_event("confirm", "click 'Delete all'")
        self.assertEqual(engine.bridge.answers, [False])
        self.assertIn("needs a click", window.log_text())

    def test_without_spoken_answers_the_box_is_unchanged(self):
        window, engine, voice = self.make(listening=False)
        with mock.patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
            window.on_event("confirm", "click 'Save'")
        self.assertEqual(engine.bridge.answers, [True])
        self.assertNotIn("ask", voice.sent)

    def test_a_late_answer_when_no_box_is_open_does_nothing(self):
        window, engine, _ = self.make()
        window.on_voice({"event": "answer", "yes": True})
        self.assertEqual(engine.bridge.answers, [])


def gui_engine(session):
    return FakeEngine(session=session)



class FakeKokoro:
    """Stands in for kokoro_client.KokoroClient."""

    def __init__(self, problem=None):
        self.problem = problem
        self.starts = 0
        self.stopped = 0
        self.voice = "af_heart"
        self.speed = 1.0

    def start(self):
        self.starts += 1
        return self.problem

    def stop(self):
        self.stopped += 1
        return True


class FakeChatterbox:
    """Stands in for chatterbox_client.ChatterboxClient."""

    def __init__(self, problem=None, running=False):
        self.problem = problem
        self.is_running = running
        self.starts = 0
        self.stopped = 0
        self.exaggeration = 0.7
        self.cfg = 0.3

    def start_if_room(self):
        self.starts += 1
        if self.problem is None:
            self.is_running = True
        return self.problem

    def running(self):
        return self.is_running

    def stop(self):
        self.stopped += 1
        self.is_running = False
        return True


class SwapManager(FakeManager):
    """A models.ModelManager stand-in with the before_swap hook."""

    before_swap = None


@unittest.skipIf(gui is None, "PySide6 is not installed")
class EmotionalVoiceTests(unittest.TestCase):
    """Her emotional voice (Chatterbox): started only with room, gives way to her brain, switched in Settings."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import tempfile
        from pathlib import Path

        before = {s.key: getattr(config, s.key) for s in settings.SETTINGS}  # Save changes config: put it back
        self.addCleanup(lambda: [setattr(config, key, value) for key, value in before.items()])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "settings.json"
        self.made = []

    def make(self, chatterbox=None, speaker=None, store=None, manager=None, kokoro=None):
        def make_chatterbox():
            self.made.append(FakeChatterbox())
            return self.made[-1]

        engine = FakeEngine(session=FakeSession(None, manager)) if manager is not None else FakeEngine()
        window = gui.MainWindow(engine, gui.Signals(), live=False, runner=FakeRunner(), voice=FakeVoice(),
                                play=lambda: None, speaker=speaker or FakeSpeaker(), chatterbox=chatterbox,
                                kokoro=kokoro, make_chatterbox=make_chatterbox, settings_store=store)  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window

    def test_it_starts_only_with_room_and_says_why_not(self):
        room = FakeChatterbox()
        self.make(room).start_chatterbox()
        self.assertEqual(room.starts, 1)
        window = self.make(FakeChatterbox("only 1.9 GB free on the graphics card (it needs 4.5 GB)"))
        window.start_chatterbox()
        self.assertIn("emotional voice not started: only 1.9 GB free", window.log_text())
        self.assertIn("natural voice speaks", window.log_text())

    def test_it_starts_when_the_real_voice_is_ready(self):
        chatterbox = FakeChatterbox()
        window = self.make(chatterbox)
        window.on_event("rvc", {"event": "ready", "device": "cuda:0"})
        self.assertEqual(chatterbox.starts, 1)
        window.on_event("rvc", {"event": "ready", "device": "cuda:0"})  # running already: not again
        self.assertEqual(chatterbox.starts, 1)

    def test_her_brain_gets_the_graphics_card_first(self):
        manager, chatterbox = SwapManager(), FakeChatterbox(running=True)
        window = self.make(chatterbox, manager=manager)
        self.assertEqual(manager.before_swap, window.free_graphics_for_brain)
        manager.before_swap()
        self.assertEqual(chatterbox.stopped, 1)
        manager.before_swap()  # not running any more: nothing to stop
        self.assertEqual(chatterbox.stopped, 1)

    def test_its_events_are_told_in_plain_words_and_the_expected_ones_stay_quiet(self):
        window = self.make(FakeChatterbox())
        window.on_event("chatterbox", {"event": "loading", "device": "cuda"})
        window.on_event("chatterbox", {"event": "ready", "device": "cuda", "seconds": 9})
        window.on_event("chatterbox", {"event": "idle", "minutes": 10})
        window.on_event("chatterbox", {"event": "exit", "code": 0, "tail": [], "current": True})  # idle: quiet
        window.on_event("chatterbox", {"event": "exit", "code": 4, "tail": [], "current": True})  # no room: quiet
        window.on_event("chatterbox", {"event": "exit", "code": 1, "tail": ["CUDA error"], "current": True})
        text = window.log_text()
        self.assertIn("loading her emotional voice on cuda", text)
        self.assertIn("emotional voice is ready", text)
        self.assertIn("gave its graphics memory back", text)
        self.assertIn("the emotional voice stopped, code 1: CUDA error", text)
        self.assertEqual(text.count("emotional voice stopped"), 1)

    def test_an_emotional_fallback_does_not_fill_the_log(self):
        window = self.make(FakeChatterbox())
        before = window.log_text()
        window.on_event("lines", ["Teto > Hello"])
        window.on_event("speech", {"event": "fallback", "voice": "emotional", "message": "only 2.0 GB free"})
        self.assertNotIn("only 2.0 GB free", window.log_text()[len(before):])

    def test_emotion_and_pace_reach_the_running_client_at_once(self):
        chatterbox = FakeChatterbox()
        window = self.make(chatterbox, FakeSpeaker(), settings.Store(self.path))
        page = window.settings_page
        page.widgets["CHATTERBOX_EXAGGERATION"].setValue(1.0)
        page.widgets["CHATTERBOX_CFG"].setValue(0.5)
        page.save()
        self.assertEqual((chatterbox.exaggeration, chatterbox.cfg), (1.0, 0.5))
        self.assertEqual(chatterbox.stopped, 0)

    def test_switching_it_off_and_on(self):
        chatterbox, speaker = FakeChatterbox(), gui.speech.Speaker(lambda *a: None, popen=None)
        kokoro = FakeKokoro()
        window = self.make(chatterbox, speaker, settings.Store(self.path), kokoro=kokoro)
        window.settings_page.widgets["SPEAK_CHATTERBOX"].setChecked(False)
        window.settings_page.save()
        self.assertEqual(chatterbox.stopped, 1)
        self.assertIsNone(window.chatterbox)
        self.assertIn("emotional voice is off", window.log_text())
        self.assertEqual(speaker.sources, [kokoro])
        window.settings_page.widgets["SPEAK_CHATTERBOX"].setChecked(True)
        window.settings_page.save()
        self.assertEqual(speaker.sources, [self.made[0], kokoro])  # the emotional voice first again
        self.assertEqual(self.made[0].starts, 1)

    def test_closing_the_window_stops_it(self):
        chatterbox = FakeChatterbox(running=True)
        self.make(chatterbox).close()
        self.assertEqual(chatterbox.stopped, 1)

    def test_the_config_builds_a_client_or_nothing(self):
        client = gui.build_chatterbox(lambda kind, event: None)
        self.assertIsInstance(client, gui.chatterbox_client.ChatterboxClient)
        self.assertEqual((client.exaggeration, client.cfg), (config.CHATTERBOX_EXAGGERATION, config.CHATTERBOX_CFG))
        config.SPEAK_CHATTERBOX = False
        self.assertIsNone(gui.build_chatterbox(lambda *a: None))


@unittest.skipIf(gui is None, "PySide6 is not installed")
class NaturalVoiceTests(unittest.TestCase):
    """Her natural speaking voice (Kokoro): loaded in the background, reported in the log, switched in Settings."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import tempfile
        from pathlib import Path

        before = {s.key: getattr(config, s.key) for s in settings.SETTINGS}  # Save changes config: put it back
        self.addCleanup(lambda: [setattr(config, key, value) for key, value in before.items()])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "settings.json"
        self.made = []

    def make(self, kokoro=None, speaker=None, store=None):
        def make_kokoro():
            self.made.append(FakeKokoro())
            return self.made[-1]

        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=FakeVoice(),
                                play=lambda: None, speaker=speaker or FakeSpeaker(), kokoro=kokoro,
                                make_kokoro=make_kokoro, settings_store=store)  # fmt: skip
        self.addCleanup(window.deleteLater)
        return window

    def test_without_it_starting_does_nothing(self):
        window = self.make()
        before = window.log_text()
        window.start_kokoro()
        self.assertEqual(window.log_text(), before)

    def test_it_is_started_in_the_background(self):
        kokoro = FakeKokoro()
        self.make(kokoro).start_kokoro()
        self.assertEqual(kokoro.starts, 1)

    def test_a_start_problem_is_shown_and_the_windows_voice_stays(self):
        window = self.make(FakeKokoro("the natural voice is not installed yet: run  python setup_kokoro.py  once"))
        window.start_kokoro()
        self.assertIn("setup_kokoro.py", window.log_text())
        self.assertIn("Windows voice", window.log_text())

    def test_its_events_are_told_in_plain_words(self):
        window = self.make(FakeKokoro())
        window.on_event("kokoro", {"event": "loading"})
        window.on_event("kokoro", {"event": "ready", "voices": 54})
        window.on_event("kokoro", {"event": "error", "message": "model broken"})
        window.on_event("kokoro", {"event": "exit", "code": 1, "tail": ["boom"], "current": True})
        window.on_event("kokoro", {"event": "exit", "code": 0, "tail": [], "current": False})  # an old worker: silent
        text = window.log_text()
        self.assertIn("loading her natural voice", text)
        self.assertIn("natural voice is ready", text)
        self.assertIn("natural voice problem: model broken", text)
        self.assertIn("the natural voice stopped, code 1: boom", text)
        self.assertEqual(text.count("stopped"), 1)

    def test_a_natural_fallback_has_its_own_words_and_does_not_end_the_speech(self):
        window = self.make(FakeKokoro())
        voice = window.voice
        window.on_event("lines", ["Teto > Hello"])
        window.on_event("speech", {"event": "fallback", "voice": "natural", "message": "still loading"})
        self.assertIn("natural voice is not ready: still loading", window.log_text())
        self.assertEqual(voice.sent, ["mute"])
        window.on_event("speech", {"event": "done"})
        self.assertEqual(voice.sent, ["mute", "unmute"])

    def test_closing_the_window_stops_the_worker(self):
        kokoro = FakeKokoro()
        self.make(kokoro).close()
        self.assertEqual(kokoro.stopped, 1)

    def test_the_default_speaker_gets_the_source(self):
        kokoro = FakeKokoro()
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner(), voice=FakeVoice(),
                                kokoro=kokoro)  # fmt: skip
        self.addCleanup(window.deleteLater)
        self.assertIs(window.speaker.source, kokoro)

    def test_the_config_builds_a_client_or_nothing(self):
        client = gui.build_kokoro(lambda kind, event: None)
        self.assertIsInstance(client, gui.kokoro_client.KokoroClient)
        self.assertEqual((client.voice, client.speed), (config.KOKORO_VOICE, config.KOKORO_SPEED))
        config.SPEAK_KOKORO = False
        self.assertIsNone(gui.build_kokoro(lambda *a: None))

    def test_a_new_voice_and_speed_reach_the_running_client_at_once(self):
        kokoro, speaker = FakeKokoro(), FakeSpeaker()
        window = self.make(kokoro, speaker, settings.Store(self.path))
        page = window.settings_page
        page.widgets["KOKORO_VOICE"].setCurrentIndex(page.widgets["KOKORO_VOICE"].findData("af_bella"))
        page.widgets["KOKORO_SPEED"].setValue(1.2)
        page.save()
        self.assertEqual((kokoro.voice, kokoro.speed), ("af_bella", 1.2))
        self.assertEqual(kokoro.stopped, 0)  # no reload for these
        self.assertEqual(self.made, [])

    def test_switching_it_off_stops_it_and_the_speaker_forgets_it(self):
        kokoro, speaker = FakeKokoro(), FakeSpeaker()
        speaker.source = kokoro
        window = self.make(kokoro, speaker, settings.Store(self.path))
        window.settings_page.widgets["SPEAK_KOKORO"].setChecked(False)
        window.settings_page.save()
        self.assertEqual(kokoro.stopped, 1)
        self.assertIsNone(window.kokoro)
        self.assertIsNone(speaker.source)
        self.assertIn("natural voice is off", window.log_text())

    def test_switching_it_on_makes_a_new_client_and_starts_it(self):
        config.SPEAK_KOKORO = False  # it was off ...
        speaker = FakeSpeaker()
        speaker.source = None  # (the real Speaker has this attribute from the start)
        window = self.make(None, speaker, settings.Store(self.path))
        window.settings_page.widgets["SPEAK_KOKORO"].setChecked(True)
        window.settings_page.save()  # ... and is switched on
        self.assertEqual(len(self.made), 1)
        self.assertIs(window.kokoro, self.made[0])
        self.assertIs(speaker.source, self.made[0])
        self.assertEqual(self.made[0].starts, 1)  # Speak is on, so it loads at once
