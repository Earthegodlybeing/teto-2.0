"""gui.py - the Teto window (PySide6). Logic that can be tested without Qt lives in gui_core.py.

    pip install PySide6
    python gui.py           # desktop and browser requests from the chat are dry runs
    python gui.py --live    # they really click and type (typing asks first)

Pages (the rail on the left):
  Home    her picture, what she is doing now (the orb), and cards for voice, jobs, notifications and the model;
          her pictures are your own files in data/theme/ (idle, thinking, playful, ...: see gui_home.py)
  Chat    Teto, Miku and Neru, plus every command (/agent, /do, /remember, /calc, /models ...).
          Voice button: say "hey Teto" (a chime answers) and then a command; "stop" ends what she is doing.
  Jobs    the scripts that run on their own: WhatsApp, Instagram, the ChatGPT/DeepSeek meetups, the code duel,
          tests. Each runs as its own process with its own safety gates; its output streams onto the page and
          questions it asks (WhatsApp --ask) are answered there. Only one browser job runs at a time.
  Memory  what Teto keeps long-term: search, add, change, forget
  Models  which LM Studio model each voice uses and what is loaded
  AI Stacks  the AI team (aistack.py): models and their state, routing, the live pipeline of every task, approvals
  Notifications  "I'll tell Dawid": what the chat jobs promised friends to pass on to you; the button glows red
          while there is something you have not seen (notifications.py)
  Settings   voice, listening, safety, memory and limits; Save keeps them in data/settings.json (settings.py)
"Stop everything" (bottom left, always visible) halts the chat's desktop actions AND ends every running job.
Chat requests run in a background thread, so the window never freezes during a model swap; a reply the model
is already writing cannot be interrupted. Teto sees, clicks and types on her OWN screen (config.WORK_SCREEN, screen 2;
monitors.py): apps she starts and windows you name move there, so keep your own windows on your screen.
"""
import functools
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QIcon,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

import agents
import aistack
import apps
import automemory
import autopilot
import chain
import chatterbox_client
import config
import control
import gui_core
import gui_home
import gui_icons
import gui_settings
import hands
import kokoro_client
import memory as memory_module
import models
import notifications
import picker
import rvc_client
import settings
import speech
import toolbox
import voice_core
import webcontrol
from main import Session, _open_memory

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
    "teto": "#ee3a5f", "pink": "#ff5fa2", "blush": "#f7a8c0", "bread": "#e8b07a",
    "miku": "#3cc4b8", "neru": "#e6ba45", "you": "#a9b8ff", "auto": "#a9b8ff",
    "ok": "#64c98b", "fail": "#f08a5b", "stop": "#d63a3a",
}  # fmt: skip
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
QPushButton#nav:checked {{ color: #ffffff; font-weight: 600;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(238, 58, 95, 0.42), stop:1 rgba(255, 95, 162, 0.10)); }}
QPushButton#nav[alert="1"] {{ color: {UNREAD}; background: rgba(214, 58, 58, 0.22); }}
QPushButton#nav[alert="2"] {{ color: #ffffff; background: rgba(240, 70, 70, 0.50); }}
QLabel#modeDry {{ color: {t['ok']}; font-weight: 600; padding: 0 16px; }}
QLabel#modeLive {{ color: {t['fail']}; font-weight: 600; padding: 0 16px; }}
QLabel#railNote {{ color: {t['faint']}; font-size: 12px; padding: 2px 16px 0 16px; }}
QPushButton#stop {{ background: {t['stop']}; border: 1px solid #f0605a; color: white; font-weight: 600;
    font-size: 15px; padding: 11px; margin: 14px; border-radius: 12px; }}
QPushButton#stop:hover {{ background: #e84a46; }}
QLabel#title {{ font-family: "{fonts['display']}"; font-size: 26px; font-weight: 600; }}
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
QHeaderView::section {{ background: {t['rail']}; color: {t['dim']}; border: none; padding: 6px; }}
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
QFrame#hero {{ border-radius: 22px; border: 1px solid rgba(255, 95, 162, 0.35);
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


def voice_args():
    """Command-line options for voice_worker.py, from config.py."""
    args = ["--model", config.VOICE_MODEL, "--language", config.VOICE_LANGUAGE, "--wait", str(config.VOICE_WAIT),
            "--control"]  # --control: the window can mute the microphone while Teto talks
    if config.VOICE_DEVICE is not None:
        args += ["--device", str(config.VOICE_DEVICE)]
    if not config.VOICE_NEEDS_HEY:
        args.append("--no-hey")
    if config.VOICE_ENGLISH_ONLY:
        args.append("--english-only")  # Vietnamese talk never wakes her
    profile, model = gui_core.HERE / config.VOICE_ID_PROFILE, gui_core.HERE / config.VOICE_ID_MODEL
    if config.VOICE_ID and profile.is_file() and model.is_file():  # only Dawid's voice wakes her (voice ID)
        args += ["--voice-id", str(profile), "--speaker-model", str(model)]
        if config.VOICE_ID_MIN:
            args += ["--voice-min", str(config.VOICE_ID_MIN)]
        if config.VOICE_ANSWERS:  # a lone yes / no in his voice answers her question box
            args.append("--answers")
    args += ["--gate-log", str(gui_core.HERE / "logs" / "voice_gate.log")]  # what was heard as a call or dropped
    return args


