"""gui.py - the Teto window (PySide6). All logic lives in gui_core.py; this is only widgets.

    pip install PySide6
    python gui.py           # control requests are dry runs
    python gui.py --live    # control requests really click and type (typing asks first)

Requests run in a background thread, so the window never freezes during a model swap.
STOP halts desktop actions; a reply the model is already writing cannot be interrupted.
Note: this window is itself on screen, so say "in opera, click ..." to aim control.
"""
import functools
import html
import sys
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

import agents
import autopilot
import chain
import control
import gui_core
import hands
import models
import picker
import toolbox
import webcontrol
from main import Session, _open_memory

PERSONAS = ("teto", "miku", "neru")
COLORS = {
    "teto": "#ff6b8b", "miku": "#39c5bb", "neru": "#e0b84c",
    "ok": "#6fcf97", "fail": "#eb5757", "note": "#7d8590", "plain": "#d0d4da",
    "you": "#8ab4ff",
}  # fmt: skip
STYLE = """
QMainWindow, QWidget { background: #14161a; color: #d0d4da; font-size: 14px; }
QTextBrowser, QPlainTextEdit { background: #1b1e24; border: 1px solid #2a2e36;
    border-radius: 6px; padding: 6px; }
QPushButton { background: #232830; border: 1px solid #2f3540; border-radius: 6px;
    padding: 6px 14px; }
QPushButton:hover { background: #2b313b; }
QPushButton:checked { background: #34405a; border-color: #8ab4ff; }
QPushButton:disabled { color: #5b616b; }
QPushButton#stop { background: #8b1e2d; border-color: #c0392b; color: white;
    font-weight: bold; }
QLabel#mode { font-weight: bold; padding: 0 8px; }
"""


class Signals(QObject):
    """One thread-safe channel: the worker thread emits, the window slot runs on the UI."""

    event = Signal(str, object)


class PromptBox(QPlainTextEdit):
    """Enter sends, Shift+Enter makes a new line."""

    submitted = Signal()

    def keyPressEvent(self, event):
        is_enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if is_enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
            return
        super().keyPressEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, engine, signals, *, live):
        super().__init__()
        self.engine = engine
        self.setWindowTitle("Teto 2.0")
        self.resize(760, 640)

        self.persona_buttons = {}
        group = QButtonGroup(self)
        top = QHBoxLayout()
        for name in PERSONAS:
            button = QPushButton(name.capitalize())
            button.setCheckable(True)
            button.clicked.connect(functools.partial(self.switch_persona, name))
            group.addButton(button)
            self.persona_buttons[name] = button
            top.addWidget(button)
        top.addStretch(1)
        self.mode = QLabel("LIVE" if live else "DRY RUN")
        self.mode.setObjectName("mode")
        self.mode.setStyleSheet(f"color: {'#eb5757' if live else '#6fcf97'};")
        self.mode.setToolTip(
            "LIVE: control really clicks and types. DRY RUN: it only describes."
        )
        top.addWidget(self.mode)
        self.copy_button = QPushButton("Copy log")
        self.copy_button.setToolTip("Copy the whole conversation as text (for pasting into a bug report)")
        self.copy_button.clicked.connect(self.copy_log)
        top.addWidget(self.copy_button)
        self.stop_button = QPushButton("STOP control")
        self.stop_button.setObjectName("stop")
        self.stop_button.clicked.connect(self.engine.stop)
        top.addWidget(self.stop_button)

        self.transcript = QTextBrowser()
        self.transcript.setOpenLinks(False)
        self.prompt = PromptBox()
        self.prompt.setFixedHeight(76)
        self.prompt.setPlaceholderText("Message Teto... (Enter sends, Shift+Enter new line)")
        self.prompt.submitted.connect(self.send)
        self.send_button = QPushButton("Send")
        self.send_button.clicked.connect(self.send)
        bottom = QHBoxLayout()
        bottom.addWidget(self.prompt, 1)
        bottom.addWidget(self.send_button)

        self.status = QLabel("Loaded model: ...")
        self.busy = QLabel("")
        status_row = QHBoxLayout()
        status_row.addWidget(self.status)
        status_row.addStretch(1)
        status_row.addWidget(self.busy)

        layout = QVBoxLayout()
        layout.addLayout(top)
        layout.addWidget(self.transcript, 1)
        layout.addLayout(bottom)
        layout.addLayout(status_row)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self.setStyleSheet(STYLE)

        self._busy_since = None  # when the running request started (None while idle)
        self._last_step = None  # the last "(step N)" line seen during this request
        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self.tick)

        self.persona_buttons["teto"].setChecked(True)
        signals.event.connect(self.on_event)
        self.add_line("(Enter sends. /agent <goal> works step by step. /models shows the model. STOP aborts.)")

    # -- output ---------------------------------------------------------------------
    def add_line(self, line, kind=None):
        step = gui_core.step_number(line)
        if step is not None:
            self._last_step = step
        kind = kind or gui_core.classify(line)
        body = html.escape(line).replace("\n", "<br>")
        self.transcript.append(f'<span style="color:{COLORS[kind]}">{body}</span>')

    def copy_log(self):
        """Put the whole transcript on the clipboard (the person pastes it somewhere)."""
        text = self.transcript.toPlainText()
        QApplication.clipboard().setText(text)
        self.add_line(f"(copied the log: {len(text.splitlines())} lines)", "note")

    def tick(self):
        """Once a second while busy: how long it has been working and the last finished step."""
        if self._busy_since is not None:
            self.busy.setText(gui_core.busy_text(time.monotonic() - self._busy_since, self._last_step))

    # -- input ----------------------------------------------------------------------
    def send(self):
        text = self.prompt.toPlainText().strip()
        if not text:
            return
        if not self.engine.submit(text):
            self.add_line("(still working on the last request)", "note")
            return
        self.add_line(f"You > {text}", "you")
        self.prompt.clear()

    def switch_persona(self, name):
        if not self.engine.submit(f"/{name}"):
            self.add_line("(wait for the current request before switching)", "note")

    # -- events from the worker thread ----------------------------------------------
    def on_event(self, kind, payload):
        if kind == "lines":
            for line in payload:
                self.add_line(line)
        elif kind == "notice":
            self.add_line(payload, "note")
        elif kind == "state":
            self.apply_state(payload)
        elif kind == "confirm":
            self.ask(payload)

    def apply_state(self, state):
        busy = state["busy"]
        for widget in (self.prompt, self.send_button, *self.persona_buttons.values()):
            widget.setEnabled(not busy)
        if busy and self._busy_since is None:
            self._busy_since, self._last_step = time.monotonic(), None
            self.clock.start()
        elif not busy:
            self._busy_since = None
            self.clock.stop()
        self.busy.setText(gui_core.busy_text(0) if busy else "")
        button = self.persona_buttons.get(state["persona"])
        if button is not None:
            button.setChecked(True)
        if state["status"] is not None:
            self.status.setText(f"Loaded model: {state['status']}")
        if not busy:
            self.prompt.setFocus()

    def ask(self, description):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Teto asks")
        # Plain text: Qt shows text with HTML tags as HTML, and element names come from web pages,
        # so a page could otherwise draw its own wording into the question you answer.
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Allow Teto to {description}?")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)  # Enter means no
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        answer = box.exec() == QMessageBox.StandardButton.Yes
        self.engine.bridge.answer(answer)

    def closeEvent(self, event):
        self.engine.stop()
        super().closeEvent(event)


