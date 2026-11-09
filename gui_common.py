"""gui_common.py - what every part of the Teto window shares: the colours, fonts and style sheet, the page names,
the settings key lists, Signals, the message box helper. (Split out of gui.py, 2026-10-26.)"""
import html

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QScrollBar,
    QWidget,
)

import gui_core

PERSONAS = ("teto", "miku", "neru")
MODES = ("teto", "miku", "neru", "auto")  # who answers chat (main.CHAT_MODES); the buttons on the Chat page
MODE_TIPS = {
    "auto": "Chooses by itself: Teto answers, and code talk goes to Miku",
    "teto": "Teto answers everything, code talk too",
    "miku": "Miku answers everything (the fast coder)",
    "neru": "Neru answers everything (a big model: the first answer takes a while)",
}
VOICES = {
    "teto": "Chat, desktop and browser control",
    "miku": "Fast coder",
    "neru": "Heavy debugger (a big model: the first answer takes a while)",
}
# Teto at night (Dawid 2026-10-23: Teto-themed): plum ink with her crimson hair and heart pink, from his reference
# pictures; each voice keeps its own track colour.
THEME = {
    "bg": "#1a1419", "rail": "#141015", "panel": "#231b22", "raised": "#2e242c", "line": "#3f313b",
    "text": "#f7ecf1", "dim": "#bca6b3", "faint": "#7f6a76",
    "teto": "#ee3a5f", "pink": "#ff5fa2", "blush": "#f7a8c0", "bread": "#e8b07a", "white": "#fff4f8",
    "miku": "#3cc4b8", "neru": "#e6ba45", "you": "#a9b8ff", "auto": "#a9b8ff",
    "ok": "#64c98b", "fail": "#f08a5b", "stop": "#d63a3a",
}  # fmt: skip
# Dawid's frame goes from Teto red at the top to white at the bottom (assets/ui/frame.png): the same fade marks the
# page titles. (Not the greeting box: Qt draws a fading border badly around rounded corners.)
FRAME_FADE = f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {THEME['teto']}, stop:1 {THEME['white']})"
COLORS = {**THEME, "note": THEME["dim"], "plain": THEME["text"]}  # the transcript's colours (gui_core.classify kinds)
TINT = {
    "auto": "rgba(169, 184, 255, 0.14)", "teto": "rgba(238, 58, 95, 0.20)",
    "miku": "rgba(60, 196, 184, 0.14)", "neru": "rgba(230, 186, 69, 0.14)",
}
STATE_COLORS = {  # the status orb (gui_core.STATES)
    "speaking": THEME["pink"], "listening": "#ff3d6a", "thinking": THEME["bread"], "working": THEME["miku"],
    "alert": "#ff4d5e", "ready": "#ef7fa4", "idle": "#8f7a87",
}  # fmt: skip
FONTS = {
    "ui": ("Segoe UI Variable Text", "Segoe UI", "Noto Sans", "DejaVu Sans"),
    "display": ("Bahnschrift", "Segoe UI Variable Display", "Segoe UI Semibold", "DejaVu Sans"),
    "mono": ("Cascadia Mono", "Cascadia Code", "Consolas", "DejaVu Sans Mono"),
}
COMMANDS = (  # chips under the message box: they put the command into the box, Enter sends it
    ("/agent ", "Browser or desktop goal, step by step: /agent in opera, search youtube for lo-fi"),
    ("/do ", "One desktop action right now: /do open notepad"),
    ("/remember ", "Keep something long-term: /remember I like techno"),
    ("/calc ", "Instant maths without a model: /calc 2*(3+4)"),
    ("/time", "The date and time on this PC"),
    ("/memories", "Everything Teto keeps, with numbers"),
    ("/models", "Which model each voice uses and what is loaded"),
    ("/apps", "The installed apps Teto can start by name: /apps spotify checks one"),
    ("/stack ", "Give a task to the AI team (see the AI Stacks page): /stack why does my script crash?"),
    ("/tools", "The instant tools and whether they are on"),
    ("/reset", "Clear this voice's chat history (long-term memories stay)"),
)
INBOX_TICK_MS = 600  # the glow changes shade this often; the file is looked at every 3rd time
PAGES = ("Home", "Chat", "Jobs", "Memory", "Models", "AI Stacks", "Notifications", "Settings")
UNREAD = "#ff7a7a"  # the colour of a notification you have not seen
# Saving one of these reloads her real voice; these change the speaking voice at once.
RVC_KEYS = ("SPEAK_RVC", "RVC_PITCH", "RVC_INDEX_RATE", "RVC_RMS_MIX", "RVC_PROTECT", "RVC_STEADY_PITCH", "RVC_FIX_SQUEAKS",
            "RVC_PITCH_CEILING", "RVC_F0", "RVC_DEVICE")
