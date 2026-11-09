"""gui_notifications.py - Notifications page: what the chat jobs promised to pass on.
The window's methods for it, moved out of gui.py (2026-10-26); MainWindow inherits them as NotificationsMixin."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_common import PAGES, UNREAD, EmptyHint, _label, ask_yes_no


class NotificationsMixin:
    """Notifications page: what the chat jobs promised to pass on (the methods of MainWindow that belong to it)."""

    # -- notifications page --------------------------------------------------------------------------
    def _notifications_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)
        layout.addWidget(_label("Notifications", "title"))
        layout.addWidget(_label("When Teto or Miku tells a friend in WhatsApp, Instagram or Messenger \"I'll tell Dawid\" "
                                "(or asks you something), it lands here. The Notifications button on the left glows red "
                                "until you have seen them.", "about", wrap=True))  # fmt: skip

        self.notification_table = QTableWidget(0, 5)
        self.notification_table.setHorizontalHeaderLabels(["", "When", "App", "Chat", "To tell you"])
        self.notification_table.verticalHeader().setVisible(False)
        self.notification_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.notification_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.notification_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        header = self.notification_table.horizontalHeader()
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for column in (0, 1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.notification_table.itemSelectionChanged.connect(self.show_notification_details)
        layout.addWidget(self.notification_table, 1)
        self.notification_hint = EmptyHint(self.notification_table, "Nothing for you yet. When a friend asks her to "
                                           "tell you something in a chat job, it lands here.")  # fmt: skip

        self.notification_details = QPlainTextEdit()
        self.notification_details.setReadOnly(True)
        self.notification_details.setMaximumHeight(170)
        self.notification_details.setPlaceholderText("Pick a notification to see what they wrote and what she answered.")
        layout.addWidget(self.notification_details)

        actions = QHBoxLayout()
        self.notification_read = QPushButton("Mark all as seen")
        self.notification_read.clicked.connect(self.mark_notifications_read)
        self.notification_delete = QPushButton("Delete selected")
        self.notification_delete.clicked.connect(self.delete_notifications)
        self.notification_clear = QPushButton("Delete the seen ones")
        self.notification_clear.clicked.connect(self.clear_seen_notifications)
        actions.addWidget(self.notification_read)
        actions.addStretch(1)
        actions.addWidget(self.notification_delete)
        actions.addWidget(self.notification_clear)
        layout.addLayout(actions)
        self.notification_note = _label("", "small", wrap=True)
        layout.addWidget(self.notification_note)
        return page

    def refresh_notifications(self):
        try:
            entries = self.inbox.all()
            self._inbox_seen = self.inbox.signature()
        except OSError as exc:
            self.notification_note.setText(f"Could not read the notifications: {exc}")
            return
        chosen = self.selected_notification_ids()
        bold = QFont(self.notification_table.font())
        bold.setBold(True)
        self._notifications_filling = True
        self.notification_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            values = ("NEW" if not entry["read"] else "", entry["time"][5:16], entry["app"], entry["chat"],
                      entry["note"] or "(see what they wrote)")  # fmt: skip
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, entry["id"])
                if not entry["read"]:
                    item.setForeground(QColor(UNREAD))
                    item.setFont(bold)
                self.notification_table.setItem(row, column, item)
            if chosen[:1] == [entry["id"]]:
                self.notification_table.selectRow(row)
        self._notifications_filling = False
        self._unread_shown = [entry["id"] for entry in entries if not entry["read"]]
        self._unread = len(self._unread_shown)
        self.notification_note.setText(
            f"{len(entries)} notification(s), {self._unread} not seen yet." if entries else
            "Nothing yet. When Teto promises a friend to tell you something, it appears here.")  # fmt: skip
        self.show_notification_details()
        self.style_alert()
        self.refresh_mood()

    def selected_notification_ids(self):
        rows = {index.row() for index in self.notification_table.selectedIndexes()}
        ids = []
        for row in sorted(rows):
            item = self.notification_table.item(row, 0)
            if item is not None:
                ids.append(item.data(Qt.ItemDataRole.UserRole))
        return ids

    def show_notification_details(self):
        if self._notifications_filling:
            return
        ids = self.selected_notification_ids()
        entry = next((e for e in self.inbox.all() if e["id"] == ids[0]), None) if len(ids) == 1 else None
        if entry is None:
            self.notification_details.clear()
            return
        self.notification_details.setPlainText(
            f"{entry['app']} chat with {entry['chat']}, {entry['time']}\n\n"
            f"To tell you: {entry['note'] or '(she gave no summary)'}\n\n"
            f"They wrote: {entry['they']}\n\nShe answered: {entry['reply']}")  # fmt: skip

    def style_alert(self):
        """The Notifications button: a count in its name, and a red glow (two shades, one after the other) while there
        are notifications you have not seen and the page is not open."""
        button = self.nav["Notifications"]
        button.setText(f"Notifications  ({self._unread})" if self._unread else "Notifications")
        glowing = self._unread > 0 and PAGES[self.pages.currentIndex()] != "Notifications"
        shade = ("2" if self._pulse else "1") if glowing else "0"
        if button.property("alert") != shade:
            button.setProperty("alert", shade)
            button.style().unpolish(button)
            button.style().polish(button)

    def inbox_tick(self):
        self._pulse = not self._pulse
        self._polls += 1
        try:
            changed = self._polls % 3 == 0 and self.inbox.signature() != self._inbox_seen
        except OSError:
            changed = False
        if changed:
            before = self._unread
            self.refresh_notifications()
            if self._unread > before:
                QApplication.alert(self)  # the taskbar button flashes too
        else:
            self.style_alert()

    def leave_notifications(self):
        """You looked at the page: the ones it listed count as seen once you leave it."""
        try:
            self.inbox.mark_read(self._unread_shown)
        except OSError as exc:
            self.notification_note.setText(f"Could not mark them as seen: {exc}")
            return
        self.refresh_notifications()

    def mark_notifications_read(self):
        try:
            self.inbox.mark_read()
        except OSError as exc:
            self.notification_note.setText(f"Could not mark them as seen: {exc}")
            return
        self.refresh_notifications()

    def delete_notifications(self, *, confirm=None):
        ids = self.selected_notification_ids()
        if not ids:
            self.notification_note.setText("Pick a notification in the list first.")
            return
        confirm = confirm or (lambda text: ask_yes_no(self, "Delete", text))
        if not confirm(f"Delete {len(ids)} notification(s)? This cannot be undone."):
            return
        try:
            self.inbox.delete(ids)
        except OSError as exc:
            self.notification_note.setText(f"Not deleted: {exc}")
            return
        self.refresh_notifications()

    def clear_seen_notifications(self, *, confirm=None):
        confirm = confirm or (lambda text: ask_yes_no(self, "Delete", text))
        if not confirm("Delete every notification you have seen? This cannot be undone."):
            return
        try:
            self.inbox.delete_read()
        except OSError as exc:
            self.notification_note.setText(f"Not deleted: {exc}")
            return
        self.refresh_notifications()
