"""gui_jobs.py - Jobs page: the scripts that run on their own.
The window's methods for it, moved out of gui.py (2026-10-26); MainWindow inherits them as JobsMixin."""
import contextlib
import functools
import io
import time

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import gui_core
from gui_common import THEME, _label, ask_yes_no


class JobView:
    """The widgets of one job on the Jobs page (one per job, so each keeps its own output)."""

    def __init__(self, job):
        self.job = job
        self.inputs = {}
        self.page = QWidget()
        self.state = _label("Not running", "small")
        self.start_button = QPushButton("Start")
        self.start_button.setObjectName("primary")
        self.stop_button = QPushButton("Stop")
        self.stop_button.setEnabled(False)
        self.log_button = QPushButton("Open newest log")
        self.console = QPlainTextEdit()
        self.console.setObjectName("console")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(5000)
        self.console.setPlaceholderText("Output appears here once it runs.")
        self.answer = QLineEdit()
        self.answer.setPlaceholderText("Answer the job here and press Enter")
        self.answer_buttons = {}
        self.started = None
        self.stopped_by_you = False
        self.packet = self.reply = None  # the Claude review's two boxes (paste_box jobs only)
        self.result = self.result_name = None  # the newest log, result first (result_box jobs only)


class JobsMixin:
    """Jobs page: the scripts that run on their own (the methods of MainWindow that belong to it)."""

    # -- jobs page -----------------------------------------------------------------------------------
    def _jobs_page(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(18)

        self.job_list = QListWidget()
        self.job_list.setFixedWidth(230)
        self.job_items = {}
        group = None
        for job in gui_core.JOBS:
            if job.group != group:
                group = job.group
                header = QListWidgetItem(group)
                header.setFlags(Qt.ItemFlag.NoItemFlags)
                header.setForeground(QColor(THEME["faint"]))
                font = header.font()
                font.setBold(True)
                header.setFont(font)
                self.job_list.addItem(header)
            item = QListWidgetItem("   " + job.title)  # indented under its group
            item.setData(Qt.ItemDataRole.UserRole, job.id)
            self.job_list.addItem(item)
            self.job_items[job.id] = item
        layout.addWidget(self.job_list)

        self.job_stack = QStackedWidget()
        self.job_views = {}
        for job in gui_core.JOBS:
            view = self._job_view(job)
            self.job_views[job.id] = view
            self.job_stack.addWidget(view.page)
        layout.addWidget(self.job_stack, 1)
        self.job_list.currentItemChanged.connect(self._job_selected)
        self.job_list.setCurrentItem(self.job_items[gui_core.JOBS[0].id])
        return page

    def _job_view(self, job):
        view = JobView(job)
        layout = QVBoxLayout(view.page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(_label(job.title, "title"))
        layout.addWidget(_label(job.about, "about", wrap=True))
        if job.acts:  # "{app}" is the app picked on the page: named in the start question
            layout.addWidget(_label(f"Acts for real: {job.acts.replace('{app} ', '')}", "acts", wrap=True))

        if job.options:
            grid = QGridLayout()
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(6)
            for row, option in enumerate(job.options):
                if option.kind == "flag":
                    widget = QCheckBox(option.label)
                    widget.setChecked(bool(option.default))
                    grid.addWidget(widget, row, 0, 1, 2)
                else:
                    if option.kind == "choice":
                        widget = QComboBox()
                        choices = option.choices
                        if option.key == "style" and "app" in view.inputs and view.inputs["app"].currentData() != "discord":
                            choices = tuple(choice for choice in choices if choice not in {"ese-ai", "neru"})
                        for choice in choices:
                            widget.addItem(gui_core.choice_label(choice), choice)
                        widget.setCurrentIndex(max(choices.index(option.default), 0))
                        widget.setFixedWidth(110)
                    elif option.kind == "number":
                        widget = QSpinBox()
                        widget.setRange(option.low, option.high)
                        widget.setValue(int(option.default))
                        widget.setFixedWidth(110)
                    else:
                        widget = QLineEdit()
                        if option.kind == "value":
                            widget.setText(str(option.default or ""))
                        else:
                            widget.setPlaceholderText("the built-in problem")
                    grid.addWidget(_label(option.label), row, 0)
                    if option.kind in ("number", "choice"):
                        grid.addWidget(widget, row, 1, Qt.AlignmentFlag.AlignLeft)
                    else:
                        grid.addWidget(widget, row, 1)
                widget.setToolTip(option.tip)
                view.inputs[option.key] = widget
            if "app" in view.inputs and "style" in view.inputs:
                view.inputs["app"].currentIndexChanged.connect(
                    lambda _index, v=view: self._chat_app_changed(v)
                )
            grid.setColumnStretch(1, 1)
            layout.addSpacing(6)
            layout.addLayout(grid)

        buttons = QHBoxLayout()
        view.start_button.clicked.connect(functools.partial(self.start_job, job.id))
        view.stop_button.clicked.connect(functools.partial(self.stop_job, job.id))
        view.log_button.clicked.connect(functools.partial(self.open_log, job.id))
        buttons.addWidget(view.start_button)
        buttons.addWidget(view.stop_button)
        buttons.addSpacing(10)
        buttons.addWidget(view.state)
        buttons.addStretch(1)
        buttons.addWidget(view.log_button)
        layout.addSpacing(6)
        layout.addLayout(buttons)
        if job.result_box:
            self._result_box(view, layout)
        layout.addWidget(view.console, 1)
        if job.paste_box:  # after Start and its output: the review comes after the run
            view.console.setMaximumHeight(180)
            self._paste_box(view, layout)

        if job.answers:  # only the chat jobs ask questions (with "Ask me before every send")
            answer = QHBoxLayout()
            view.answer.returnPressed.connect(functools.partial(self.answer_job, job.id))
            answer.addWidget(view.answer, 1)
            for key, label in (("y", "Send (y)"), ("n", "Skip (n)"), ("e", "Edit (e)"), ("q", "Quit (q)")):
                button = QPushButton(label)
                button.setToolTip("Answers Teto's question when \"Ask me before every send\" is on")
                button.clicked.connect(functools.partial(self.answer_job, job.id, key))
                view.answer_buttons[key] = button
                answer.addWidget(button)
            layout.addLayout(answer)
            self._answers_enabled(view, False)
        return view

    @staticmethod
    def _chat_app_changed(view):
        """Offer Discord-only reply styles only while Discord is selected."""
        app, style = view.inputs.get("app"), view.inputs.get("style")
        if app is None or style is None:
            return
        if app.currentData() == "discord":
            for choice in ("ese-ai", "neru"):
                if style.findData(choice) < 0:
                    style.addItem(gui_core.choice_label(choice), choice)
        else:
            selected_discord_style = style.currentData() in {"ese-ai", "neru"}
            for choice in ("ese-ai", "neru"):
                index = style.findData(choice)
                if index >= 0:
                    style.removeItem(index)
            if selected_discord_style:
                style.setCurrentIndex(max(style.findData("teto"), 0))

    def _result_box(self, view, layout):
        """The newest log, result at the top, so the outcome is readable here (plain text: AIs wrote it)."""
        view.result = QPlainTextEdit()
        view.result.setReadOnly(True)
        view.result.setPlaceholderText("No result yet: the answer and the whole talk show here once it runs.")
        view.result_name = _label("", "small")
        top = QHBoxLayout()
        top.addWidget(_label("Result", "small"))
        top.addWidget(view.result_name)
        top.addStretch(1)
        layout.addLayout(top)
        layout.addWidget(view.result, 2)
        view.console.setMaximumHeight(160)  # the job's own output is secondary here
        self._show_result(view)

    def load_result(self, job_id):
        """The newest log into the Result box (on page select, on every output line and at the end)."""
        view = self.job_views[job_id]
        if view.result is not None:
            self._show_result(view)

    def _show_result(self, view):
        """Keeps where you scrolled to, unless you were at the end (then it follows the talk)."""
        name, text = gui_core.result_text(view.job, self.runner.is_running(view.job.id))
        if text == view.result.toPlainText():
            return
        bar = view.result.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        where = bar.value()
        view.result.setPlainText(text)
        view.result_name.setText(f"({name})" if name else "")
        bar.setValue(bar.maximum() if at_end and where else min(where, bar.maximum()))

    def _paste_box(self, view, layout):
        """The Claude review by hand without files: the packet to copy, a box for Claude's answer."""
        view.packet = QPlainTextEdit()
        view.packet.setReadOnly(True)
        view.packet.setObjectName("console")
        view.packet.setPlaceholderText("No review packet yet: press Start above first.")
        view.packet.setMaximumHeight(150)
        view.reply = QPlainTextEdit()
        view.reply.setPlaceholderText("Paste Claude's whole answer here (its copy button), then press Read answer.")
        view.reply.setMaximumHeight(150)
        copy, load, read = QPushButton("Copy packet"), QPushButton("Reload"), QPushButton("Read answer")
        copy.setObjectName("primary")
        read.setObjectName("primary")
        copy.clicked.connect(functools.partial(self.copy_packet, view.job.id))
        load.clicked.connect(functools.partial(self.load_packet, view.job.id))
        read.clicked.connect(functools.partial(self.read_answer, view.job.id))
        view.copy_button, view.read_button = copy, read
        top = QHBoxLayout()
        top.addWidget(_label("Claude review - 1. the packet for a NEW Claude chat", "small"))
        top.addStretch(1)
        top.addWidget(load)
        top.addWidget(copy)
        bottom = QHBoxLayout()
        bottom.addWidget(_label("2. Claude's whole answer", "small"))
        bottom.addStretch(1)
        bottom.addWidget(read)
        layout.addSpacing(6)
        layout.addLayout(top)
        layout.addWidget(view.packet)
        layout.addLayout(bottom)
        layout.addWidget(view.reply)
        self._show_packet(view)

    @staticmethod
    def _show_packet(view):
        try:
            text = (gui_core.LOGS / "review_packet.md").read_text(encoding="utf-8")
        except OSError:
            text = ""
        view.packet.setPlainText(text)

    def load_packet(self, job_id):
        """The newest packet into the box (also after step 1 ends and when the page is opened)."""
        view = self.job_views[job_id]
        if view.packet is not None:
            self._show_packet(view)

    def copy_packet(self, job_id):
        view = self.job_views[job_id]
        text = view.packet.toPlainText()
        if not text.strip():
            self._console(job_id, "\n(no packet to copy yet: press Start above first)\n")
            return
        QGuiApplication.clipboard().setText(text)
        self._console(job_id, f"\n(packet copied: {len(text)} characters - paste it into a NEW Claude chat)\n")

    def read_answer(self, job_id):
        """Claude's pasted answer is saved (logs/claude_reply.txt) and read here at once: approve, change or reject;
        anything else is "unclear", never a yes. A proposed fix is saved as a .diff. Nothing is sent, applied, merged
        or run (claude_dialog.py verdict, the same as run_claude_verdict.py)."""
        view = self.job_views[job_id]
        text = view.reply.toPlainText()
        if not text.strip():
            self._console(job_id, "\n(paste Claude's answer into the box first)\n")
            return False
        path = gui_core.LOGS / "claude_reply.txt"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        except OSError as exc:
            self._console(job_id, f"\n(could not save the answer: {exc})\n")
            return False
        import claude_dialog

        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = claude_dialog._main(["verdict", "--reply", str(path)])
        self._console(job_id, f"\n$ Read answer\n{out.getvalue()}")
        return code == 0

    @staticmethod
    def _answers_enabled(view, enabled):
        for widget in (view.answer, *view.answer_buttons.values()):
            widget.setEnabled(enabled)

    def _job_selected(self, item, _previous=None):
        job_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if job_id in self.job_views:
            self.job_stack.setCurrentWidget(self.job_views[job_id].page)
            self.load_packet(job_id)
            self.load_result(job_id)

    def select_job(self, job_id):
        self.show_page("Jobs")
        self.job_list.setCurrentItem(self.job_items[job_id])

    def job_values(self, job_id):
        values = {}
        for key, widget in self.job_views[job_id].inputs.items():
            if isinstance(widget, QCheckBox):
                values[key] = widget.isChecked()
            elif isinstance(widget, QSpinBox):
                values[key] = widget.value()
            elif isinstance(widget, QComboBox):
                values[key] = widget.currentData()
            else:
                values[key] = widget.text()
        return values

    def _console(self, job_id, text):
        console = self.job_views[job_id].console
        console.moveCursor(QTextCursor.MoveOperation.End)
        console.insertPlainText(text)
        console.moveCursor(QTextCursor.MoveOperation.End)

    def start_job(self, job_id, *, confirm=None):
        """Start one job after the yes/no question (the question is skipped for jobs that do nothing by themselves)."""
        job, view = gui_core.JOB_BY_ID[job_id], self.job_views[job_id]
        confirm = confirm or (lambda text: ask_yes_no(self, "Start a job", text))
        if self.runner.is_running(job_id):
            return False
        other = gui_core.browser_conflict(job, self.runner.running())
        if other:
            self._console(job_id, f"\n(Stop \"{other}\" first: both need the Teto browser's front tab.)\n")
            return False
        values = self.job_values(job_id)
        question = gui_core.start_question(job, values)
        if question and not confirm(question):
            return False
        argv = gui_core.job_argv(job, values)
        listening = job_id == "voiceid" and self.voice_button.isChecked()
        if listening:  # she must not take the "Hey Teto" samples for calls
            self.voice.stop()
            self._voice_off()
        if not self.runner.start(job, argv):
            if listening:
                self.start_voice()
            return False
        if job_id == "voiceid":
            self._voice_after_job = listening
        view.started, view.stopped_by_you = time.monotonic(), False
        shown = " ".join([job.script, *(f'"{a}"' if " " in a else a for a in argv)])
        self._console(job_id, f"\n$ {shown}\n")
        self._job_running(job_id, True)
        return True

    def stop_job(self, job_id):
        if self.runner.stop(job_id):
            self.job_views[job_id].stopped_by_you = True

    def answer_job(self, job_id, text=None):
        view = self.job_views[job_id]
        text = view.answer.text().strip() if text is None else text
        if not text:
            return
        if self.runner.answer(job_id, text):
            self._console(job_id, f"{text}\n")
            view.answer.clear()
        else:
            self._console(job_id, "\n(the job is not running, so nothing was sent)\n")

    def open_log(self, job_id):
        path = gui_core.latest_log(gui_core.JOB_BY_ID[job_id])
        if path is None:
            self._console(job_id, "\n(no log from this job yet)\n")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _job_running(self, job_id, running):
        view = self.job_views[job_id]
        view.start_button.setEnabled(not running)
        view.stop_button.setEnabled(running)
        for widget in view.inputs.values():
            widget.setEnabled(not running)
        self._answers_enabled(view, running)
        item = self.job_items[job_id]
        item.setText(("●  " if running else "   ") + view.job.title)
        item.setForeground(QColor(THEME["ok"] if running else THEME["text"]))
        count = len(self.runner.running())
        self.nav["Jobs"].setText(f"Jobs   {count} running" if count else "Jobs")
        self._update_clock()
        self.refresh_mood()
        if running:
            view.state.setText("Running")

    def _job_event(self, payload):
        job_id = payload.get("id")
        if job_id not in self.job_views:
            return
        if "text" in payload:
            self._console(job_id, payload["text"])
            self.load_result(job_id)  # the meetup writes its log after every line
            return
        view, code = self.job_views[job_id], payload.get("exit")
        view.started = None
        self._job_running(job_id, False)
        for other in self.job_views.values():  # a grow run may have written a new review packet
            if other.packet is not None:
                self._show_packet(other)
        if job_id == "voiceid" and self._voice_after_job:
            self._voice_after_job = False
            self.start_voice()  # on again, now with the new voice print
        if view.stopped_by_you:
            view.state.setText("Stopped by you")
        elif code == 0:
            view.state.setText("Finished")
        else:
            view.state.setText(f"Ended with a problem (exit code {code})")
        self._console(job_id, f"\n({view.state.text().lower()})\n")
        self.load_result(job_id)