def play_wake_sound():
    """The answer to "hey Teto": sounds/teto.wav if there is one, else a generated chime. Never raises."""
    try:
        path = voice_core.wake_sound(gui_core.HERE)
        import winsound

        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
    except (ImportError, OSError, RuntimeError):
        QApplication.beep()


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


class MainWindow(QMainWindow):
    def __init__(self, engine, signals, *, live, runner=None, voice=None, play=None, speaker=None, rvc=None,
                 settings_store=None, make_rvc=None, kokoro=None, make_kokoro=None, chatterbox=None,
                 make_chatterbox=None, notification_store=None, microphones=None):  # fmt: skip
        super().__init__()
        self.engine = engine
        self.signals = signals
        self.live = live
        self.runner = runner or gui_core.JobRunner(signals.event.emit)
        self.voice = voice or gui_core.VoiceListener(signals.event.emit, args=voice_args())
        self.play = play or play_wake_sound  # called with no arguments when "hey Teto" is heard
        self.rvc = rvc  # rvc_client.RvcClient (her real voice), or None: the plain Windows voice only
        self._make_rvc = make_rvc or (lambda: build_rvc(signals.event.emit))  # a new one after its settings change
        self.kokoro = kokoro  # kokoro_client.KokoroClient (the natural words), or None: the Windows voice speaks them
        self._make_kokoro = make_kokoro or (lambda: build_kokoro(signals.event.emit))
        self.chatterbox = chatterbox  # chatterbox_client.ChatterboxClient (emotional words, when the card has room)
        self._make_chatterbox = make_chatterbox or (lambda: build_chatterbox(signals.event.emit))
        self.settings_store = settings_store or settings.Store(None)  # data/settings.json (None: kept nowhere)
        self.speaker = speaker or speech.Speaker(
            signals.event.emit, voice=config.SPEAK_VOICE, rate=config.SPEAK_RATE, volume=config.SPEAK_VOLUME,
            converter=rvc, source=[chatterbox, kokoro],
        )  # reads her chat replies aloud (speech.py): the emotional voice first, then the natural one
        self._speaking = False  # the microphone is muted because Teto is talking
        self._speech_error = None  # the last speech problem shown (shown once, not at every reply)
        session = getattr(engine, "session", None)
        self.store = getattr(session, "memory", None)  # memory.MemoryStore or None
        self.manager = getattr(session, "manager", None)  # models.ModelManager or None
        if self.manager is not None and hasattr(self.manager, "before_swap"):
            self.manager.before_swap = self.free_graphics_for_brain  # her brain always gets the graphics card
        self.stack = getattr(session, "stack", None)  # aistack.Stack (the AI team) or None
        self.inbox = notification_store if notification_store is not None else notifications.Store(None)
        self._unread = 0  # notifications you have not seen (the last time they were read)
        self._unread_shown = []  # the ids of the unread ones the page lists
        self._inbox_seen = None  # notifications.Store.signature() at the last read
        self._pulse = False  # the glow of the rail button: two reds, one after the other
        self._polls = 0
        self._notifications_filling = False
        self.fonts = choose_fonts()
        self.log_lines = []  # the transcript as plain text (Copy log)
        self.images = gui_core.theme_images()  # data/theme: her pictures for each mood ({} when there are none)
        self._list_microphones = microphones  # () -> [names] (gui_core.list_microphones), None: no picker list
        self.microphones = []  # what it found last
        self._hearing = False  # "hey Teto" was heard and she waits for the command
        self._question = None  # her open "Allow Teto to ...?" box, while there is one
        self._yes_needs_click = False  # that question could send, delete or spend: a spoken yes does not count
        self._voice_answers = False  # the listener can take a spoken yes / no (voice ID on)
        self._voice_after_job = False  # Voice was on when "Teach Teto your voice" started: switch it on again after
        self._mood = None  # the last state shown by the orb and the Home page
        self.setWindowTitle("Teto 2.0")
        self.resize(1180, 760)
        self.setMinimumSize(920, 600)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._home_page())
        self.pages.addWidget(self._chat_page())
        self.pages.addWidget(self._jobs_page())
        self.pages.addWidget(self._memory_page())
        self.pages.addWidget(self._models_page())
        self.pages.addWidget(self._stack_page())
        self.pages.addWidget(self._notifications_page())
        self.pages.addWidget(self._settings_page())

        root = QHBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._rail())
        root.addWidget(self.pages, 1)
        central = QWidget()
        central.setLayout(root)
        self.setCentralWidget(central)
        self.setStyleSheet(make_style(self.fonts))

        self.mode_now = getattr(session, "chat_mode", "auto")  # the chat model last reported by the engine
        self._busy_since = None  # when the running chat request started (None while idle)
        self._last_step = None  # the last "(step N)" line seen during this request
        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self.tick)
        self.inbox_clock = QTimer(self)  # makes the Notifications button glow and looks for new notifications
        self.inbox_clock.setInterval(INBOX_TICK_MS)
        self.inbox_clock.timeout.connect(self.inbox_tick)

        self.mode_buttons.get(self.mode_now, self.mode_buttons["auto"]).setChecked(True)
        self._show_voice(getattr(session, "current", "teto"), self.mode_now)
        self.show_page("Home")
        self.inbox_clock.start()
        signals.event.connect(self.on_event)
        self.add_line("(Enter sends, Shift+Enter makes a new line. The chips below put a command in the box.)")
        self.refresh_mood()
        icon_picture = self.images.get("icon") or self.images.get("idle")
        if icon_picture is not None:
            self.setWindowIcon(QIcon(str(icon_picture)))

    # -- the rail ------------------------------------------------------------------------------------
    def _rail(self):
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(216)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        top = QWidget()
        top.setObjectName("railTop")
        brand = QHBoxLayout(top)
        brand.setContentsMargins(14, 16, 12, 12)
        brand.setSpacing(10)
        self.avatar = gui_home.Mascot(46, bob=False, round_frame=True)
        self.avatar.set_image(gui_core.mood_image(self.images, "idle"))
        brand.addWidget(self.avatar)
        names = QVBoxLayout()
        names.setSpacing(0)
        title = _label(f'Teto <span style="color:{THEME["pink"]}">2.0</span>', "brand")
        title.setTextFormat(Qt.TextFormat.RichText)
        names.addWidget(title)
        names.addWidget(_label("on Dawid's PC", "brandsub"))
        brand.addLayout(names, 1)
        layout.addWidget(top)
        orb_row = QFrame()
        orb_row.setObjectName("orbRow")
        row = QHBoxLayout(orb_row)
        row.setContentsMargins(8, 6, 10, 6)
        row.setSpacing(8)
        self.orb = gui_home.Orb(30)
        row.addWidget(self.orb)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.orb_text = _label("", "orbText")
        self.orb_detail = _label("", "orbDetail")
        words.addWidget(self.orb_text)
        words.addWidget(self.orb_detail)
        row.addLayout(words, 1)
        orb_row.setToolTip("What Teto is doing right now")
        layout.addWidget(orb_row)
        layout.addSpacing(12)
        self.nav = {}
        group = QButtonGroup(rail)
        for name in PAGES:
            button = QPushButton(name)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setIcon(gui_icons.icon(name, dim=THEME["dim"], bright=THEME["text"]))
            button.setIconSize(QSize(gui_icons.SIZE, gui_icons.SIZE))
            button.clicked.connect(functools.partial(self.show_page, name))
            group.addButton(button)
            self.nav[name] = button
            layout.addWidget(button)
        layout.addStretch(1)
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        layout.addSpacing(10)
        self.mode = QPushButton()
        self.mode.setObjectName("modeButton")
        self.mode.setCheckable(True)
        self.mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode.setToolTip("Click to switch. Live: chat requests really click and type (risky steps still ask). "
                             "Dry run: they only describe. Jobs always act for real.")  # fmt: skip
        self.mode.clicked.connect(self.toggle_live)
        layout.addWidget(self.mode)
        self.mode_note = _label("", "railNote", wrap=True)
        layout.addWidget(self.mode_note)
        self._show_mode()
        self.status = _label("Loaded model: ...", "railNote", wrap=True)
        layout.addWidget(self.status)
        self.stop_button = QPushButton("■  Stop everything")
        self.stop_button.setObjectName("stop")
        self.stop_button.setToolTip("Stops the chat's desktop actions and ends every running job. "
                                    "Ctrl+Alt+Q or the mouse in the top-left corner work too.")  # fmt: skip
        self.stop_button.clicked.connect(self.stop_everything)
        layout.addWidget(self.stop_button)
        return rail

    def show_page(self, name):
        before = PAGES[self.pages.currentIndex()]
        self.pages.setCurrentIndex(PAGES.index(name))
        self.nav[name].setChecked(True)
        if before == "Notifications" and name != "Notifications":
            self.leave_notifications()
        if name == "Notifications":
            self.refresh_notifications()
        else:
            self.style_alert()
        if name == "Memory":
            self.refresh_memories()
        elif name == "Models" and not self._models_loaded:
            self.refresh_models()
        elif name == "AI Stacks":
            self.refresh_stack()
            self.refresh_stack_models()  # only reads: it asks LM Studio what is there, it starts no task

    def stop_everything(self):
        """The red button: desktop actions, every job, and the microphone."""
        self._stop_actions()
        if self.voice.stop() or self.voice_button.isChecked():
            self._voice_off()
            self.add_line("(voice listening is off)", "note")

    # -- Dry run / Live (Dawid 2026-10-23: "change into live mode button") ------------------------------------
    def toggle_live(self, *_):
        """The mode button in the rail. Going Live asks first; going back to Dry run never does."""
        wanted = not self.live
        if wanted and not ask_yes_no(self, "Live mode", "Switch to Live?\n\nChat requests (\"open notepad\", "
                                     "\"in opera, search ...\") will really click and type on this PC. Typing and "
                                     "risky steps still ask you first, and Stop everything / Ctrl+Alt+Q stop her."):  # fmt: skip
            self._show_mode()
            return
        setter = getattr(self.engine, "set_live", None)
        if setter is not None and not setter(wanted):
            self.add_line("(Teto is still working on a request: switch when she is done, or press Stop everything)",
                          "note")  # fmt: skip
            self._show_mode()
            return
        self.live = wanted
        self._show_mode()
        self.add_line("(Live: chat requests really click and type now)" if wanted else
                      "(Dry run: chat requests only describe what they would do)", "note")  # fmt: skip

    def _show_mode(self):
        self.mode.setChecked(self.live)
        self.mode.setText("Live" if self.live else "Dry run")
        if self.mode.property("live") != ("1" if self.live else "0"):
            self.mode.setProperty("live", "1" if self.live else "0")
            self.mode.style().unpolish(self.mode)
            self.mode.style().polish(self.mode)
        self.mode_note.setText("Chat requests really click and type. Click to go back to Dry run." if self.live
                               else "Chat requests only describe what they would do. Click to go Live.")  # fmt: skip
        self.setWindowTitle("Teto 2.0  ·  LIVE" if self.live else "Teto 2.0")

    def _stop_actions(self):
        self.engine.stop()
        self._stop_speech()
        stopped = self.runner.stop_all()
        for job_id in stopped:
            self.job_views[job_id].stopped_by_you = True
        if stopped:
            titles = ", ".join(gui_core.JOB_BY_ID[j].title for j in stopped)
            self.add_line(f"(stopped the jobs: {titles})", "note")

    # -- home page and the orb -------------------------------------------------------------------------
    def _home_page(self):
        self.home = gui_home.HomePage(open_page=self.open_from_home, toggle_voice=self.voice_from_home)
        return self.home

    def open_from_home(self, name):
        self.show_page(name)
        if name == "Chat":
            self.prompt.setFocus()

    def voice_from_home(self, *_):
        """The Home page's Start/Stop listening: exactly the Chat page's Voice button."""
        self.voice_button.click()

    def refresh_mood(self):
        """What Teto is doing now (gui_core.teto_state), shown by the orb, the Home page and her picture."""
        if not hasattr(self, "orb"):
            return None  # the window is still being built (the rail comes after the pages)
        voice_on = self.voice_button.isChecked()
        jobs = len(self.runner.running())
        state = gui_core.teto_state(voice_on=voice_on, hearing=self._hearing and voice_on,
                                    busy=getattr(self, "_busy_since", None) is not None, speaking=self._speaking, jobs=jobs,
                                    unread=self._unread)  # fmt: skip
        color = STATE_COLORS[state]
        label, detail = gui_core.state_text(state, jobs=jobs, unread=self._unread)
        self.orb.set_state(state, color)
        self.orb_text.setText(label)
        self.orb_detail.setText(detail)
        model = self.status.text().removeprefix("Loaded model:").strip()
        self.home.show_state(state, color, jobs=jobs, unread=self._unread, voice_on=voice_on, model=model,
                             hour=time.localtime().tm_hour, picture=gui_core.mood_image(self.images, state))  # fmt: skip
        self._mood = state
        return state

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
        self.voice_about = _label("", "small", wrap=True)  # two short lines rather than cut off next to the buttons
        top.addSpacing(10)
        top.addWidget(self.voice_about, 1)
        self.voice_button = QPushButton("Voice: off")
        self.voice_button.setCheckable(True)
        self.voice_button.setToolTip('Listen for "hey Teto" and run what you say after it. Off until you press it; '
                                     'the sound is understood on this PC and never leaves it.')  # fmt: skip
        self.voice_button.clicked.connect(self.toggle_voice)
        top.addWidget(self.voice_button)
        self.speak_button = QPushButton("Speak: on" if config.SPEAK else "Speak: off")
        self.speak_button.setCheckable(True)
        self.speak_button.setChecked(config.SPEAK)
        self.speak_button.setToolTip("Teto reads her chat answers aloud (with her real voice once it has loaded, "
                                     "until then a plain Windows voice). The microphone is muted while she talks.")  # fmt: skip
        self.speak_button.clicked.connect(self.toggle_speak)
        top.addWidget(self.speak_button)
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

    def choose_mode(self, mode):
        """Pick who answers chat: one voice for everything (Teto at the start), or auto (the router decides)."""
        if not self.engine.submit(f"/mode {mode}"):
            self.add_line("(wait for the current request before switching)", "note")
            self.mode_buttons[self.mode_now].setChecked(True)  # the click did not count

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

    # -- voice: "hey Teto" --------------------------------------------------------------------------------
    READY_TEXT = 'say: "hey Teto"'

    def start_voice(self):
        """Switch the microphone on as if the Voice button was pressed (the window does this at start)."""
        self.voice_button.setChecked(True)
        self.toggle_voice(True)

    def toggle_voice(self, checked):
        if not checked:
            self.voice.stop()
            self._voice_off()
            self.add_line("(voice listening is off)", "note")
            return
        set_args = getattr(self.voice, "set_args", None)
        if set_args is not None:
            set_args(voice_args())  # the Settings page may have changed them since the window opened
        problem = self.voice.start()
        if problem:
            self._voice_off()
            self.add_line(f"(voice: {problem})", "note")
            return
        self.voice_button.setText("Voice: starting...")
        self.voice_state.setText("starting the listener...")
        self.refresh_mood()

    def _voice_off(self):
        self.voice_button.setChecked(False)
        self.voice_button.setText("Voice: off")
        self.voice_state.setText("")
        self._hearing = False
        self._voice_answers = False
        self.refresh_mood()

    def on_voice(self, event):
        """What the listener process reports (voice_core events). The microphone's raw words never get here."""
        self._on_voice(event)
        hearing = event.get("event") in ("wake", "listening") and self.voice_button.isChecked()
        if hearing != self._hearing or event.get("event") in ("ready", "command"):
            self._hearing = hearing
            self.refresh_mood()

    def _on_voice(self, event):
        kind = event.get("event")
        if kind == "exit":
            if event.get("current", True) and self.voice_button.isChecked():
                tail = " | ".join(event.get("tail") or [])
                self._voice_off()
                self.add_line(f"[error] the voice listener stopped (code {event.get('code')}): {tail or 'no message'}")
            return
        if not self.voice_button.isChecked():
            return  # a late event from a listener that was switched off
        if kind == "loading":
            self.voice_state.setText("loading the speech model (the first time it downloads)...")
        elif kind == "ready":
            self.voice_button.setText("Voice: on")
            self.voice_state.setText(self.READY_TEXT)
            self.add_line(f"(voice on - microphone: {event.get('device', '?')}. Say \"hey Teto\", then a command; "
                          "\"stop\" ends what she is doing.)", "note")  # fmt: skip
            if event.get("voice_id"):
                self.add_line("(voice ID on: only your voice wakes her)", "note")
            self._voice_answers = bool(event.get("answers"))
            if self._voice_answers:
                self.add_line('(you can answer her "Allow Teto to ...?" box by saying yes or no)', "note")
        elif kind == "thinking":
            self.voice_state.setText("understanding...")
        elif kind == "wake":
            self.play()
            self.voice_state.setText("Teto is listening...")
        elif kind == "listening":
            self.voice_state.setText(f"Teto is listening ({event.get('seconds', 0):.0f} s)...")
        elif kind == "command":
            self.voice_state.setText(self.READY_TEXT)
            self.voice_command(str(event.get("text", "")).strip())
        elif kind == "timeout":
            self.voice_state.setText(self.READY_TEXT)
            self.add_line('(voice: I heard "hey Teto" but no command after it)', "note")
        elif kind == "ignored":
            self.voice_state.setText(self.READY_TEXT)
        elif kind == "answer":
            self.voice_answer(bool(event.get("yes")))
        elif kind == "error":
            self._voice_off()
            self.add_line(f"[error] voice: {event.get('message', 'unknown problem')}")

    def restart_voice(self):
        """Voice off and on again, with the settings in config now (a new microphone, a new speech model)."""
        self.voice.stop()
        self._hearing = False
        self.voice_button.setChecked(True)
        self.toggle_voice(True)

    # -- the microphone picker (Chat page; the Settings page has the same list) ----------------------------------
    def find_microphones(self, *_):
        """Ask the voice venv which microphones there are (in the background: it takes a second or two)."""
        if self._list_microphones is None:
            return
        self.mic_refresh.setEnabled(False)
        self.mic_refresh.setText("Looking...")
        finder = self._list_microphones
        gui_core.in_background(lambda: ("ok", finder()), self.signals.event.emit, "mics")

    def got_microphones(self, payload):
        self.mic_refresh.setEnabled(True)
        self.mic_refresh.setText("Find mics")
        if isinstance(payload, tuple) and payload[:1] == ("ok",):
            self.microphones = list(payload[1])
            self.fill_mic_box()
            self.settings_page.set_microphones(self.microphones)
            return
        problem = str(payload[0] if payload else "unknown problem").removeprefix("[error] ")
        self.add_line(f"(microphones: {problem})", "note")

    def fill_mic_box(self):
        """The picker: Windows default, every microphone found, and the saved one (marked when it is not found)."""
        wanted = config.VOICE_DEVICE
        chosen = gui_core.match_microphone(self.microphones, wanted)
        box = self.mic_box
        box.blockSignals(True)
        try:
            box.clear()
            box.addItem("Windows default microphone", "")
            for name in self.microphones:
                box.addItem(name, name)
            if wanted and chosen is None:
                chosen = str(wanted)
                box.addItem(f"{wanted}  (not found)" if self.microphones else chosen, chosen)
            box.setCurrentIndex(max(0, box.findData(chosen or "")))
        finally:
            box.blockSignals(False)

    def choose_microphone(self, index):
        value = self.mic_box.itemData(index) or ""
        current = config.VOICE_DEVICE or ""
        if value == current or (value and gui_core.match_microphone([value], current) == value):
            return  # what the setting picks already
        if not self.settings_page.save_one("VOICE_DEVICE", value):
            self.add_line(f"(the microphone was not saved: {self.settings_page.status.text()})", "note")
            self.fill_mic_box()
            return
        self.add_line(f"(microphone: {value or 'the Windows default'})", "note")

    def voice_command(self, text):
        if not text:
            return
        if voice_core.is_stop(text):  # no model needed: end whatever she is doing (the microphone stays on)
            self.add_line(f"You (voice) > {text}", "you")
            self._stop_actions()
            return
        if not self.engine.submit(text):
            self.add_line(f'(voice: still working on the last request, so I did not take "{text}")', "note")
            return
        self.add_line(f"You (voice) > {text}", "you")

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
                self.job_list.addItem(header)
            item = QListWidgetItem(job.title)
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
        if job.acts:
            layout.addWidget(_label(f"Acts for real: {job.acts}", "acts", wrap=True))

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
                        for choice in option.choices:
                            widget.addItem(choice.capitalize(), choice)
                        widget.setCurrentIndex(max(option.choices.index(option.default), 0))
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
        layout.addWidget(view.console, 1)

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
    def _answers_enabled(view, enabled):
        for widget in (view.answer, *view.answer_buttons.values()):
            widget.setEnabled(enabled)

    def _job_selected(self, item, _previous=None):
        job_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if job_id in self.job_views:
            self.job_stack.setCurrentWidget(self.job_views[job_id].page)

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
        item.setText(("●  " if running else "") + view.job.title)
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
            return
        view, code = self.job_views[job_id], payload.get("exit")
        view.started = None
        self._job_running(job_id, False)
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
        search.addWidget(self.memory_search, 1)
        search.addWidget(self.memory_search_button)
        layout.addLayout(search)

        self.memory_table = QTableWidget(0, 4)
        self.memory_table.setHorizontalHeaderLabels(["#", "Kind", "Memory", "Saved"])
        self.memory_table.verticalHeader().setVisible(False)
        self.memory_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.memory_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.memory_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.memory_table.horizontalHeader()
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column in (0, 1, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.memory_table, 1)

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
                           self.memory_add, self.memory_fix, self.memory_forget):  # fmt: skip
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

    def selected_memory(self):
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
        number = self.selected_memory()
        if self.store is None or number is None:
            self.memory_note.setText("Pick a memory in the list first.")
            return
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

    # -- Settings page -------------------------------------------------------------------------------
    def _settings_page(self):
        self.settings_page = gui_settings.SettingsPage(
            self.settings_store, confirm=lambda text: ask_yes_no(self, "Settings", text)
        )
        self.settings_page.saved.connect(self.settings_saved)
        self.settings_page.test_voice.connect(self.test_voice)
        return self.settings_page

    def settings_saved(self, changed):
        """Do now what a saved change needs: the speaking voice, her real voice, a note about the rest."""
        for key, attribute in SPEAKER_KEYS.items():
            if key in changed:
                setattr(self.speaker, attribute, getattr(config, key))
        for key, attribute in KOKORO_CLIENT_KEYS.items():
            if key in changed and self.kokoro is not None:
                setattr(self.kokoro, attribute, getattr(config, key))
        for key, attribute in CHATTERBOX_CLIENT_KEYS.items():
            if key in changed and self.chatterbox is not None:
                setattr(self.chatterbox, attribute, getattr(config, key))
        if any(key in changed for key in KOKORO_KEYS):
            self.restart_kokoro()
        if any(key in changed for key in CHATTERBOX_KEYS):
            self.restart_chatterbox()
        if any(key in changed for key in RVC_KEYS):
            self.restart_rvc()
        if "VOICE_DEVICE" in changed:
            self.fill_mic_box()
        if any(settings.BY_KEY[key].when == settings.VOICE_ON for key in changed) and self.voice_button.isChecked():
            self.add_line("(restarting the listener with the new settings...)", "note")
            self.restart_voice()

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

    # -- events from worker threads ------------------------------------------------------------------
    def on_event(self, kind, payload):
        if kind == "lines":
            for line in payload:
                self.add_line(line)
            self.speak_lines(payload)
        elif kind == "speech":
            self.on_speech(payload)
        elif kind == "rvc":
            self.on_rvc(payload)
        elif kind == "kokoro":
            self.on_kokoro(payload)
        elif kind == "chatterbox":
            self.on_chatterbox(payload)
        elif kind == "notice":
            self.add_line(payload, "note")
        elif kind == "state":
            self.apply_state(payload)
        elif kind == "confirm":
            self.ask(payload)
        elif kind == "job":
            self._job_event(payload)
        elif kind == "voice":
            self.on_voice(payload)
        elif kind == "models":
            self.models_text.setPlainText("\n".join(payload))
            self.models_button.setEnabled(True)
        elif kind == "stack":
            self.refresh_stack()
            if self.pages.currentIndex() == PAGES.index("AI Stacks"):
                self.refresh_stack_models()
        elif kind == "stackroster":
            self.fill_stack_models(payload)
        elif kind == "mics":
            self.got_microphones(payload)

    def apply_state(self, state):
        busy = state["busy"]
        for widget in (self.prompt, self.send_button, *self.mode_buttons.values(), *self.chips.values()):
            widget.setEnabled(not busy)
        if busy and self._busy_since is None:
            self._busy_since, self._last_step = time.monotonic(), None
        elif not busy:
            self._busy_since = None
        self._update_clock()
        self.busy.setText(gui_core.busy_text(0) if busy else "")
        self.mode_now = state.get("mode", "auto")
        button = self.mode_buttons.get(self.mode_now)
        if button is not None:
            button.setChecked(True)
        if state["persona"] in VOICES:
            self._show_voice(state["persona"], self.mode_now)
        if state["status"] is not None:
            self.status.setText(f"Loaded model: {state['status']}")
        self.refresh_mood()
        if not busy:
            self.prompt.setFocus()

    def ask(self, description):
        # Plain text: element names come from web pages, so a page could otherwise style the question.
        listening = self._voice_answers and self.voice_button.isChecked()
        risky = listening and voice_core.risky_for_voice(description)
        hint = ""
        if listening:
            hint = ('\n\n(Say "no" to refuse. A yes to this one needs a click: it could send, delete or spend.)'
                    if risky else '\n\n(or say "yes" / "no")')  # fmt: skip
            self.voice.send("ask")
        self._yes_needs_click = risky
        try:
            answer = ask_yes_no(self, "Teto asks", f"Allow Teto to {description}?{hint}", register=self._set_question)
        finally:
            if listening:
                self.voice.send("unask")
            self._yes_needs_click = False
        self.engine.bridge.answer(answer)

    def _set_question(self, box):
        self._question = box

    def voice_answer(self, yes):
        """A spoken yes / no (voice ID checked by the listener) while her question box is open."""
        box = self._question
        if box is None:
            return  # nothing is being asked: a late answer
        if yes and self._yes_needs_click:
            self.add_line("(you said yes, but that one needs a click: it could send, delete or spend)", "note")
            return
        self.add_line(f"(you answered {'yes' if yes else 'no'} by voice)", "note")
        button = QMessageBox.StandardButton.Yes if yes else QMessageBox.StandardButton.No
        box.done(_button_value(button))

    def closeEvent(self, event):
        running = self.runner.running()
        if running:
            titles = ", ".join(gui_core.JOB_BY_ID[j].title for j in running)
            if not ask_yes_no(self, "Close Teto", f"Still running: {titles}. Closing the window ends them. Close?"):
                event.ignore()
                return
            self.runner.stop_all()
        self.engine.stop()
        if self.stack is not None:
            self.stack.close()
        self.speaker.stop()
        if self.rvc is not None:
            self.rvc.stop()
        if self.kokoro is not None:
            self.kokoro.stop()
        if self.chatterbox is not None:
            self.chatterbox.stop()
        self.voice.stop()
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
        app_index=apps.AppIndex(),  # "open spotify" starts the installed app (apps.py)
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
    stack = aistack.Stack(model_manager.chat, emit=emit)  # the AI team (aistack.py); its worker starts with the 1st task
    session = Session(
        controller,
        lambda name: agents.get_agent(name, chat=model_manager.chat),
        dry_run=not live,
        manager=model_manager,
        notify=lambda text: emit("notice", text),  # e.g. "(taking that as a browser task...)", at once
        memory=store,
        tools=toolbox.build_registry(store),
        stack=stack,
    )
    session.use_default_mode()  # Teto answers chat from the start (config.CHAT_MODE)
    engine = gui_core.Engine(
        session, desk, bridge, emit, status=model_manager.loaded_summary
    )
    return engine, desk


