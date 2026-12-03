"""gui_memory.py - Memory page: what Teto keeps long-term.
The window's methods for it, moved out of gui.py (2026-10-26); MainWindow inherits them as MemoryMixin."""
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import memory as memory_module
from gui_common import EmptyHint, _label, ask_yes_no


class MemoryMixin:
    """Memory page: what Teto keeps long-term (the methods of MainWindow that belong to it)."""

    NO_MEMORIES = 'Nothing saved yet. Tell her "remember that I like techno", or use the box below.'

    # -- memory page ---------------------------------------------------------------------------------
    def _memory_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)
        layout.addWidget(_label("Memory", "title"))
        layout.addWidget(_label("What Teto keeps between chats. She only saves what you ask her to, and never "
                                "passwords, keys or card numbers.", "about", wrap=True))  # fmt: skip

        search = QHBoxLayout()
        self.memory_search = QLineEdit()
        self.memory_search.setPlaceholderText("Search memories (empty shows all)")
        self.memory_search.returnPressed.connect(self.refresh_memories)
        self.memory_search_button = QPushButton("Search")
        self.memory_search_button.clicked.connect(self.refresh_memories)
        self.memory_select_all = QPushButton("Select all")
        self.memory_select_all.clicked.connect(self.select_all_memories)
        self.memory_select_auto = QPushButton("Select automatic")
        self.memory_select_auto.clicked.connect(self.select_automatic_memories)
        search.addWidget(self.memory_search, 1)
        search.addWidget(self.memory_search_button)
        search.addSpacing(16)
        search.addWidget(self.memory_select_all)
        search.addWidget(self.memory_select_auto)
        layout.addLayout(search)

        self.memory_table = QTableWidget(0, 4)
        self.memory_table.setHorizontalHeaderLabels(["#", "Kind", "Memory", "Saved"])
        self.memory_table.verticalHeader().setVisible(False)
        self.memory_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.memory_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.memory_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        header = self.memory_table.horizontalHeader()
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column in (0, 1, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.memory_table, 1)
        self.memory_hint = EmptyHint(self.memory_table, self.NO_MEMORIES)

        actions = QHBoxLayout()
        self.memory_kind = QComboBox()
        self.memory_kind.addItems(list(memory_module.KINDS))
        self.memory_text = QLineEdit()
        self.memory_text.setPlaceholderText("Something to keep, e.g. I like techno")
        self.memory_text.returnPressed.connect(self.add_memory)
        self.memory_add = QPushButton("Remember")
        self.memory_add.setObjectName("primary")
        self.memory_add.clicked.connect(self.add_memory)
        self.memory_fix = QPushButton("Change text")
        self.memory_fix.clicked.connect(self.fix_memory)
        self.memory_forget = QPushButton("Forget")
        self.memory_forget.clicked.connect(self.forget_memory)
        actions.addWidget(self.memory_kind)
        actions.addWidget(self.memory_text, 1)
        actions.addWidget(self.memory_add)
        actions.addSpacing(16)
        actions.addWidget(self.memory_fix)
        actions.addWidget(self.memory_forget)
        layout.addLayout(actions)
        self.memory_note = _label("", "small", wrap=True)
        layout.addWidget(self.memory_note)
        if self.store is None:
            for widget in (self.memory_search, self.memory_search_button, self.memory_kind, self.memory_text,
                           self.memory_add, self.memory_fix, self.memory_forget,
                           self.memory_select_all, self.memory_select_auto):  # fmt: skip
                widget.setEnabled(False)
            self.memory_note.setText("Long-term memory is off (config.MEMORY_ENABLED) or its file could not be opened.")
        return page

    def refresh_memories(self):
        if self.store is None:
            return
        words = self.memory_search.text().strip()
        try:
            found = self.store.search(words, limit=50) if words else self.store.all()
        except (memory_module.MemoryProblem, memory_module.sqlite3.Error) as exc:
            self.memory_note.setText(f"Could not read the memory: {exc}")
            return
        self.memory_hint.set_hint(f'Nothing in her memory matches "{words}".' if words else self.NO_MEMORIES)
        self.memory_table.setRowCount(len(found))
        for row, kept in enumerate(found):
            for column, value in enumerate((f"{kept.id}", kept.kind, kept.text, kept.created[:10])):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, kept.id)
                self.memory_table.setItem(row, column, item)
        if not found:
            self.memory_note.setText("Nothing matches." if words else "Nothing kept yet. Add something below.")
        else:
            self.memory_note.setText(f"{len(found)} shown." if words else f"{len(found)} kept.")

    def select_all_memories(self):
        self.memory_table.selectAll()
        count = self.memory_table.rowCount()
        self.memory_note.setText(f"Selected all {count} memories." if count else "Nothing to select.")

    def select_automatic_memories(self):
        self.memory_table.clearSelection()
        matched = 0
        sel_model = self.memory_table.selectionModel()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        for row in range(self.memory_table.rowCount()):
            kind_item = self.memory_table.item(row, 1)
            kind = kind_item.text() if kind_item else ""
            if kind in memory_module.AUTO_KINDS or kind in getattr(memory_module, "EPISODE_KINDS", ()):
                index = self.memory_table.model().index(row, 0)
                sel_model.select(index, flags)
                matched += 1
        self.memory_note.setText(
            f"Selected {matched} automatic memories." if matched else "No automatic memories found."
        )

    def selected_memories(self):
        rows = {index.row() for index in self.memory_table.selectedIndexes()}
        ids = []
        for row in sorted(rows):
            item = self.memory_table.item(row, 0)
            if item is not None:
                mem_id = item.data(Qt.ItemDataRole.UserRole)
                if mem_id is not None:
                    ids.append(mem_id)
        return ids

    def selected_memory(self):
        ids = self.selected_memories()
        if ids:
            return ids[0]
        row = self.memory_table.currentRow()
        item = self.memory_table.item(row, 0) if row >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def add_memory(self):
        text = self.memory_text.text().strip()
        if self.store is None or not text:
            return
        try:
            number, new = self.store.add(text, self.memory_kind.currentText(), source="you (window)")
        except (memory_module.MemoryProblem, memory_module.sqlite3.Error) as exc:
            self.memory_note.setText(f"Not saved: {exc}")
            return
        self.memory_text.clear()
        self.refresh_memories()
        self.memory_note.setText(f"Remembered as #{number}." if new else f"Already kept, as #{number}.")

    def _memory_or_refresh(self, number):
        """The memory with this number, or None (after refreshing the list) when it is gone already: automatic
        notes are trimmed and expire in the background, so a row on screen can be older than the file."""
        try:
            return self.store.get(number)
        except (memory_module.MemoryProblem, memory_module.sqlite3.Error):
            self.refresh_memories()
            self.memory_note.setText(f"#{number} is not in the memory any more (automatic notes are trimmed and "
                                     "expire by themselves). The list is up to date now.")  # fmt: skip
            return None

    def fix_memory(self, *, ask=None):
        numbers = self.selected_memories()
        if len(numbers) > 1:
            self.memory_note.setText("Pick only one memory to change.")
            return
        number = self.selected_memory()
        if self.store is None or number is None:
            self.memory_note.setText("Pick a memory in the list first.")
            return
        old = self._memory_or_refresh(number)
        if old is None:
            return
        ask = ask or (lambda: QInputDialog.getText(self, "Change memory", f"New text for #{number}:",
                                                   QLineEdit.EchoMode.Normal, old.text))  # fmt: skip
        text, ok = ask()
        if not ok or not text.strip() or text.strip() == old.text:
            return
        try:
            self.store.update(number, text)
        except (memory_module.MemoryProblem, memory_module.sqlite3.Error) as exc:
            self.memory_note.setText(f"Not changed: {exc}")
            return
        self.refresh_memories()
        self.memory_note.setText(f"Changed #{number}.")

    def forget_memory(self, *, confirm=None):
        numbers = self.selected_memories()
        if self.store is None or not numbers:
            self.memory_note.setText("Pick a memory in the list first.")
            return
        if len(numbers) == 1:
            number = numbers[0]
            old = self._memory_or_refresh(number)
            if old is None:
                return
            confirm = confirm or (lambda text: ask_yes_no(self, "Forget", text))
            if not confirm(f"Forget #{number}? \"{old.text}\" This cannot be undone."):
                return
            try:
                self.store.delete(number)
            except (memory_module.MemoryProblem, memory_module.sqlite3.Error) as exc:
                self.refresh_memories()
                self.memory_note.setText(f"Not forgotten: {exc}")
                return
            self.refresh_memories()
            self.memory_note.setText(f"Forgot #{number}.")
            return

        confirm = confirm or (lambda text: ask_yes_no(self, "Forget", text))
        if not confirm(f"Forget {len(numbers)} memories? This cannot be undone."):
            return
        forgotten = 0
        try:
            if hasattr(self.store, "delete_many"):
                forgotten = self.store.delete_many(numbers)
            else:
                for num in numbers:
                    try:
                        self.store.delete(num)
                        forgotten += 1
                    except (memory_module.MemoryProblem, memory_module.sqlite3.Error):
                        pass
        except (memory_module.MemoryProblem, memory_module.sqlite3.Error) as exc:
            self.refresh_memories()
            self.memory_note.setText(f"Not forgotten: {exc}")
            return
        self.refresh_memories()
        self.memory_note.setText(f"Forgot {forgotten} memories.")
