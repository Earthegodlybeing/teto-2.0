"""test_gui.py - widget smoke tests with a fake engine. Skipped if PySide6 is missing.

Run with:  python -m unittest -v
"""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no real window needed

try:
    from PySide6.QtWidgets import QApplication, QMessageBox

    import gui
except ImportError:  # PySide6 not installed
    gui = None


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

    def stop(self):
        self.stopped += 1


@unittest.skipIf(gui is None, "PySide6 is not installed")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, accept=True, live=False, session=None):
        engine = FakeEngine(accept, session)
        window = gui.MainWindow(engine, gui.Signals(), live=live, runner=FakeRunner())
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

    def test_chat_model_buttons_are_default_teto_miku_neru_and_default_starts_checked(self):
        window, _ = self.make()
        self.assertEqual(list(window.mode_buttons), ["default", "teto", "miku", "neru"])
        self.assertTrue(window.mode_buttons["default"].isChecked())

    def test_chat_model_button_sends_the_mode_command(self):
        window, engine = self.make()
        for mode in ("miku", "teto", "default"):
            window.mode_buttons[mode].click()
        self.assertEqual(engine.submitted, ["/mode miku", "/mode teto", "/mode default"])

    def test_a_busy_engine_refuses_the_switch_and_the_old_button_stays_checked(self):
        window, _ = self.make(accept=False)
        window.mode_buttons["miku"].click()
        self.assertIn("wait for the current request", self.text(window))
        self.assertTrue(window.mode_buttons["default"].isChecked())
        self.assertFalse(window.mode_buttons["miku"].isChecked())

    def test_the_state_picks_the_checked_button_and_says_who_answers(self):
        window, _ = self.make()
        window.on_event("state", {"busy": False, "persona": "miku", "mode": "miku", "status": None})
        self.assertTrue(window.mode_buttons["miku"].isChecked())
        self.assertIn("Miku only", window.voice_about.text())
        window.on_event("state", {"busy": False, "persona": "miku", "mode": "default", "status": None})
        self.assertTrue(window.mode_buttons["default"].isChecked())
        self.assertIn("Miku now", window.voice_about.text())

    def test_the_chat_model_buttons_are_locked_while_a_request_runs(self):
        window, _ = self.make()
        window.on_event("state", {"busy": True, "persona": "teto", "mode": "default", "status": None})
        self.assertFalse(any(button.isEnabled() for button in window.mode_buttons.values()))
        window.on_event("state", {"busy": False, "persona": "teto", "mode": "default", "status": None})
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
        window = gui.MainWindow(FakeEngine(), gui.Signals(), live=False, runner=FakeRunner())
        self.addCleanup(window.deleteLater)
        return window

    def test_every_job_has_a_view_and_a_list_entry(self):
        window = self.make()
        self.assertEqual(set(window.job_views), {job.id for job in gui.gui_core.JOBS})
        window.select_job("code")
        self.assertIs(window.job_stack.currentWidget(), window.job_views["code"].page)

    def test_start_asks_first_and_no_means_nothing_starts(self):
        window = self.make()
        asked = []
        self.assertFalse(window.start_job("whatsapp", confirm=lambda q: asked.append(q) or False))
        self.assertIn("by herself", asked[0])
        self.assertEqual(window.runner.started, [])

    def test_start_passes_the_options_and_marks_it_running(self):
        window = self.make()
        view = window.job_views["whatsapp"]
        view.inputs["ask"].setChecked(True)
        view.inputs["minutes"].setValue(30)
        self.assertTrue(window.start_job("whatsapp", confirm=lambda q: True))
        self.assertEqual(window.runner.started, [("whatsapp", ["--ask", "--minutes", "30"])])
        self.assertFalse(view.start_button.isEnabled())
        self.assertTrue(view.stop_button.isEnabled())
        self.assertIn("1 running", window.nav["Jobs"].text())
        self.assertIn("run_whatsapp.py --ask --minutes 30", view.console.toPlainText())

    def test_a_second_browser_job_is_refused(self):
        window = self.make()
        window.start_job("whatsapp", confirm=lambda q: True)
        self.assertFalse(window.start_job("code", confirm=lambda q: True))
        self.assertIn("Stop \"WhatsApp chat\" first", window.job_views["code"].console.toPlainText())
        self.assertTrue(window.start_job("checks"))  # no browser, no question

    def test_output_answers_and_the_end_of_a_job(self):
        window = self.make()
        window.start_job("whatsapp", confirm=lambda q: True)
        window.on_event("job", {"id": "whatsapp", "text": "Send? [y]es / [n]o: "})
        window.job_views["whatsapp"].answer_buttons["y"].click()
        self.assertEqual(window.runner.answers, [("whatsapp", "y")])
        window.runner.live.discard("whatsapp")
        window.on_event("job", {"id": "whatsapp", "exit": 0})
        view = window.job_views["whatsapp"]
        self.assertIn("Send? [y]es / [n]o: y", view.console.toPlainText())
        self.assertEqual(view.state.text(), "Finished")
        self.assertTrue(view.start_button.isEnabled())
        self.assertEqual(window.nav["Jobs"].text(), "Jobs")

    def test_stop_everything_ends_the_jobs_too(self):
        window = self.make()
        window.start_job("checks")
        window.stop_button.click()
        self.assertEqual(window.runner.stopped, ["checks"])
        window.on_event("job", {"id": "checks", "exit": 1})
        self.assertEqual(window.job_views["checks"].state.text(), "Stopped by you")
        self.assertIn("stopped the jobs: Tests and lint", window.log_text())


@unittest.skipIf(gui is None, "PySide6 is not installed")
class MemoryAndModelsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, memory=None, manager=None):
        window = gui.MainWindow(FakeEngine(session=FakeSession(memory, manager)), gui.Signals(), live=False,
                                runner=FakeRunner())  # fmt: skip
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


if __name__ == "__main__":
    unittest.main()
