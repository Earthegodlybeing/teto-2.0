"""gui_voice.py - voice: "hey Teto", the microphone picker and her "Allow Teto to ...?" box.
The window's methods for it, moved out of gui.py (2026-10-26); MainWindow inherits them as VoiceMixin."""
from PySide6.QtWidgets import QApplication, QMessageBox

import config
import gui_core
import voice_core
from gui_common import _button_value, ask_yes_no


def voice_args():
    """Command-line options for voice_worker.py, from config.py."""
    args = ["--model", config.VOICE_MODEL, "--language", config.VOICE_LANGUAGE, "--wait", str(config.VOICE_WAIT),
            "--control"]  # --control: the window can mute the microphone while Teto talks
    if config.VOICE_DEVICE is not None:
        args += ["--device", str(config.VOICE_DEVICE)]
    if not config.VOICE_NEEDS_HEY:
        args.append("--no-hey")
    if config.VOICE_ENGLISH_ONLY:
        args.append("--english-only")  # Vietnamese talk never wakes her
    profile, model = gui_core.HERE / config.VOICE_ID_PROFILE, gui_core.HERE / config.VOICE_ID_MODEL
    if config.VOICE_ID and profile.is_file() and model.is_file():  # only Dawid's voice wakes her (voice ID)
        args += ["--voice-id", str(profile), "--speaker-model", str(model)]
        if config.VOICE_ID_MIN:
            args += ["--voice-min", str(config.VOICE_ID_MIN)]
        if config.VOICE_ANSWERS:  # a lone yes / no in his voice answers her question box
            args.append("--answers")
    args += ["--gate-log", str(gui_core.HERE / "logs" / "voice_gate.log")]  # what was heard as a call or dropped
    return args


def play_wake_sound():
    """The answer to "hey Teto": sounds/teto.wav if there is one, else a generated chime. Never raises."""
    try:
        path = voice_core.wake_sound(gui_core.HERE)
        import winsound

        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
    except (ImportError, OSError, RuntimeError):
        QApplication.beep()


