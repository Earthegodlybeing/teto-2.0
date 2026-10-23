"""gui_settings.py - the Settings page of the window: every setting of settings.py as a widget, Save keeps them.

The page only edits. settings.Store checks the values, writes data/settings.json and puts them into config; the
window (gui.py) then does what a change needs right away (the speaking voice, reloading her real voice) through
the `saved` signal. Nothing is kept until Save is pressed; Undo shows what is in effect again, Defaults shows
config.py's defaults (kept only after Save).
"""
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import settings

TEST_SENTENCE = "Hi Dawid! This is how I sound now."
EDITOR_COLUMN = 300  # pixels for the editors, so they line up from card to card
MIC_KEY = "VOICE_DEVICE"  # a drop-down of the PC's microphones (you can still type part of a name)


class MicBox(QComboBox):
    """The Microphone setting: the microphones the window found, or any text (part of a name); empty = the Windows
    default. text()/setText() like the line edits, so the page treats it as one."""

    def __init__(self):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.lineEdit().setPlaceholderText("Windows default microphone")
        self.setMinimumWidth(260)

    def text(self):
        return self.currentText().strip()

    def setText(self, text):
        self.setEditText(text)

    def set_names(self, names):
        kept = self.text()
        self.blockSignals(True)
        try:
            self.clear()
            self.addItems(list(names))
            self.setEditText(kept)
        finally:
            self.blockSignals(False)


def _label(text, name=None, wrap=False):
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def _short(path):
    """data/settings.json rather than the whole path, when it is inside the Teto folder."""
    try:
        return path.resolve().relative_to(Path(__file__).resolve().parent).as_posix()
    except ValueError:
        return str(path)


def summary(changed):
    """What Save did, in words: which changes work at once and which need something else first."""
    if not changed:
        return "Saved. Nothing was different from before."
    groups = {}
    for key in changed:
        setting = settings.BY_KEY[key]
        groups.setdefault(setting.when, []).append(setting.label)
    parts = []
    for when in (settings.NOW, settings.RVC_RELOAD, settings.VOICE_ON, settings.NEXT_START):
        if when in groups:
            parts.append(f"{settings.WHEN_TEXT[when].capitalize()}: {', '.join(groups[when])}.")
    return f"Saved {len(changed)} change{'s' if len(changed) != 1 else ''}. " + " ".join(parts)


