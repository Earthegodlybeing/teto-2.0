"""gui_models.py - Models page: which LM Studio model each voice uses.
The window's methods for it, moved out of gui.py (2026-10-26); MainWindow inherits them as ModelsMixin."""
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import gui_core
from gui_common import _label


class ModelsMixin:
    """Models page: which LM Studio model each voice uses (the methods of MainWindow that belong to it)."""

    # -- models page ---------------------------------------------------------------------------------
    def _models_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)
        layout.addWidget(_label("Models", "title"))
        layout.addWidget(_label("Each voice is its own model in LM Studio. Switching voices loads another one, "
                                "which takes a while the first time.", "about", wrap=True))  # fmt: skip
        self.models_text = QPlainTextEdit()
        self.models_text.setObjectName("console")
        self.models_text.setReadOnly(True)
        layout.addWidget(self.models_text, 1)
        row = QHBoxLayout()
        self.models_button = QPushButton("Refresh")
        self.models_button.clicked.connect(self.refresh_models)
        row.addWidget(self.models_button)
        row.addStretch(1)
        layout.addLayout(row)
        self._models_loaded = False
        if self.manager is None:
            self.models_button.setEnabled(False)
            self.models_text.setPlainText("The model manager is not running.")
        return page

    def refresh_models(self):
        if self.manager is None:
            return
        self._models_loaded = True
        self.models_button.setEnabled(False)
        self.models_text.setPlainText("Asking LM Studio...")
        gui_core.in_background(self.manager.status_lines, self.signals.event.emit, "models")
