"""gui_speech.py - Teto talks: the Speak button, her three voices (RVC, Kokoro, Chatterbox) and their restarts.
The window's methods for it, moved out of gui.py (2026-10-26); MainWindow inherits them as SpeechMixin."""
import config
import gui_settings
import speech


class SpeechMixin:
    """Teto talks: the Speak button, her three voices (RVC, Kokoro, Chatterbox) and their restarts (the methods of MainWindow that belong to it)."""

    # -- Teto talks ---------------------------------------------------------------------------------------
    def toggle_speak(self, checked):
        self.speak_button.setText("Speak: on" if checked else "Speak: off")
        if not checked:
            self._stop_speech()

    def speak_lines(self, lines):
        """Read the chat answers among `lines` aloud (the microphone is muted meanwhile)."""
        if not self.speak_button.isChecked():
            return
        bodies = [body for body in map(speech.chat_body, lines) if body]
        if bodies:
            self.say_aloud("\n".join(bodies))

    def say_aloud(self, text):
        """Say text with the microphone muted meanwhile (it comes back when she is done, see on_speech)."""
        self.voice.send("mute")  # before the first word, so she never hears herself
        self._speaking = True  # set first: a start failure is reported at once and must find it set
        if not self.speaker.say(text) and self._speaking:
            self._speaking = False  # nothing to say after cleaning (all smileys, say): listen again
            self.voice.send("unmute")
        self.refresh_mood()

    def _stop_speech(self):
        """End the talking (if any) and give the microphone back."""
        was = self.speaker.stop() or self._speaking
        self._speaking = False
        if was:
            self.voice.send("unmute")
        self.refresh_mood()

    def start_rvc(self):
        """Load her real voice in the background (about half a minute); until then she uses the plain voice."""
        if self.rvc is None:
            return
        problem = self.rvc.start()
        if problem:
            self.add_line(f"({problem}; she keeps the plain voice)", "note")

    def on_rvc(self, event):
        """What the real-voice worker reports (rvc_client.RvcClient events)."""
        kind = event.get("event")
        if kind == "loading":
            self.add_line("(loading Teto's real voice, about half a minute; the plain voice speaks until then)", "note")
        elif kind == "ready":
            self.add_line(f"(Teto's real voice is ready, on {event.get('device', '?')})", "note")
            if self.chatterbox is not None and not self.chatterbox.running() and self.speak_button.isChecked():
                self.start_chatterbox()  # after RVC took its share of the graphics card, if there is room left
        elif kind == "note":
            self.add_line(f"({event.get('message', '')})", "note")
        elif kind == "error":
            self.add_line(f"(real voice problem: {event.get('message', 'unknown')}; she keeps the plain voice)", "note")
        elif kind == "exit" and event.get("current"):
            tail = event.get("tail") or []
            self.add_line(f"(the real voice stopped, code {event.get('code')}"
                          f"{': ' + tail[-1] if tail else ''}; plain voice until it is back)", "note")  # fmt: skip

    def start_kokoro(self):
        """Load the natural voice in the background (a few seconds); until then the Windows voice speaks the words."""
        if self.kokoro is None:
            return
        problem = self.kokoro.start()
        if problem:
            self.add_line(f"({problem}; the Windows voice speaks the words)", "note")

    def start_chatterbox(self):
        """Load the emotional voice in the background when the graphics card has room; else say why (Kokoro speaks)."""
        if self.chatterbox is None:
            return
        problem = self.chatterbox.start_if_room()
        if problem:
            self.add_line(f"(emotional voice not started: {problem}; her natural voice speaks)", "note")

    def free_graphics_for_brain(self):
        """Before LM Studio loads a model: stop the emotional voice so the model gets the graphics memory (it starts
        again by itself later, when there is room). Called from the chat thread."""
        client = self.chatterbox
        if client is not None and client.running():
            client.stop()
            self.signals.event.emit("notice", "(the emotional voice gave its graphics memory to the brain; her natural "
                                              "voice speaks until there is room again)")  # fmt: skip

    def on_chatterbox(self, event):
        """What the emotional-voice worker reports (chatterbox_client.ChatterboxClient events)."""
        kind = event.get("event")
        if kind == "loading":
            self.add_line(f"(loading her emotional voice on {event.get('device', '?')}; the natural voice speaks until "
                          "then)", "note")  # fmt: skip
        elif kind == "ready":
            self.add_line("(her emotional voice is ready)", "note")
        elif kind == "idle":
            self.add_line("(her emotional voice rested and gave its graphics memory back; it comes back when needed)",
                          "note")  # fmt: skip
        elif kind == "error":
            self.add_line(f"(emotional voice: {event.get('message', 'unknown')}; her natural voice speaks)", "note")
        elif kind == "exit" and event.get("current") and event.get("code") not in (0, 4):
            tail = event.get("tail") or []
            self.add_line(f"(the emotional voice stopped, code {event.get('code')}"
                          f"{': ' + tail[-1] if tail else ''}; her natural voice speaks)", "note")  # fmt: skip

    def on_kokoro(self, event):
        """What the natural-voice worker reports (kokoro_client.KokoroClient events)."""
        kind = event.get("event")
        if kind == "loading":
            self.add_line("(loading her natural voice, a few seconds; the Windows voice speaks until then)", "note")
        elif kind == "ready":
            self.add_line("(her natural voice is ready)", "note")
        elif kind == "note":
            self.add_line(f"({event.get('message', '')})", "note")
        elif kind == "error":
            self.add_line(f"(natural voice problem: {event.get('message', 'unknown')}; the Windows voice speaks the words)",
                          "note")  # fmt: skip
        elif kind == "exit" and event.get("current"):
            tail = event.get("tail") or []
            self.add_line(f"(the natural voice stopped, code {event.get('code')}"
                          f"{': ' + tail[-1] if tail else ''}; the Windows voice speaks the words until it is back)",
                          "note")  # fmt: skip

    def on_speech(self, event):
        """The speech process ended (speech.Speaker events)."""
        if event.get("event") == "fallback":  # still talking, just not with her best voice
            if self._speaking:
                if event.get("voice") == "emotional":
                    pass  # expected whenever the graphics card is busy; on_chatterbox already said why
                elif event.get("voice") == "natural":
                    self.add_line(f"(her natural voice is not ready: {event.get('message', '?')}; the Windows voice "
                                  "speaks the words this time)", "note")  # fmt: skip
                else:
                    self.add_line(f"(her real voice is not ready: {event.get('message', '?')}; this one is the plain voice)", "note")
            return
        if not self._speaking:
            return  # a late report from speech that was stopped or replaced
        self._speaking = False
        self.voice.send("unmute")
        self.refresh_mood()
        if event.get("event") == "error":
            message = str(event.get("message", "unknown problem"))
            if message != self._speech_error:
                self._speech_error = message
                self.add_line(f"(speech problem: {message})", "note")

    def restart_rvc(self):
        """Her real voice again, with the settings in config now (off: the plain voice only)."""
        if self.rvc is not None:
            self.rvc.stop()
        self.rvc = self._make_rvc() if config.SPEAK_RVC else None
        if hasattr(self.speaker, "converter"):
            self.speaker.converter = self.rvc
        if self.rvc is None:
            self.add_line("(her real voice is off: the plain Windows voice speaks)", "note")
        elif self.speak_button.isChecked():
            self.add_line("(reloading her real voice with the new settings)", "note")
            self.start_rvc()

    def restart_kokoro(self):
        """The natural voice on or off, as in config now (on: a new client, loaded in the background)."""
        if self.kokoro is not None:
            self.kokoro.stop()
        self.kokoro = self._make_kokoro() if config.SPEAK_KOKORO else None
        self._wire_sources()
        if self.kokoro is None:
            self.add_line("(her natural voice is off: the Windows voice speaks the words)", "note")
        elif self.speak_button.isChecked():
            self.start_kokoro()

    def restart_chatterbox(self):
        """The emotional voice on or off, as in config now (on: a new client, started when there is room)."""
        if self.chatterbox is not None:
            self.chatterbox.stop()
        self.chatterbox = self._make_chatterbox() if config.SPEAK_CHATTERBOX else None
        self._wire_sources()
        if self.chatterbox is None:
            self.add_line("(her emotional voice is off: the natural voice speaks the words)", "note")
        elif self.speak_button.isChecked():
            self.start_chatterbox()

    def _wire_sources(self):
        """Tell the speaker which voices write the words now (the emotional one first)."""
        if hasattr(self.speaker, "sources"):
            self.speaker.sources = [c for c in (self.chatterbox, self.kokoro) if c is not None]
        elif hasattr(self.speaker, "source"):
            self.speaker.source = self.kokoro

    def test_voice(self):
        """One sentence with the settings in effect (the Test voice button), even when Speak is off."""
        self.say_aloud(gui_settings.TEST_SENTENCE)