SPEAKER_KEYS = {"SPEAK_VOICE": "voice", "SPEAK_RATE": "rate", "SPEAK_VOLUME": "volume"}
# The natural voice (Kokoro): switching it on or off starts or stops its process; the voice and speed go with every
# sentence, so they work at once.
KOKORO_KEYS = ("SPEAK_KOKORO",)
KOKORO_CLIENT_KEYS = {"KOKORO_VOICE": "voice", "KOKORO_SPEED": "speed", "KOKORO_END_FADE": "fade"}
# The emotional voice (Chatterbox): on/off starts or stops it; emotion and pace go with every sentence.
CHATTERBOX_KEYS = ("SPEAK_CHATTERBOX",)
CHATTERBOX_CLIENT_KEYS = {"CHATTERBOX_EXAGGERATION": "exaggeration", "CHATTERBOX_CFG": "cfg"}


def make_style(fonts):
    t = THEME
    voices = "".join(
        f"""
QPushButton#voice_{n} {{ border-left: 4px solid {t[n]}; }}
QPushButton#voice_{n}:checked {{ background: {TINT[n]}; color: {t['text']}; border-color: {t[n]}; }}"""
        for n in MODES
    )
    pinkish = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ee3a5f, stop:1 #ff5fa2)"
    return f"""
QMainWindow, QWidget {{ background: {t['bg']}; color: {t['text']}; font-family: "{fonts['ui']}"; font-size: 14px; }}
QFrame#rail, QFrame#rail QLabel, QFrame#rail QWidget#railTop {{ background: {t['rail']}; }}
QFrame#rail {{ border-right: 1px solid {t['line']}; }}
QLabel#brand {{ font-family: "{fonts['display']}"; font-size: 23px; font-weight: 700; color: {t['text']}; }}
QLabel#brandsub {{ color: {t['faint']}; font-size: 12px; }}
QLabel#orbText {{ color: {t['text']}; font-weight: 600; font-size: 13px; }}
QLabel#orbDetail {{ color: {t['faint']}; font-size: 11px; }}
QFrame#orbRow {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 12px; margin: 0 12px; }}
QFrame#orbRow QLabel, QFrame#orbRow QWidget {{ background: transparent; }}
QPushButton#nav {{ text-align: left; padding: 9px 12px; margin: 1px 10px; border: none; border-radius: 10px;
    background: transparent; color: {t['dim']}; font-family: "{fonts['display']}"; font-size: 15px; }}
QPushButton#nav:hover {{ color: {t['text']}; background: {t['panel']}; }}
QPushButton#nav:checked {{ color: #ffffff; font-weight: 600; border-left: 3px solid {t['white']};
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(238, 58, 95, 0.42), stop:1 rgba(255, 95, 162, 0.10)); }}
QPushButton#nav[alert="1"] {{ color: {UNREAD}; background: rgba(214, 58, 58, 0.22); }}
QPushButton#nav[alert="2"] {{ color: #ffffff; background: rgba(240, 70, 70, 0.50); }}
QLabel#modeDry {{ color: {t['ok']}; font-weight: 600; padding: 0 16px; }}
QLabel#modeLive {{ color: {t['fail']}; font-weight: 600; padding: 0 16px; }}
QLabel#railNote {{ color: {t['faint']}; font-size: 12px; padding: 2px 16px 0 16px; }}
QPushButton#stop {{ background: {t['stop']}; border: 1px solid #f0605a; color: white; font-weight: 600;
    font-size: 15px; padding: 11px; margin: 14px; border-radius: 12px; }}
QPushButton#stop:hover {{ background: #e84a46; }}
QLabel#title {{ font-family: "{fonts['display']}"; font-size: 26px; font-weight: 600; padding-left: 12px;
    border-left: 4px solid {FRAME_FADE}; }}
QLabel#about {{ color: {t['dim']}; }}
QLabel#acts {{ color: {t['fail']}; }}
QLabel#small, QLabel#busy {{ color: {t['dim']}; font-size: 12px; }}
QLabel#busy {{ color: {t['bread']}; }}
QTextBrowser {{ padding: 12px 18px; }}
QPlainTextEdit, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QTableWidget {{ padding: 6px; }}
QTextBrowser, QPlainTextEdit, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QTableWidget {{
    background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 10px;
    selection-background-color: #6a2a48; }}
QTextBrowser {{ border-radius: 14px; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border-color: {t['pink']}; }}
QScrollArea#settingsScroll, QWidget#settingsInner {{ background: transparent; border: none; }}
QFrame#card {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 14px; }}
QFrame#card QLabel, QFrame#card QCheckBox, QFrame#card QWidget {{ background: transparent; }}
QFrame#card QLineEdit, QFrame#card QSpinBox, QFrame#card QDoubleSpinBox, QFrame#card QComboBox {{
    background: {t['bg']}; }}
QLabel#cardTitle {{ font-family: "{fonts['display']}"; font-size: 17px; font-weight: 600; padding-bottom: 6px;
    color: {t['blush']}; }}
QLabel#settingName {{ color: {t['text']}; }}
QLabel#settingHelp {{ color: {t['faint']}; font-size: 12px; }}
QLabel#when {{ color: {t['neru']}; font-size: 11px; border: 1px solid {t['line']}; border-radius: 9px;
    padding: 1px 8px; }}
QPlainTextEdit#console {{ font-family: "{fonts['mono']}"; font-size: 13px; background: {t['rail']}; }}
QPushButton {{ background: {t['raised']}; border: 1px solid {t['line']}; border-radius: 10px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {t['pink']}; }}
QPushButton:checked {{ border-color: {t['teto']}; background: rgba(238, 58, 95, 0.18); }}
QPushButton:disabled {{ color: {t['faint']}; border-color: {t['panel']}; }}
QPushButton#primary {{ background: {pinkish}; border: none; color: white; font-weight: 700; }}
QPushButton#primary:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ff4d70, stop:1 #ff7ab4); }}
QPushButton#primary:disabled {{ background: {t['raised']}; border: 1px solid {t['line']}; color: {t['faint']}; }}
QPushButton#chip {{ background: transparent; border: 1px solid {t['line']}; border-radius: 13px; padding: 3px 11px;
    color: {t['dim']}; font-size: 13px; }}
QPushButton#chip:hover {{ color: {t['text']}; border-color: {t['pink']}; background: rgba(255, 95, 162, 0.10); }}
QPushButton[voice="true"] {{ text-align: left; padding: 8px 14px; border-radius: 8px; background: {t['panel']};
    color: {t['dim']}; font-family: "{fonts['display']}"; font-size: 16px; }}{voices}
QListWidget {{ padding: 4px; }}
QListWidget::item {{ padding: 7px 8px; border-radius: 8px; }}
QListWidget::item:selected {{ background: rgba(238, 58, 95, 0.25); color: {t['text']}; }}
QListWidget::item:hover:!selected {{ background: {t['raised']}; }}
QHeaderView::section {{ background: {t['rail']}; color: {t['blush']}; border: none; padding: 6px;
    border-bottom: 1px solid {t['teto']}; font-family: "{fonts['display']}"; }}
QLabel#emptyHint {{ color: {t['dim']}; background: transparent; font-size: 14px; }}
QTableWidget {{ gridline-color: {t['line']}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {t['dim']}; border-radius: 5px;
    background: {t['bg']}; }}
QCheckBox::indicator:hover {{ border-color: {t['pink']}; }}
QCheckBox::indicator:checked {{ background: {t['teto']}; border-color: {t['teto']}; }}
QCheckBox::indicator:unchecked:disabled {{ border-color: {t['line']}; background: {t['panel']}; }}
QCheckBox::indicator:checked:disabled {{ background: {t['faint']}; border-color: {t['faint']}; }}
QTableWidget::indicator {{ width: 16px; height: 16px; border: 1px solid {t['dim']}; border-radius: 4px;
    background: {t['panel']}; }}
QTableWidget::indicator:checked {{ background: {t['teto']}; border-color: {t['teto']}; }}
QTabWidget::pane {{ border: 1px solid {t['line']}; border-radius: 10px; top: -1px; }}
QTabBar::tab {{ background: {t['rail']}; color: {t['dim']}; padding: 8px 18px; border: 1px solid {t['line']};
    border-bottom: none; border-top-left-radius: 10px; border-top-right-radius: 10px; margin-right: 2px; }}
QTabBar::tab:selected {{ background: {t['panel']}; color: {t['text']}; border-top: 2px solid {t['pink']}; }}
QToolTip {{ background: {t['raised']}; color: {t['text']}; border: 1px solid {t['pink']}; border-radius: 6px; }}
QFrame#divider {{ background: {t['line']}; margin: 0 16px; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px 1px 2px 0; border: none; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0 2px 1px 2px; border: none; }}
QScrollBar::handle:vertical {{ background: {t['line']}; border-radius: 4px; min-height: 32px; margin: 0 2px; }}
QScrollBar::handle:horizontal {{ background: {t['line']}; border-radius: 4px; min-width: 32px; margin: 2px 0; }}
QScrollBar::handle:hover {{ background: {t['teto']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QComboBox QAbstractItemView {{ background: {t['raised']}; color: {t['text']}; border: 1px solid {t['line']};
    selection-background-color: #6a2a48; outline: none; padding: 4px; }}
QPushButton#modeButton {{ text-align: left; margin: 0 12px; padding: 7px 12px; border-radius: 10px; font-weight: 700;
    color: {t['ok']}; background: rgba(100, 201, 139, 0.10); border: 1px solid rgba(100, 201, 139, 0.45); }}
QPushButton#modeButton:hover {{ background: rgba(100, 201, 139, 0.20); }}
QPushButton#modeButton[live="1"] {{ color: #ffffff; background: rgba(240, 90, 60, 0.32); border-color: #f0605a; }}
QPushButton#modeButton[live="1"]:hover {{ background: rgba(240, 90, 60, 0.45); }}
QComboBox#micBox {{ padding: 3px 8px; font-size: 12px; border-radius: 8px; }}
QFrame#hero {{ border-radius: 22px; border: 1px solid rgba(255, 244, 248, 0.38);
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4a1530, stop:0.55 #331427, stop:1 #1f1420); }}
QFrame#hero QLabel, QFrame#hero QWidget {{ background: transparent; }}
QLabel#heroHello {{ font-family: "{fonts['display']}"; font-size: 30px; font-weight: 700; color: #ffffff; }}
QLabel#heroState {{ color: {t['blush']}; font-size: 14px; font-weight: 600; }}
QLabel#heroQuip {{ color: {t['text']}; font-size: 16px; font-style: italic; }}
QPushButton#heroButton {{ background: rgba(255, 255, 255, 0.08); border: 1px solid rgba(255, 255, 255, 0.22);
    color: #ffffff; }}
QPushButton#heroButton:hover {{ background: rgba(255, 95, 162, 0.22); border-color: {t['pink']}; }}
QFrame#hero QPushButton#primary {{ background: {pinkish}; border: none; padding: 8px 18px; }}
QFrame#hero QPushButton#primary:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ff4d70, stop:1 #ff7ab4); }}
QFrame#statCard {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 16px; }}
QFrame#statCard:hover {{ border-color: {t['pink']}; background: {t['raised']}; }}
QFrame#statCard[tone="on"] {{ border-color: rgba(238, 58, 95, 0.75); }}
QFrame#statCard[tone="busy"] {{ border-color: rgba(60, 196, 184, 0.75); }}
QFrame#statCard[tone="alert"] {{ border-color: #ff4d5e; background: rgba(255, 77, 94, 0.12); }}
QFrame#statCard QLabel {{ background: transparent; }}
QLabel#statTitle {{ color: {t['faint']}; font-size: 11px; font-weight: 700; }}
QLabel#statValue {{ font-family: "{fonts['display']}"; font-size: 24px; font-weight: 700; color: {t['text']}; }}
QLabel#statDetail {{ color: {t['dim']}; font-size: 12px; }}
QLabel#recent {{ color: {t['dim']}; font-family: "{fonts['mono']}"; font-size: 13px; }}
"""