def build_rvc(emit):
    """Her real voice (rvc_client.py), or None when it is switched off in config.py."""
    if not config.SPEAK_RVC:
        return None
    root = Path(__file__).resolve().parent
    return rvc_client.RvcClient(
        emit, root=root, model=root / config.RVC_MODEL, index=root / config.RVC_INDEX, device=config.RVC_DEVICE,
        f0=config.RVC_F0, pitch=config.RVC_PITCH, index_rate=config.RVC_INDEX_RATE,
        rms_mix_rate=config.RVC_RMS_MIX, protect=config.RVC_PROTECT, steady_pitch=config.RVC_STEADY_PITCH,
        fix_squeaks=config.RVC_FIX_SQUEAKS, pitch_ceiling=config.RVC_PITCH_CEILING,
    )  # fmt: skip


def build_kokoro(emit):
    """Her natural voice (kokoro_client.py), or None when it is switched off in config.py."""
    if not config.SPEAK_KOKORO:
        return None
    root = Path(__file__).resolve().parent
    return kokoro_client.KokoroClient(
        emit, root=root, model=root / config.KOKORO_MODEL, voices=root / config.KOKORO_VOICES,
        voice=config.KOKORO_VOICE, speed=config.KOKORO_SPEED, fade=config.KOKORO_END_FADE,
        say_as=config.KOKORO_SAY_AS,
    )  # fmt: skip


