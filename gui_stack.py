"""gui_stack.py - AI Stacks page: the AI team (aistack.py).
The window's methods for it, moved out of gui.py (2026-10-26); MainWindow inherits them as StackMixin."""
import functools

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import aistack
import config
import gui_core
from gui_common import EmptyHint, _label


class StackMixin:
    """AI Stacks page: the AI team (aistack.py) (the methods of MainWindow that belong to it)."""

    # -- AI Stacks page ------------------------------------------------------------------------------
    def _stack_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)
        layout.addWidget(_label("AI Stacks", "title"))
        layout.addWidget(_label(
            "Your AI team: Teto talks with you, Miku coordinates, specialist models do the work. This page shows "
            "what really happens and lets you steer it. Opening it starts nothing: a task only runs when you press "
            "Run here or type /stack in the chat.", "about", wrap=True))  # fmt: skip
        self._stack_filling = False  # True while a table is being filled (its change signals are not clicks)
        self._stack_text = ""  # what the details box shows now
        self._roster_pending = False
        self.stack_tabs = QTabWidget()
        self.stack_tabs.addTab(self._stack_pipeline_tab(), "Pipeline")
        self.stack_tabs.addTab(self._stack_models_tab(), "Models")
        self.stack_tabs.addTab(self._stack_routing_tab(), "Routing")
        self.stack_tabs.addTab(self._stack_approvals_tab(), "Approvals")
        layout.addWidget(self.stack_tabs, 1)
        self.stack_note = _label("", "small", wrap=True)
        layout.addWidget(self.stack_note)
        self.fill_stack_routes()
        if self.stack is None:
            self.stack_tabs.setEnabled(False)
            self.stack_note.setText("The AI team is not running (it starts with the real window).")
        return page

    def _stack_pipeline_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        row = QHBoxLayout()
        self.stack_input = QLineEdit()
        self.stack_input.setPlaceholderText("A task for the AI team (nothing runs until you press Run)")
        self.stack_input.returnPressed.connect(self.run_stack_task)
        self.stack_tier = QComboBox()
        self.stack_tier.addItems(["Auto", "Easy", "Medium", "Hard"])
        self.stack_tier.setToolTip("Auto: simple word and length rules decide. Or choose the tier yourself.")
        self.stack_run = QPushButton("Run")
        self.stack_run.setObjectName("primary")
        self.stack_run.clicked.connect(self.run_stack_task)
        row.addWidget(self.stack_input, 1)
        row.addWidget(self.stack_tier)
        row.addWidget(self.stack_run)
        layout.addLayout(row)
        body = QHBoxLayout()
        self.stack_table = QTableWidget(0, 5)
        self.stack_table.setHorizontalHeaderLabels(["#", "Status", "Tier", "Model", "Task"])
        self.stack_table.verticalHeader().setVisible(False)
        self.stack_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.stack_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.stack_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.stack_table.horizontalHeader()
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for column in (0, 1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.stack_table.itemSelectionChanged.connect(self.show_stack_details)
        self.stack_hint = EmptyHint(self.stack_table, "No tasks yet. Write one in the box above and press Run.")
        self.stack_details = QPlainTextEdit()
        self.stack_details.setObjectName("console")
        self.stack_details.setReadOnly(True)
        self.stack_details.setPlaceholderText("Pick a task to see its request, every handoff between models, the "
                                              "checks, the reasons for escalating and the result.")  # fmt: skip
        body.addWidget(self.stack_table, 5)
        body.addWidget(self.stack_details, 4)
        layout.addLayout(body, 1)
        buttons = QHBoxLayout()
        self.stack_answer_button = QPushButton("Answer the question...")
        self.stack_answer_button.clicked.connect(self.answer_stack)
        self.stack_cancel_button = QPushButton("Cancel task")
        self.stack_cancel_button.clicked.connect(self.cancel_stack)
        self.stack_retry_button = QPushButton("Retry task")
        self.stack_retry_button.clicked.connect(self.retry_stack)
        for button in (self.stack_answer_button, self.stack_cancel_button, self.stack_retry_button):
            button.setEnabled(False)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return tab

    def _stack_models_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.addWidget(_label(
            "The models of the team and their real state (asked from LM Studio). Switch a model off to keep it out of "
            "every task. \"Ask first\" means a task waits for your yes before it may use that model.",
            "about", wrap=True))  # fmt: skip
        self.stack_models = QTableWidget(0, 6)
        self.stack_models.setHorizontalHeaderLabels(["On", "Model", "Role", "State", "Busy", "Ask first"])
        self.stack_models.verticalHeader().setVisible(False)
        self.stack_models.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.stack_models.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        header = self.stack_models.horizontalHeader()
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column in (0, 1, 3, 4, 5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.stack_models.itemChanged.connect(self.stack_model_toggled)
        layout.addWidget(self.stack_models, 1)
        row = QHBoxLayout()
        self.stack_models_button = QPushButton("Refresh")
        self.stack_models_button.clicked.connect(self.refresh_stack_models)
        row.addWidget(self.stack_models_button)
        row.addStretch(1)
        layout.addLayout(row)
        return tab

    def _stack_routing_tab(self):
        tab = QWidget()
        layout = QGridLayout(tab)
        layout.setColumnStretch(2, 1)
        layout.addWidget(_label("Which model takes which kind of task. A failed or rejected answer climbs to the "
                                "next tier by itself.", "about", wrap=True), 0, 0, 1, 3)  # fmt: skip
        self.route_boxes = {}
        aliases = list(self.stack.settings.roster) if self.stack is not None else []
        for number, tier in enumerate(aistack.TIERS, start=1):
            layout.addWidget(_label(f"{tier.capitalize()} tasks"), number, 0)
            box = QComboBox()
            box.addItems(aliases)
            box.activated.connect(functools.partial(self.choose_route, tier))
            self.route_boxes[tier] = box
            layout.addWidget(box, number, 1)
        layout.addWidget(_label("Second opinion"), 4, 0)
        self.review_box = QComboBox()
        for mode, text in (("off", "Never"), ("hard", "Hard tasks only"), ("all", "Every task")):
            self.review_box.addItem(text, mode)
        self.review_box.activated.connect(self.choose_review)
        layout.addWidget(self.review_box, 4, 1)
        layout.addWidget(_label(
            f"Controller: {config.STACK_CONTROLLER}. The rules (who gets a task, retries, checks, what needs your "
            "yes) are code in aistack.py; the models only write text. Difficulty is judged by word and length rules: "
            "force a tier with the box next to Run when they guess wrong.", "small", wrap=True), 5, 0, 1, 3)  # fmt: skip
        layout.setRowStretch(6, 1)
        return tab

    def _stack_approvals_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.addWidget(_label("Things that wait for your explicit yes. Nothing here happens by itself.",
                                "about", wrap=True))  # fmt: skip
        self.stack_approval_list = QListWidget()
        self.stack_approval_list.itemSelectionChanged.connect(self._stack_buttons)
        layout.addWidget(self.stack_approval_list, 1)
        row = QHBoxLayout()
        self.stack_allow_button = QPushButton("Allow")
        self.stack_allow_button.setObjectName("primary")
        self.stack_allow_button.clicked.connect(functools.partial(self.answer_approval, True))
        self.stack_refuse_button = QPushButton("Refuse")
        self.stack_refuse_button.clicked.connect(functools.partial(self.answer_approval, False))
        for button in (self.stack_allow_button, self.stack_refuse_button):
            button.setEnabled(False)
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        return tab

    # -- AI Stacks: showing the real state -------------------------------------------------------------
    def selected_stack_task(self):
        row = self.stack_table.currentRow()
        item = self.stack_table.item(row, 0) if row >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def refresh_stack(self):
        """Redraw the pipeline and the approvals from the stack's real state (cheap: nothing is asked from LM Studio)."""
        if self.stack is None:
            return
        tasks = self.stack.tasks()
        keep = self.selected_stack_task()
        self._stack_filling = True
        self.stack_table.setRowCount(len(tasks))
        for row, task in enumerate(tasks):
            for column, value in enumerate(aistack.table_row(task)):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, task.id)
                self.stack_table.setItem(row, column, item)
            if task.id == keep:
                self.stack_table.selectRow(row)
        self._stack_filling = False
        self.show_stack_details()
        approvals = self.stack.approvals()
        chosen = self.selected_approval()
        self.stack_approval_list.clear()
        for approval in approvals:
            mark = "WAITING" if approval.status == "pending" else approval.status
            item = QListWidgetItem(f"#{approval.id}  [{mark}]  {approval.text}")
            item.setData(Qt.ItemDataRole.UserRole, approval.id)
            self.stack_approval_list.addItem(item)
            if approval.id == chosen:
                self.stack_approval_list.setCurrentItem(item)
        waiting = self.stack.waiting_for_you()
        self.nav["AI Stacks"].setText(f"AI Stacks  ({waiting})" if waiting else "AI Stacks")
        self.stack_tabs.setTabText(3, f"Approvals ({waiting})" if waiting else "Approvals")
        self._stack_buttons()

    def show_stack_details(self):
        if self.stack is None or self._stack_filling:
            return
        number = self.selected_stack_task()
        text = ""
        if number is not None:
            try:
                text = aistack.describe(self.stack.task(number), self.stack.approvals())
            except aistack.StackError:
                text = ""
        if text != self._stack_text:  # do not redraw (and lose the scroll position) when nothing changed
            self._stack_text = text
            self.stack_details.setPlainText(text)
        self._stack_buttons()

    def _stack_buttons(self):
        task = None
        number = self.selected_stack_task()
        if number is not None and self.stack is not None:
            try:
                task = self.stack.task(number)
            except aistack.StackError:
                task = None
        status = task.status if task is not None else ""
        self.stack_answer_button.setEnabled(status == aistack.NEEDS_INFO)
        self.stack_cancel_button.setEnabled(status in aistack.ACTIVE)
        self.stack_retry_button.setEnabled(status in (aistack.FAILED, aistack.CANCELLED))
        chosen = self.selected_approval()
        pending = any(a.id == chosen and a.status == "pending" for a in self.stack.approvals()) if (
            chosen is not None and self.stack is not None) else False  # fmt: skip
        self.stack_allow_button.setEnabled(pending)
        self.stack_refuse_button.setEnabled(pending)

    def refresh_stack_models(self):
        """Ask LM Studio about every model of the team, in the background (one request at a time)."""
        if self.stack is None or self._roster_pending:
            return
        self._roster_pending = True
        self.stack_models_button.setEnabled(False)
        gui_core.in_background(self.stack.roster, self.signals.event.emit, "stackroster")

    def fill_stack_models(self, rows):
        self._roster_pending = False
        self.stack_models_button.setEnabled(True)
        if rows and isinstance(rows[0], str):  # ["[error] ..."]
            self.stack_note.setText(" ".join(rows))
            return
        self._stack_filling = True
        self.stack_models.setRowCount(len(rows))
        on, off = Qt.CheckState.Checked, Qt.CheckState.Unchecked
        for number, row in enumerate(rows):
            switch = QTableWidgetItem()
            switch.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            switch.setCheckState(on if row.enabled else off)
            ask = QTableWidgetItem()
            ask.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            ask.setCheckState(on if row.ask_first else off)
            tiers = f" ({', '.join(row.tiers)})" if row.tiers else ""
            busy = f"task #{row.busy_task}" if row.busy else ""
            name = QTableWidgetItem(row.alias + tiers)
            name.setToolTip(row.model_id or "not found in LM Studio")
            for item in (switch, ask, name):
                item.setData(Qt.ItemDataRole.UserRole, row.alias)
            self.stack_models.setItem(number, 0, switch)
            self.stack_models.setItem(number, 1, name)
            self.stack_models.setItem(number, 2, QTableWidgetItem(row.role))
            self.stack_models.setItem(number, 3, QTableWidgetItem(row.status))
            self.stack_models.setItem(number, 4, QTableWidgetItem(busy))
            self.stack_models.setItem(number, 5, ask)
        self._stack_filling = False

    def fill_stack_routes(self):
        if self.stack is None:
            return
        settings = self.stack.settings
        for tier, box in self.route_boxes.items():
            box.setCurrentText(settings.routes[tier])
        self.review_box.setCurrentIndex(max(0, self.review_box.findData(settings.review)))
        if settings.problem:
            self.stack_note.setText(settings.problem)

    # -- AI Stacks: the controls -----------------------------------------------------------------------
    def run_stack_task(self):
        text = self.stack_input.text().strip()
        if self.stack is None or not text:
            return
        try:
            task = self.stack.submit(text, self.stack_tier.currentText().lower())
        except aistack.StackError as exc:
            self.stack_note.setText(f"Not started: {exc}")
            return
        self.stack_input.clear()
        self.refresh_stack()
        for row in range(self.stack_table.rowCount()):
            if self.stack_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == task.id:
                self.stack_table.selectRow(row)
        self.stack_note.setText(f"Task #{task.id} sent to the team.")

    def _stack_do(self, action, message):
        """Run one control; show its result or its refusal."""
        try:
            action()
        except aistack.StackError as exc:
            self.stack_note.setText(f"Not done: {exc}")
            return False
        self.refresh_stack()
        self.stack_note.setText(message)
        return True

    def answer_stack(self, *, ask=None):
        number = self.selected_stack_task()
        if self.stack is None or number is None:
            return
        task = self.stack.task(number)
        ask = ask or (lambda: QInputDialog.getText(self, "Teto asks", task.question or "Your answer:"))
        text, ok = ask()
        if ok and text.strip():
            self._stack_do(lambda: self.stack.answer(number, text), f"Answer sent for task #{number}.")

    def cancel_stack(self):
        number = self.selected_stack_task()
        if self.stack is not None and number is not None:
            self._stack_do(lambda: self.stack.cancel(number), f"Cancel asked for task #{number}.")

    def retry_stack(self):
        number = self.selected_stack_task()
        if self.stack is not None and number is not None:
            self._stack_do(lambda: self.stack.retry(number), f"Task #{number} runs again.")

    def selected_approval(self):
        item = self.stack_approval_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def answer_approval(self, yes):
        number = self.selected_approval()
        if self.stack is not None and number is not None:
            self._stack_do(lambda: self.stack.approve(number, yes),
                           f"Approval #{number}: {'allowed' if yes else 'refused'}.")  # fmt: skip

    def stack_model_toggled(self, item):
        if self._stack_filling or self.stack is None:
            return
        alias = item.data(Qt.ItemDataRole.UserRole)
        checked = item.checkState() == Qt.CheckState.Checked
        if item.column() == 0:
            self._stack_do(lambda: self.stack.set_enabled(alias, checked), f"{alias} is {'on' if checked else 'off'}.")
        elif item.column() == 5:
            self._stack_do(lambda: self.stack.set_ask_first(alias, checked),
                           f"{alias}: {'asks first' if checked else 'no longer asks first'}.")  # fmt: skip
        self.fill_stack_routes()

    def choose_route(self, tier, _index=None):
        if self.stack is not None:
            alias = self.route_boxes[tier].currentText()
            self._stack_do(lambda: self.stack.set_route(tier, alias), f"{tier.capitalize()} tasks go to {alias}.")

    def choose_review(self, _index=None):
        if self.stack is not None:
            mode = self.review_box.currentData()
            self._stack_do(lambda: self.stack.set_review(mode), f"Second opinion: {self.review_box.currentText()}.")
