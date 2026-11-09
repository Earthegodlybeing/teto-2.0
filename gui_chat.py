"""gui_chat.py - chat page: the transcript, the box and the model buttons.
The window's methods for it, moved out of gui.py (2026-10-26); MainWindow inherits them as ChatMixin."""
import functools
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

import config
import gui_core
import gui_home
from gui_common import COLORS, COMMANDS, MODE_TIPS, MODES, VOICES, PromptBox, _label


class ChatMixin:
    """Chat page: the transcript, the box and the model buttons (the methods of MainWindow that belong to it)."""

    # -- chat page -----------------------------------------------------------------------------------
    def _chat_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(_label("Chat model", "small"))
        self.mode_buttons = {}
        group = QButtonGroup(page)
        for name in MODES:
            button = QPushButton(name.capitalize())
            button.setObjectName(f"voice_{name}")
            button.setProperty("voice", True)
            button.setCheckable(True)
            button.setMinimumWidth(100)
            button.setToolTip(MODE_TIPS[name])
            button.clicked.connect(functools.partial(self.choose_mode, name))
            group.addButton(button)
            self.mode_buttons[name] = button
            top.addWidget(button)
        top.addStretch(1)
        layout.addLayout(top)
        # A second row for the switches (2026-11-09: in one row with the voices they lost their first letters and
        # the line about the voice was squeezed into five short lines). The line gives way first when it is narrow.
        top = QHBoxLayout()
        top.setSpacing(8)
        self.voice_about = _label("", "small")
        self.voice_about.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(self.voice_about, 1)
        self.voice_button = QPushButton("Voice: off")
        self.voice_button.setCheckable(True)
        self.voice_button.setToolTip('Listen for "hey Teto" and run what you say after it. Off until you press it; '
                                     'the sound is understood on this PC and never leaves it.')  # fmt: skip
        self.voice_button.clicked.connect(self.toggle_voice)
        top.addWidget(self.voice_button)
        self.not_me_button = QPushButton("Not my voice")
        self.not_me_button.setToolTip("Someone else woke Teto? Press this: she stops, and the voice of the calls of "
                                      "the last 2 minutes is marked as NOT you, so it is refused from now on. "
                                      "(Voice ID only. Teaching her your voice again clears the list.)")  # fmt: skip
        self.not_me_button.setEnabled(False)
        self.not_me_button.clicked.connect(self.not_my_voice)
        top.addWidget(self.not_me_button)
        self.speak_button = QPushButton("Speak: on" if config.SPEAK else "Speak: off")
        self.speak_button.setCheckable(True)
        self.speak_button.setChecked(config.SPEAK)
        self.speak_button.setToolTip("Teto reads her chat answers aloud (with her real voice once it has loaded, "
                                     "until then a plain Windows voice). The microphone is muted while she talks.")  # fmt: skip
        self.speak_button.clicked.connect(self.toggle_speak)
        top.addWidget(self.speak_button)
        self.think_button = QPushButton("Think: off")
        self.think_button.setObjectName("think_button")
        self.think_button.setCheckable(True)
        self.think_button.setToolTip("Teto thinks before each chat answer: better on hard questions (maths, plans, "
                                     "tricky code), but slower, often 10-60 s more. Only the answer is shown. "
                                     "Typing /think on or /think off does the same.")  # fmt: skip
        self.think_button.clicked.connect(self.toggle_think)
        top.addWidget(self.think_button)
        self.copy_button = QPushButton("Copy log")
        self.copy_button.setToolTip("Copy the whole conversation as text (for a bug report)")
        self.copy_button.clicked.connect(self.copy_log)
        top.addWidget(self.copy_button)
        layout.addLayout(top)

        self.transcript = QTextBrowser()
        self.transcript.setOpenLinks(False)
        layout.addWidget(self.transcript, 1)

        self.busy = _label("", "busy")
        self.voice_state = _label("", "small")
        status_row = QHBoxLayout()
        status_row.addWidget(self.busy, 1)
        status_row.addWidget(self.voice_state)
        status_row.addSpacing(10)
        self.mic_box = QComboBox()
        self.mic_box.setObjectName("micBox")
        self.mic_box.setMinimumWidth(230)
        self.mic_box.setMaximumWidth(320)
        self.mic_box.setToolTip('The microphone for "hey Teto" (saved like the Settings page; Voice restarts with it)')
        self.mic_box.activated.connect(self.choose_microphone)
        status_row.addWidget(self.mic_box)
        self.mic_refresh = QPushButton("Find mics")
        self.mic_refresh.setObjectName("chip")
        self.mic_refresh.setToolTip("Look for microphones again (after you plug one in)")
        self.mic_refresh.clicked.connect(self.find_microphones)
        status_row.addWidget(self.mic_refresh)
        self.fill_mic_box()
        layout.addLayout(status_row)

        bottom = QHBoxLayout()
        self.prompt = PromptBox()
        self.prompt.setFixedHeight(80)
        self.prompt.submitted.connect(self.send)
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("primary")
        self.send_button.setFixedHeight(80)
        self.send_button.setMinimumWidth(96)
        self.send_button.clicked.connect(self.send)
        self.chat_face = gui_home.FaceView(100, 80)  # she looks at you from beside the box you write to her in
        bottom.addWidget(self.chat_face)
        bottom.addWidget(self.prompt, 1)
        bottom.addWidget(self.send_button)
        layout.addLayout(bottom)

        chips = QHBoxLayout()
        chips.setSpacing(6)
        self.chips = {}
        for text, tip in COMMANDS:
            chip = QPushButton(text.strip())
            chip.setObjectName("chip")
            chip.setToolTip(tip)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(functools.partial(self.put_command, text))
            self.chips[text.strip()] = chip
            chips.addWidget(chip)
        chips.addStretch(1)
        layout.addLayout(chips)
        return page

    def _show_voice(self, name, mode="auto"):
        who = f"{name.capitalize()} now" if mode == "auto" else f"{name.capitalize()} only"
        self.voice_about.setText(f"{who}: {VOICES.get(name, '')}")
        self.prompt.setPlaceholderText(f"Message {name.capitalize()}...")

    def put_command(self, text):
        """Put a command at the start of the message box (what was typed stays after it)."""
        typed = self.prompt.toPlainText().strip()
        self.prompt.setPlainText(text + typed if text.endswith(" ") else text)
        self.prompt.moveCursor(QTextCursor.MoveOperation.End)
        self.prompt.setFocus()

    def add_line(self, line, kind=None):
        step = gui_core.step_number(line)
        if step is not None:
            self._last_step = step
        kind = kind or gui_core.classify(line)
        self.log_lines.append(line)
        self.transcript.append(gui_core.render_line(line, kind, COLORS, self.fonts["display"]))
        if kind != "note" and hasattr(self, "home"):
            self.home.show_recent(self.log_lines[-40:])

    def log_text(self):
        return "\n".join(self.log_lines)

    def copy_log(self):
        """Put the whole transcript on the clipboard (the person pastes it somewhere)."""
        text = self.log_text()
        QApplication.clipboard().setText(text)
        self.add_line(f"(copied the log: {len(text.splitlines())} lines)", "note")

    def _update_clock(self):
        """One timer for every running clock: on while a chat request or a job runs, off when nothing does."""
        needed = self._busy_since is not None or any(v.started is not None for v in self.job_views.values())
        if needed and not self.clock.isActive():
            self.clock.start()
        elif not needed and self.clock.isActive():
            self.clock.stop()

    def tick(self):
        """Once a second: how long the chat request has been working, and how long each job runs."""
        if self._busy_since is not None:
            self.busy.setText(gui_core.busy_text(time.monotonic() - self._busy_since, self._last_step))
        for view in self.job_views.values():
            if view.started is not None:
                view.state.setText(f"Running for {gui_core.elapsed_text(time.monotonic() - view.started)}")

    def send(self):
        text = self.prompt.toPlainText().strip()
        if not text:
            return
        if not self.engine.submit(text):
            self.add_line("(still working on the last request)", "note")
            return
        self.add_line(f"You > {text}", "you")
        self.prompt.clear()

    def toggle_think(self, checked):
        """The Think button: Teto thinks before her chat answers, or not (from her next message on)."""
        session = getattr(self.engine, "session", None)
        if session is None or not hasattr(session, "set_think"):
            self.add_line("(thinking cannot be switched here)", "note")
        else:
            for line in session.set_think(bool(checked)):
                self.add_line(line, "note")
        self.show_think()

    def show_think(self):
        """The button follows the session (also after /think typed in the box)."""
        on = bool(getattr(getattr(self.engine, "session", None), "think", False))
        self.think_button.setChecked(on)
        self.think_button.setText("Think: on" if on else "Think: off")

    def choose_mode(self, mode):
        """Pick who answers chat: one voice for everything (Teto at the start), or auto (the router decides)."""
        if not self.engine.submit(f"/mode {mode}"):
            self.add_line("(wait for the current request before switching)", "note")
            self.mode_buttons[self.mode_now].setChecked(True)  # the click did not count