class SettingsPage(QWidget):
    saved = Signal(list)  # the keys whose value really changed, after a successful Save
    test_voice = Signal()  # the "Test voice" button

    def __init__(self, store, *, confirm=None, parent=None):
        super().__init__(parent)
        self.store = store
        self._confirm = confirm or (lambda text: True)
        self.widgets = {}  # key -> the widget that edits it (a dict of check boxes for "multi")
        self._filling = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)
        layout.addWidget(_label("Settings", "title"))
        if store.path is not None:
            where = f"Save keeps your changes in {_short(store.path)} on this PC and applies them."
        else:
            where = "This window has no settings file: Save only changes the running Teto."
        self.about = _label(f"{where} Each setting says when it takes effect.", "about", wrap=True)
        layout.addWidget(self.about)

        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner.setObjectName("settingsInner")
        cards = QVBoxLayout(inner)
        cards.setContentsMargins(0, 0, 8, 0)
        cards.setSpacing(14)
        for section in settings.SECTIONS:
            cards.addWidget(self._card(section))
        cards.addStretch(1)
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)

        bar = QHBoxLayout()
        self.save_button = QPushButton("Save")
        self.save_button.setObjectName("primary")
        self.save_button.setMinimumWidth(110)
        self.save_button.clicked.connect(self.save)
        self.undo_button = QPushButton("Undo changes")
        self.undo_button.setToolTip("Show what is in effect now again")
        self.undo_button.clicked.connect(self.undo)
        self.defaults_button = QPushButton("Defaults...")
        self.defaults_button.setToolTip("Show the defaults from config.py (kept only when you press Save)")
        self.defaults_button.clicked.connect(self.show_defaults)
        bar.addWidget(self.save_button)
        bar.addWidget(self.undo_button)
        bar.addSpacing(10)
        bar.addWidget(self.defaults_button)
        bar.addStretch(1)
        layout.addLayout(bar)
        self.status = _label("", "small", wrap=True)
        layout.addWidget(self.status)
        self.show_values(store.current())

    # -- building ----------------------------------------------------------------------------------------------
    def _card(self, section):
        card = QFrame()
        card.setObjectName("card")
        grid = QGridLayout(card)
        grid.setContentsMargins(18, 14, 18, 16)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnMinimumWidth(1, EDITOR_COLUMN)  # the same in every card, so all editors line up
        grid.addWidget(_label(section, "cardTitle"), 0, 0, 1, 2)
        row = 1
        for setting in settings.SETTINGS:
            if setting.section != section or setting.key not in self.store.defaults:
                continue
            grid.addWidget(self._describe(setting), row, 0)
            grid.addWidget(self._editor(setting), row, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            row += 1
        if section == "Teto speaking":
            self.test_button = QPushButton("Test voice")
            self.test_button.setToolTip("She says one sentence with the saved settings (Save first to hear a change)")
            self.test_button.clicked.connect(self.test_voice.emit)
            grid.addWidget(self.test_button, row, 0, 1, 2, Qt.AlignmentFlag.AlignLeft)
        return card

    @staticmethod
    def _describe(setting):
        """The left side of a row: the name, a pill saying when it takes effect (unless at once), the help."""
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(_label(setting.label, "settingName", wrap=True), 1)
        if setting.when != settings.NOW:
            tag = _label(settings.WHEN_TEXT[setting.when], "when")
            tag.setToolTip("When this change takes effect")
            top.addWidget(tag, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        column.addLayout(top)
        if setting.help:
            column.addWidget(_label(setting.help, "settingHelp", wrap=True))
        return box

    def _editor(self, setting):
        kind = setting.kind
        if kind == "bool":
            widget = QCheckBox()
            widget.toggled.connect(self._edited)
        elif kind == "int":
            widget = QSpinBox()
            widget.setRange(int(setting.low), int(setting.high))
            widget.setFixedWidth(120)
            widget.valueChanged.connect(self._edited)
        elif kind == "float":
            widget = QDoubleSpinBox()
            widget.setRange(float(setting.low), float(setting.high))
            widget.setSingleStep(setting.step)
            widget.setDecimals(2)
            widget.setFixedWidth(120)
            widget.valueChanged.connect(self._edited)
        elif kind == "choice":
            widget = QComboBox()
            for value, text in setting.choices:
                widget.addItem(text, value)
            widget.setMinimumWidth(220)
            widget.currentIndexChanged.connect(self._edited)
        elif kind == "multi":
            widget = QWidget()
            row = QHBoxLayout(widget)
            row.setContentsMargins(0, 0, 0, 0)
            boxes = {}
            for name in setting.choices:
                box = QCheckBox(name)
                box.toggled.connect(self._edited)
                boxes[name] = box
                row.addWidget(box)
            widget.boxes = boxes
        elif setting.key == MIC_KEY:
            widget = MicBox()
            widget.editTextChanged.connect(self._edited)
        else:  # text, sites
            widget = QLineEdit()
            widget.setMinimumWidth(260)
            widget.textChanged.connect(self._edited)
        widget.setToolTip(setting.help or setting.label)
        self.widgets[setting.key] = widget
        return widget

    # -- values ------------------------------------------------------------------------------------------------
    def show_values(self, values):
        """Put values (config's form) into the widgets; this is not an edit."""
        self._filling = True
        try:
            for key, value in values.items():
                setting, widget = settings.BY_KEY.get(key), self.widgets.get(key)
                if setting is None or widget is None:
                    continue
                if setting.kind == "bool":
                    widget.setChecked(bool(value))
                elif setting.kind in ("int", "float"):
                    widget.setValue(value)
                elif setting.kind == "choice":
                    widget.setCurrentIndex(max(0, widget.findData(value)))
                elif setting.kind == "multi":
                    for name, box in widget.boxes.items():
                        box.setChecked(name in (value or ()))
                elif setting.kind == "sites":
                    widget.setText(", ".join(value or ()))
                else:
                    widget.setText("" if value is None else str(value))
        finally:
            self._filling = False
        self._edited()

    def values(self):
        """What the widgets say now (not yet checked: settings.check does that on Save)."""
        out = {}
        for key, widget in self.widgets.items():
            kind = settings.BY_KEY[key].kind
            if kind == "bool":
                out[key] = widget.isChecked()
            elif kind in ("int", "float"):
                out[key] = widget.value()
            elif kind == "choice":
                out[key] = widget.currentData()
            elif kind == "multi":
                out[key] = [name for name, box in widget.boxes.items() if box.isChecked()]
            else:
                out[key] = widget.text()
        return out

    def pending(self):
        """The keys whose widget differs from what is in effect (a value that does not fit counts as different)."""
        current = self.store.current()
        keys = []
        for key, raw in self.values().items():
            try:
                value = settings.check(settings.BY_KEY[key], raw)
            except settings.SettingsError:
                keys.append(key)
                continue
            if settings._comparable(value) != settings._comparable(current[key]):
                keys.append(key)
        return keys

    def _edited(self, *_):
        if self._filling:
            return
        waiting = self.pending()
        self.save_button.setEnabled(bool(waiting))
        self.undo_button.setEnabled(bool(waiting))
        if waiting:
            self.status.setText(f"{len(waiting)} unsaved change{'s' if len(waiting) != 1 else ''}.")

    # -- buttons -----------------------------------------------------------------------------------------------
    def save(self):
        """Check and keep everything; apply it to config. Returns the keys that changed ([] when not saved)."""
        try:
            checked = self.store.save(self.values())
        except settings.SettingsError as exc:
            self.status.setText(f"Not saved: {exc}")
            return []
        except OSError as exc:
            self.status.setText(f"Not saved: the settings file could not be written ({exc})")
            return []
        changed = self.store.apply(checked)
        self.show_values(self.store.current())  # cleaned values (sites without https://, ...)
        self.status.setText(summary(changed))
        self.saved.emit(changed)
        return changed

    def save_one(self, key, value):
        """Keep one setting at once (the microphone picker on the Chat page), leaving the other rows and any unsaved
        edits on this page as they are. Returns the keys that changed ([] when not saved)."""
        values = self.store.current()
        values[key] = value
        try:
            checked = self.store.save(values)
        except settings.SettingsError as exc:
            self.status.setText(f"Not saved: {exc}")
            return []
        except OSError as exc:
            self.status.setText(f"Not saved: the settings file could not be written ({exc})")
            return []
        changed = self.store.apply({key: checked[key]})
        self.show_values({key: self.store.current()[key]})
        if changed:
            self.status.setText(summary(changed))
            self.saved.emit(changed)
        return changed

    def set_microphones(self, names):
        """The microphones found on this PC, for the drop-down of the Microphone row."""
        widget = self.widgets.get(MIC_KEY)
        if isinstance(widget, MicBox):
            widget.set_names(names)

    def undo(self):
        self.show_values(self.store.current())
        self.status.setText("Back to what is in effect now.")

    def show_defaults(self):
        if not self._confirm("Show the defaults from config.py for every setting? Nothing changes until you press "
                             "Save."):  # fmt: skip
            return
        self.show_values(self.store.defaults)
        self.status.setText("The defaults are shown. Press Save to keep them, or Undo changes.")