def choose_fonts():
    families = QFontDatabase.families()
    return {role: gui_core.pick_font(names, families) for role, names in FONTS.items()}


class Signals(QObject):
    """One thread-safe channel: worker threads emit, the window slot runs on the UI thread."""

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


def _label(text, name=None, wrap=False):
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def _button_value(button):
    """The number of a QMessageBox button (an enum member, or the plain int exec() and done() use)."""
    return button.value if hasattr(button, "value") else int(button)


def ask_yes_no(parent, title, text, *, register=None):
    """A yes/no question in plain text (web pages name things, so no markup), No by default.
    register(box) is called before it opens and register(None) after it closed (the window answers it by voice)."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)  # Enter means no
    box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    if register is not None:
        register(box)
    try:
        return _button_value(box.exec()) == _button_value(QMessageBox.StandardButton.Yes)
    finally:
        if register is not None:
            register(None)


class EmptyHint(QLabel):
    """A line in the middle of an empty table: what will be here and how to fill it (an empty page is an
    invitation, not a blank). It shows itself while the table has no rows; set_hint(text) changes the line."""

    def __init__(self, table, text=""):
        super().__init__(table.viewport())
        self.setObjectName("emptyHint")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._table = table
        table.viewport().installEventFilter(self)
        for signal in (table.model().rowsInserted, table.model().rowsRemoved, table.model().modelReset):
            signal.connect(self.refresh)
        self.set_hint(text)

    def set_hint(self, text):
        self.hint = text
        self.setText(f'<span style="color:{THEME["pink"]}; font-size:22px;">&#10022;</span><br>'
                     f"{html.escape(text)}")  # fmt: skip
        self.refresh()

    def refresh(self, *_):
        self.setVisible(self._table.rowCount() == 0)
        area = self._table.viewport().rect()
        self.setGeometry(area.adjusted(24, 8, -24, -8))

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self.refresh()
        return False


class WheelGuard(QObject):
    """Dawid 2026-11-09: "I kept changing [settings] by mistake when I scrolled". A spin box, drop-down or slider
    takes the mouse wheel only after it was clicked (has the focus); otherwise the wheel scrolls the page around it.
    watch(window) puts it on those fields only (an app-wide filter would send every Qt event through Python); the
    window calls it again when a page is shown, for fields made later."""

    GUARDED = (QAbstractSpinBox, QComboBox, QAbstractSlider)

    def watch(self, root):
        for widget in root.findChildren(QWidget):
            if isinstance(widget, self.GUARDED) and not isinstance(widget, QScrollBar):
                widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # a wheel never gives it the focus
                widget.installEventFilter(self)  # (installing twice keeps one)

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.Wheel or not isinstance(obj, self.GUARDED) or obj.hasFocus():
            return False
        if isinstance(obj, QScrollBar):  # a page's own scroll bar always scrolls (it is a slider too)
            return False
        parent = obj.parentWidget()
        while parent is not None and not isinstance(parent, QAbstractScrollArea):
            parent = parent.parentWidget()
        if parent is not None:  # the page scrolls instead
            QApplication.sendEvent(parent.viewport(), event.clone())
        return True