class VoiceMixin:
    """Voice: "hey Teto", the microphone picker and her "Allow Teto to ...?" box (the methods of MainWindow that belong to it)."""

    # -- voice: "hey Teto" --------------------------------------------------------------------------------
    READY_TEXT = 'say: "hey Teto"'

    def start_voice(self):
        """Switch the microphone on as if the Voice button was pressed (the window does this at start)."""
        self.voice_button.setChecked(True)
        self.toggle_voice(True)

    def toggle_voice(self, checked):
        if not checked:
            self.voice.stop()
            self._voice_off()
            self.add_line("(voice listening is off)", "note")
            return
        set_args = getattr(self.voice, "set_args", None)
        if set_args is not None:
            set_args(voice_args())  # the Settings page may have changed them since the window opened
        problem = self.voice.start()
        if problem:
            self._voice_off()
            self.add_line(f"(voice: {problem})", "note")
            return
        self.voice_button.setText("Voice: starting...")
        self.voice_state.setText("starting the listener...")
        self.refresh_mood()

    def _voice_off(self):
        self.voice_button.setChecked(False)
        self.voice_button.setText("Voice: off")
        self.not_me_button.setEnabled(False)
        self.voice_state.setText("")
        self._hearing = False
        self._voice_answers = False
        self.refresh_mood()

    def on_voice(self, event):
        """What the listener process reports (voice_core events). The microphone's raw words never get here."""
        self._on_voice(event)
        hearing = event.get("event") in ("wake", "listening") and self.voice_button.isChecked()
        if hearing != self._hearing or event.get("event") in ("ready", "command"):
            self._hearing = hearing
            self.refresh_mood()

    def _on_voice(self, event):
        kind = event.get("event")
        if kind == "exit":
            if event.get("current", True) and self.voice_button.isChecked():
                tail = " | ".join(event.get("tail") or [])
                self._voice_off()
                self.add_line(f"[error] the voice listener stopped (code {event.get('code')}): {tail or 'no message'}")
            return
        if not self.voice_button.isChecked():
            return  # a late event from a listener that was switched off
        if kind == "loading":
            self.voice_state.setText("loading the speech model (the first time it downloads)...")
        elif kind == "ready":
            self.voice_button.setText("Voice: on")
            self.voice_state.setText(self.READY_TEXT)
            self.add_line(f"(voice on - microphone: {event.get('device', '?')}. Say \"hey Teto\", then a command; "
                          "\"stop\" ends what she is doing.)", "note")  # fmt: skip
            self.not_me_button.setEnabled(bool(event.get("voice_id")))
            if event.get("voice_id"):
                self.add_line('(voice ID on: only your voice wakes her; someone else got through? press "Not my '
                              'voice")', "note")  # fmt: skip
            self._voice_answers = bool(event.get("answers"))
            if self._voice_answers:
                self.add_line('(you can answer her "Allow Teto to ...?" box by saying yes or no)', "note")
        elif kind == "thinking":
            self.voice_state.setText("understanding...")
        elif kind == "wake":
            self.play()
            self.voice_state.setText("Teto is listening...")
        elif kind == "listening":
            self.voice_state.setText(f"Teto is listening ({event.get('seconds', 0):.0f} s)...")
        elif kind == "command":
            self.voice_state.setText(self.READY_TEXT)
            self.voice_command(str(event.get("text", "")).strip())
        elif kind == "timeout":
            self.voice_state.setText(self.READY_TEXT)
            self.add_line('(voice: I heard "hey Teto" but no command after it)', "note")
        elif kind == "ignored":
            self.voice_state.setText(self.READY_TEXT)
        elif kind == "answer":
            self.voice_answer(bool(event.get("yes")))
        elif kind == "not_me":
            self.not_me_done(event)
        elif kind == "error":
            self._voice_off()
            self.add_line(f"[error] voice: {event.get('message', 'unknown problem')}")

    # -- "Not my voice" (Dawid 2026-11-07: "sometimes my family still trigger the voice cmd") ------------------
    NOT_ME_QUESTION = ("Did someone else just wake Teto?\n\nShe stops what she is doing, and the voice of the calls "
                       "that got through in the last 2 minutes is marked as NOT you: that voice is refused from now "
                       "on.\n\nOnly press Yes if it really was not you (if it was you, your own calls would be "
                       "refused; teaching her your voice again on the Jobs page clears the list).")  # fmt: skip

    def not_my_voice(self, *_, confirm=None):
        """The button: stop her and tell the listener to store the last calls' voice as "not me"."""
        confirm = confirm or (lambda text: ask_yes_no(self, "Not my voice", text))
        if not (self.voice_button.isChecked() and self.not_me_button.isEnabled()):
            self.add_line("(Not my voice works while she listens with voice ID on)", "note")
            return False
        if not confirm(self.NOT_ME_QUESTION):
            return False
        self.engine.stop()  # whatever that voice asked for
        self._stop_speech()
        if not self.voice.send("notme"):
            self.add_line("(the listener is not running, so nothing was marked)", "note")
            return False
        return True

    def not_me_done(self, event):
        if event.get("error"):
            self.add_line(f"(Not my voice: nothing was marked: {event['error']})", "note")
        elif not event.get("stored"):
            self.add_line("(Not my voice: no voice call got through in the last 2 minutes, so nothing was marked)",
                          "note")  # fmt: skip
        else:
            self.add_line(f"(learned: that voice is not you - {event['stored']} call(s) stored, {event.get('kept', 0)} "
                          "\"not me\" voices in all; Teto refuses voices like it from now on)", "note")  # fmt: skip

    def restart_voice(self):
        """Voice off and on again, with the settings in config now (a new microphone, a new speech model)."""
        self.voice.stop()
        self._hearing = False
        self.voice_button.setChecked(True)
        self.toggle_voice(True)

    # -- the microphone picker (Chat page; the Settings page has the same list) ----------------------------------
    def find_microphones(self, *_):
        """Ask the voice venv which microphones there are (in the background: it takes a second or two)."""
        if self._list_microphones is None:
            return
        self.mic_refresh.setEnabled(False)
        self.mic_refresh.setText("Looking...")
        finder = self._list_microphones
        gui_core.in_background(lambda: ("ok", finder()), self.signals.event.emit, "mics")

    def got_microphones(self, payload):
        self.mic_refresh.setEnabled(True)
        self.mic_refresh.setText("Find mics")
        if isinstance(payload, tuple) and payload[:1] == ("ok",):
            self.microphones = list(payload[1])
            self.fill_mic_box()
            self.settings_page.set_microphones(self.microphones)
            return
        problem = str(payload[0] if payload else "unknown problem").removeprefix("[error] ")
        self.add_line(f"(microphones: {problem})", "note")

    def fill_mic_box(self):
        """The picker: Windows default, every microphone found, and the saved one (marked when it is not found)."""
        wanted = config.VOICE_DEVICE
        chosen = gui_core.match_microphone(self.microphones, wanted)
        box = self.mic_box
        box.blockSignals(True)
        try:
            box.clear()
            box.addItem("Windows default microphone", "")
            for name in self.microphones:
                box.addItem(name, name)
            if wanted and chosen is None:
                chosen = str(wanted)
                box.addItem(f"{wanted}  (not found)" if self.microphones else chosen, chosen)
            box.setCurrentIndex(max(0, box.findData(chosen or "")))
        finally:
            box.blockSignals(False)

    def choose_microphone(self, index):
        value = self.mic_box.itemData(index) or ""
        current = config.VOICE_DEVICE or ""
        if value == current or (value and gui_core.match_microphone([value], current) == value):
            return  # what the setting picks already
        if not self.settings_page.save_one("VOICE_DEVICE", value):
            self.add_line(f"(the microphone was not saved: {self.settings_page.status.text()})", "note")
            self.fill_mic_box()
            return
        self.add_line(f"(microphone: {value or 'the Windows default'})", "note")

    def voice_command(self, text):
        if not text:
            return
        if voice_core.is_stop(text):  # no model needed: end whatever she is doing (the microphone stays on)
            self.add_line(f"You (voice) > {text}", "you")
            self._stop_actions()
            return
        if not self.engine.submit(text):
            self.add_line(f'(voice: still working on the last request, so I did not take "{text}")', "note")
            return
        self.add_line(f"You (voice) > {text}", "you")

    def ask(self, description):
        # Plain text: element names come from web pages, so a page could otherwise style the question.
        listening = self._voice_answers and self.voice_button.isChecked()
        risky = listening and voice_core.risky_for_voice(description)
        hint = ""
        if listening:
            hint = ('\n\n(Say "no" to refuse. A yes to this one needs a click: it could send, delete or spend.)'
                    if risky else '\n\n(or say "yes" / "no")')  # fmt: skip
            self.voice.send("ask")
        self._yes_needs_click = risky
        try:
            answer = ask_yes_no(self, "Teto asks", f"Allow Teto to {description}?{hint}", register=self._set_question)
        finally:
            if listening:
                self.voice.send("unask")
            self._yes_needs_click = False
        self.engine.bridge.answer(answer)

    def _set_question(self, box):
        self._question = box

    def voice_answer(self, yes):
        """A spoken yes / no (voice ID checked by the listener) while her question box is open."""
        box = self._question
        if box is None:
            return  # nothing is being asked: a late answer
        if yes and self._yes_needs_click:
            self.add_line("(you said yes, but that one needs a click: it could send, delete or spend)", "note")
            return
        self.add_line(f"(you answered {'yes' if yes else 'no'} by voice)", "note")
        button = QMessageBox.StandardButton.Yes if yes else QMessageBox.StandardButton.No
        box.done(_button_value(button))