def build_chatterbox(emit):
    """Her emotional voice (chatterbox_client.py), or None when it is switched off in config.py."""
    if not config.SPEAK_CHATTERBOX:
        return None
    root = Path(__file__).resolve().parent
    return chatterbox_client.ChatterboxClient(
        emit, root=root, python=config.CHATTERBOX_PYTHON, reference=root / config.CHATTERBOX_REFERENCE,
        hf_home=config.CHATTERBOX_HF_HOME, exaggeration=config.CHATTERBOX_EXAGGERATION, cfg=config.CHATTERBOX_CFG,
        min_free_gb=config.CHATTERBOX_MIN_FREE_GB, idle_minutes=config.CHATTERBOX_IDLE_MINUTES,
        say_as=config.KOKORO_SAY_AS,
    )  # fmt: skip


def _main(argv):
    live = "--live" in argv
    store = settings.Store()  # made before the saved values are applied: it remembers config.py's defaults
    notes = store.use_saved()  # data/settings.json (the Settings page) into config, before anything reads it
    app = QApplication(sys.argv[:1])
    signals = Signals()
    try:
        engine, desk = build_engine(signals.event.emit, live=live)
    except hands.HandsError as exc:
        print(f"[error] {exc}")
        return 1
    with desk:
        runner = gui_core.JobRunner(
            signals.event.emit,
            on_finish=automemory.job_hook(getattr(engine.session, "memory", None), lambda job_id: gui_core.JOB_BY_ID[job_id].title),
        )  # every finished job leaves a short note in her memory (automemory.py)
        window = MainWindow(engine, signals, live=live, runner=runner, rvc=build_rvc(signals.event.emit),
                            kokoro=build_kokoro(signals.event.emit), chatterbox=build_chatterbox(signals.event.emit),
                            settings_store=store, notification_store=notifications.Store(),
                            microphones=gui_core.list_microphones)  # fmt: skip
        for note in notes:
            window.add_line(f"(settings: {note})", "note")
        window.show()
        window.find_microphones()  # in the background: the picker fills in a second or two
        engine.refresh()
        if config.VOICE_AUTOSTART:
            window.start_voice()
        if config.SPEAK and window.kokoro is not None:
            window.start_kokoro()
        if config.SPEAK and window.rvc is not None:
            window.start_rvc()
        if config.SPEAK and window.chatterbox is not None and window.rvc is None:
            window.start_chatterbox()  # with RVC on, it starts when RVC is ready (on_rvc), so RVC gets its memory first
        return app.exec()


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
