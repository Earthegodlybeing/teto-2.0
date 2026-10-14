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


class FakeEngine:
    def __init__(self, accept=True):
        self.accept = accept
        self.submitted = []
        self.stopped = 0
        self.bridge = FakeBridge()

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

    def make(self, accept=True, live=False):
        engine = FakeEngine(accept)
        window = gui.MainWindow(engine, gui.Signals(), live=live)
        self.addCleanup(window.deleteLater)
        return window, engine

    def text(self, window):
        return window.transcript.toPlainText()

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
        self.assertIn("loading miku", shown)

    def test_busy_state_disables_input_and_idle_state_restores_it(self):
        window, _ = self.make()
        window.on_event("state", {"busy": True, "persona": "teto", "status": None})
        self.assertFalse(window.prompt.isEnabled())
        self.assertFalse(window.send_button.isEnabled())
        self.assertEqual(window.busy.text(), "working...")
        window.on_event("state", {"busy": False, "persona": "miku", "status": "miku"})
        self.assertTrue(window.prompt.isEnabled())
        self.assertTrue(window.persona_buttons["miku"].isChecked())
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

    def test_persona_button_sends_the_slash_command(self):
        window, engine = self.make()
        window.switch_persona("neru")
        self.assertEqual(engine.submitted, ["/neru"])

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
        self.assertEqual(window.mode.text(), "LIVE")
        window.stop_button.click()
        self.assertEqual(engine.stopped, 1)
        self.assertEqual(self.make(live=False)[0].mode.text(), "DRY RUN")


if __name__ == "__main__":
    unittest.main()
