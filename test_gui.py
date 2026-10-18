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
        self._running = False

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
