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

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QPushButton,
    QStackedWidget,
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
import episodes
import gui_core
import gui_home
import gui_icons
import gui_settings  # noqa: F401 - the tests reach gui.gui_settings
import hands
import kokoro_client
import models
import notifications
import picker
import rvc_client
import settings
import speech
import toolbox
import webcontrol
from gui_chat import ChatMixin
from gui_common import (
    INBOX_TICK_MS,
    PAGES,
    STATE_COLORS,
    THEME,
    VOICES,
    Signals,
    WheelGuard,
    _label,
    ask_yes_no,
    choose_fonts,
    make_style,
)
from gui_jobs import JobsMixin
from gui_memory import MemoryMixin
from gui_models import ModelsMixin
from gui_notifications import NotificationsMixin
from gui_settings_page import SettingsPageMixin
from gui_speech import SpeechMixin
from gui_stack import StackMixin
from gui_voice import VoiceMixin, play_wake_sound, voice_args
from main import Session, _open_memory


class MainWindow(
    ChatMixin, SpeechMixin, VoiceMixin, JobsMixin, MemoryMixin, NotificationsMixin, ModelsMixin, StackMixin,
    SettingsPageMixin, QMainWindow,
):  # the shell: rail, pages, Dry run / Live, Home glue and the events; every page's methods live in gui_<page>.py
    def __init__(self, engine, signals, *, live, runner=None, voice=None, play=None, speaker=None, rvc=None,
                 settings_store=None, make_rvc=None, kokoro=None, make_kokoro=None, chatterbox=None,
                 make_chatterbox=None, notification_store=None, microphones=None):  # fmt: skip
        super().__init__()
        self.engine = engine
        self.signals = signals
        self.live = live
        self.wheel_guard = WheelGuard(self)  # the mouse wheel scrolls pages, not unclicked fields (watch() below)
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
        self.wheel_guard.watch(self)  # every page's fields, once; show_page() adds ones made later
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
        self.wheel_guard.watch(self.pages.currentWidget())  # fields made since the page was built, too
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
        self.chat_face.set_state(state)
        self.orb_text.setText(label)
        self.orb_detail.setText(detail)
        model = self.status.text().removeprefix("Loaded model:").strip()
        self.home.show_state(state, color, jobs=jobs, unread=self._unread, voice_on=voice_on, model=model,
                             hour=time.localtime().tm_hour, picture=gui_core.mood_image(self.images, state))  # fmt: skip
        self._mood = state
        return state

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
        self.show_think()  # /think typed in the box changes the button too
        if state["status"] is not None:
            self.status.setText(f"Loaded model: {state['status']}")
        self.refresh_mood()
        if not busy:
            self.prompt.setFocus()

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
        chatlog=episodes.ChatLog() if store is not None else None,  # the chat survives a restart (episodes.py)
        chat=model_manager.chat,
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