def build_engine(emit, *, live):
    """Wire the real parts together (the same ones main.py uses)."""
    bridge = gui_core.ConfirmBridge(lambda description: emit("confirm", description))
    desk = hands.Hands(dry_run=not live, confirm=bridge.confirm)
    model_manager = models.ModelManager(notify=lambda text: emit("notice", text))
    controller = control.Controller(
        desk,
        trace=control.Trace(control.DEFAULT_TRACE),
        pick=functools.partial(picker.pick, chat=model_manager.chat),
        planner=functools.partial(chain.plan, chat=model_manager.chat),
        notify=lambda text: emit("notice", text),  # step-by-step progress of a chain
    )
    browser = webcontrol.WebController(  # the separate "Teto browser" (see cdp.py)
        desk,
        trace=controller.trace,
        pick=functools.partial(picker.pick, chat=model_manager.chat),
        notify=lambda text: emit("notice", text),
    )
    controller.autopilot = autopilot.Autopilot(
        controller,
        browser=browser,
        chat=model_manager.chat,
        notify=lambda text: emit("notice", text),
    )
    store = _open_memory()  # long-term memory (memory.py), or None if it is off or broken
    session = Session(
        controller,
        lambda name: agents.get_agent(name, chat=model_manager.chat),
        dry_run=not live,
        manager=model_manager,
        notify=lambda text: emit("notice", text),  # e.g. "(taking that as a browser task...)", at once
        memory=store,
        tools=toolbox.build_registry(store),
    )
    engine = gui_core.Engine(
        session, desk, bridge, emit, status=model_manager.loaded_summary
    )
    return engine, desk


def _main(argv):
    live = "--live" in argv
    app = QApplication(sys.argv[:1])
    signals = Signals()
    try:
        engine, desk = build_engine(signals.event.emit, live=live)
    except hands.HandsError as exc:
        print(f"[error] {exc}")
        return 1
    with desk:
        window = MainWindow(engine, signals, live=live)
        window.show()
        engine.refresh()
        return app.exec()


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
