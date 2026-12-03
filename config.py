"""config.py - settings only. No prompts, no secrets, no hardcoded screen sizes."""
import os

# LM Studio's OpenAI-compatible server (Developer tab -> Start Server).
BASE_URL = os.environ.get("TETO_LLM_URL", "http://localhost:1234/v1")
API_KEY = "lm-studio"  # LM Studio ignores the key; the header just has to exist.

# Persona alias -> substrings to look for in the model ids LM Studio reports.
# Exact ids always win, so llm.chat(model="qwen-miku") works too.
# Exact ids first: LM Studio also lists the MTP drafters ("teto@?", "old teto@?"), so a bare "teto" could match one of
# those or the old model ("gemma" is the last resort; no drafter id has it). Teto = Gemma 4 26B A4B since 2026-11-09 (Dawid: "switch and make teto do everything but keep
# miku in for chatting"); the old Gemma 4 E4B stays installed as the fallback.
MODEL_ALIASES = {
    "teto": ["teto@q4_k_m", "old teto@q5_k_m", "gemma"],
    "miku": ["qwen-miku", "miku"],
    "neru": ["neru"],
    "ese-ai": ["ese-gf"],
}

# Seconds. Neru is a 38 GB model: the first call may include a cold load.
TIMEOUT_DEFAULT = 60
# teto: her first call after a load includes ~25 s of loading + reading a long prompt partly on the processor.
TIMEOUT_BY_ALIAS = {"neru": 300, "miku": 120, "chibi-miku": 120, "teto": 120, "ese-ai": 300}

# Short names Teto may open in your browser ("open soundcloud"). Add your own.
SITES = {
    "youtube": "https://www.youtube.com",
    "soundcloud": "https://soundcloud.com",
    "github": "https://github.com",
    "twitch": "https://www.twitch.tv",
    "claude": "https://claude.ai",
    "instagram": "https://www.instagram.com",
    "wikipedia": "https://en.wikipedia.org",
}

# A window whose title ends with one of these is treated as a browser ("go to youtube").
BROWSER_HINTS = ("Opera", "Google Chrome", "Microsoft Edge", "Mozilla Firefox", "Brave")

# Control's second tier: when no element name matches, this model picks one from a list.
# "teto" is already loaded for chat, so it avoids a 16-24 s model swap.
# This is the model for what you type in chat (single clicks, chains). It is the chat model, so no swap.
# Inside an autopilot run the picker uses AGENT_MODEL instead (control.ask_picker): no swap mid-run.
PICKER_MODEL = "teto"
# Ask before clicking something the model picked (it is right ~93% of the time, not 100%).
CONFIRM_AI_PICKS = True

# Model manager: how long a model swap takes on 8 GB VRAM. These are first guesses used
# until a real swap has been measured (the manager learns from your actual calls).
SWAP_SECONDS_DEFAULT = 20
SWAP_SECONDS_BY_ALIAS = {"neru": 90}  # 38 GB model: a guess, the real number replaces it

# Autonomy. Safe actions run by themselves, slightly dangerous ones ask (see policy.py).
# Set AUTO_APPROVE_SAFE = False to get a confirmation for every type/press/open again.
AUTO_APPROVE_SAFE = True
# Dawid 2026-10-26: "allow her to use apps like normal" -> "normal keys + clicks (except core system apps, VS Code)".
# In an ordinary desktop app (not a browser, not a messaging/login/bank window, not an editor with a terminal, a shell, a
# system tool or an installer: policy.PROTECTED_APP) a click the AI only guessed and everyday keys (Enter, Space,
# Backspace, Ctrl+S/Z/Y/A/C/V/X/N/B/I/U) run without asking. Destructive or outgoing buttons and typing outside search
# boxes still ask.
NORMAL_APPS_TRUSTED = True
# Sites where you allowed messaging without popups (Dawid, 2026-10-13): clicking and typing a
# message run by themselves. Only the real address counts (the Teto browser knows it; a desktop
# window title like "Instagram - Opera" does not), and log-in pages, password fields, long text,
# Enter in a message box and Send / Post / Call / Follow buttons still ask (see policy.py).
TRUSTED_SITES = ("instagram.com", "youtube.com")
CHAIN_MAX_STEPS = 8  # a request may become at most this many steps
CHAIN_MAX_SECONDS = 120  # a chain stops after this long
CHAIN_RETRIES = 2  # extra tries for a step whose target is not on screen yet (page loading)
CHAIN_RETRY_WAIT = 2.0  # seconds between those tries
PAGE_LOAD_WAIT = 2.0  # pause after opening a site, before the next step

# Autopilot (/agent <goal>): look at the screen, do one step, look again, until done.
# Since 2026-11-09 the agent is Teto herself (Gemma 4 26B A4B), so chat, picker and agent are ONE model: no 15-40 s
# swap any more. Measured 2026-11-09: Wikipedia live 11/12 at ~60 s per question (chibi-miku 10/12 at ~43 s); picking
# from the element list 100/104 with no wrong click (chibi-miku 96/104, 4 wrong). chibi-miku stays installed.
AGENT_MODEL = "teto"
AGENT_MAX_STEPS = 15
AGENT_MAX_SECONDS = 240
AGENT_SETTLE = 0.8  # seconds to let the screen update after each step, before looking again
AGENT_MAX_ELEMENTS = 150  # element names shown to the model per turn
AGENT_SHOW_VIEW = bool(os.environ.get("TETO_DEBUG_VIEW"))  # print what the model sees (private!)
# Steps the request and the screen already decide are taken without asking the model (13-28 s
# each on this PC): "go to <the one site named>" first, typing the named message into a message
# box that has focus, and stopping once it is typed when you said not to send. See autopilot.forced_step.
AGENT_FAST_PATHS = True

# "in opera, <anything>" is a desktop request when the name is one of these (see router.py).
KNOWN_WINDOWS = (
    "opera", "opera gx", "chrome", "google chrome", "edge", "microsoft edge", "firefox", "brave",
    "browser", "my browser", "vs code", "vscode", "visual studio code", "explorer",
    "file explorer", "settings", "notepad", "spotify", "discord",
)

# Teto's own screen (monitors.py; Dawid 2026-10-23: "make teto workspace in screen 2 always"): she sees, clicks and
# types only there, and moves her browser and the apps she opens there. "second" = the monitor that is not the main
# one (the main one when there is only one), "primary" = the main one, or part of a monitor id ("BNQ"), or a number.
WORK_SCREEN = "second"
WORK_SCREEN_MOVE_WINDOWS = True  # put windows she starts or is told to use ("in spotify, ...") on her screen, maximised

# Starting installed apps by name (apps.py): "open spotify" when no button called that is on screen.
APPS_ENABLED = True
APPS_CACHE_SECONDS = 600  # how long the list of installed apps is kept before it is read again
APPS_LIST_TIMEOUT = 20  # seconds PowerShell may take to list them
APPS_FUZZY_CUTOFF = 0.8  # spelling-alike names ("spotfy") are only started after you say yes
APPS_LAUNCH_WAIT = 8.0  # seconds to wait for the app's window after starting it
APPS_LAUNCH_POLL = 0.5
# What people say -> the Start menu name (compared after lower-casing).
APP_ALIASES = {
    "vs code": "visual studio code", "vscode": "visual studio code", "code": "visual studio code",
    "chrome": "google chrome", "edge": "microsoft edge", "calc": "calculator", "explorer": "file explorer",
    "word": "microsoft word", "excel": "microsoft excel", "powerpoint": "microsoft powerpoint",
    "opera": "opera gx",
}  # fmt: skip

# Windows that are Teto herself: keys typed while one of these is in front would go into her.
OWN_WINDOW_TITLES = ("Teto 2.0",)

# After a step that can change the page (go to, click, Enter...), the autopilot waits until the
# element list stops growing before it asks the model what to do next.
AGENT_SETTLE_TRIES = 4  # extra looks at the screen, at most
AGENT_SETTLE_POLL = 1.5  # seconds between those looks
# The Teto browser's controller already waits for a click or "go to" to load (web.wait_after_action,
# web.go_to), so the autopilot adds no fixed pause there and looks again sooner (about 2-3 s per step).
AGENT_BROWSER_SETTLE_POLL = 0.5
AGENT_BROWSER_SETTLE_TRIES = 6
AGENT_MAX_WAITS = 3  # the model may say "wait" this many times in a row
AGENT_WAIT_SECONDS = 2.5
AGENT_UIA_TIMEOUT = 6.0  # seconds the autopilot may spend reading one window (web pages are big)
AGENT_UIA_MAX_NODES = 5000

# The separate "Teto browser": its own Opera profile, started with a debugging port that only
# this PC can reach (127.0.0.1). Teto reads and drives web pages through it (cdp.py, webpage.py).
BROWSER_PORT = 9222
BROWSER_TIMEOUT = 10.0  # seconds to wait for the browser to answer one request
BROWSER_LOAD_TIMEOUT = 15.0  # seconds to wait for a page to finish loading after "go to"
# What "in <name>, ..." can mean for the autopilot: the Teto browser (not your everyday Opera).
BROWSER_WINDOW_NAMES = (
    "opera", "opera gx", "browser", "my browser", "web browser", "teto browser", "the teto browser",
)  # fmt: skip
BROWSER_SETTLE_TIMEOUT = 5.0  # seconds to let a page finish loading after a click or key
BROWSER_NAV_GRACE = 0.6  # seconds to see whether a click or key starts loading a new page

# Long-term memory (memory.py): a local SQLite file, git-ignored. What you ask to keep, plus the short automatic
# notes below (automemory.py, asked for by Dawid 2026-10-18); every note has a number and can be forgotten.
MEMORY_ENABLED = True
MEMORY_RECALL = 3  # memories you asked to keep that are added to a chat message's prompt when its words match (0 = never)
MEMORY_RECALL_AUTO = 1  # plus this many automatic notes (earlier chats, jobs, Instagram chats) when they match (0 = never)
MEMORY_AUTO_CHAT = True  # after every chat answer: a short note of what was said
MEMORY_AUTO_JOBS = True  # when a job started from the window ends: what ran and how it ended
MEMORY_AUTO_SOCIAL = ("Instagram",)  # auto-chat runs that leave one very short summary ("WhatsApp" can be added; () = off)
MEMORY_AUTO_KEEP = 200  # the oldest automatic notes beyond this many are deleted (your own memories are never trimmed)
MEMORY_EXPIRE_DAYS_AUTO = 14  # an automatic note that no chat prompt used for this many days is deleted (0 = never)
MEMORY_EXPIRE_DAYS_OWN = 0  # the same for what YOU asked her to keep; 0 = never (set 14 if you want those to expire too)

# Tools that run without a model (toolbox.py). Permissions: "none" (calculator, time),
# "read" (files inside FILE_ROOTS), "memory" (long-term memory). Remove one to switch it off.
TOOL_PERMISSIONS = ("none", "read", "memory")
TOOLS_DISABLED = ()  # tool names to switch off, e.g. ("find", "read_file")
FILE_ROOTS = ()  # folders the file tools may read; empty = the Teto project folder only

# Who answers chat when Teto starts: "teto" (only Teto, the true default), "miku", "neru", or "auto" (Teto, and code
# talk goes to Miku by itself). The window's buttons and /mode change it for the running session.
CHAT_MODE = "teto"

# Voice: say "hey Teto" and a command (voice_worker.py in its own venv, built by setup_voice.py). Off until the
# Voice button in the window is pressed; the microphone is only open while it is on. Sound stays on this PC.
VOICE_MODEL = "base"  # speech model: "tiny" (fastest), "base", "small" (best of the three, slower)
VOICE_LANGUAGE = "en"  # what you speak to Teto: "en", "pl", ... or "auto"
VOICE_AUTOSTART = True  # the window starts listening as soon as it opens (the Voice button switches it off)
VOICE_DEVICE = "C920"  # microphone: part of its name (the HD Pro Webcam C920), an index, or None = the Windows default
# Voice ID (Dawid 2026-10-24: "only my voice wakes her"): with his voice print, a call or a command counts only in
# his voice, in any language. Jobs > Voice > "Teach Teto your voice" (setup_voice_id.py) makes the voice print.
VOICE_ID = True  # off, or no voice print yet: the English-only guess above decides, as before
VOICE_ID_MIN = 0.0  # the voice match a call needs (0 to 1); 0 = the one worked out from his own samples
VOICE_ID_PROFILE = "data/voice_id.json"  # numbers that describe his voice (git-ignored, never sound)
VOICE_ID_MODEL = "voice_models/speaker/wespeaker_en_voxceleb_resnet34.onnx"  # the speaker model (git-ignored)
VOICE_ANSWERS = True  # say "yes" / "no" (only his voice, needs voice ID) instead of clicking her "Allow Teto to ...?" box
VOICE_WAIT = 8.0  # seconds a lone "hey Teto" waits for the command
VOICE_ENGLISH_ONLY = True  # a sentence that sounds like Vietnamese never wakes her (like "Hey Google": the English phrase only)
VOICE_NEEDS_HEY = True  # False: "Teto, open notepad" works too (more false alarms when you talk about her)

# Teto talks (speech.py): her chat replies are read aloud with the voice that comes with Windows (no install). Her
# real Teto voice (RVC) will replace it later. The microphone is muted while she talks, so she does not hear herself.
SPEAK = True  # the window starts with "Speak: on" (the Speak button switches it)
SPEAK_VOICE = "Zira"  # part of an installed Windows voice name (Zira is the female US voice); "" = the Windows default
SPEAK_RATE = 1  # -10 (slow) .. 10 (fast)
SPEAK_VOLUME = 100  # 0 .. 100

# Her real Teto voice (rvc_client.py -> rvc_worker.py in .venv_rvc, built once with  python setup_rvc.py ). The Windows
# voice speaks, RVC turns it into the Teto voice on the graphics card (about a third of a second per sentence once
# loaded; loading takes about half a minute, the plain voice speaks until then or when anything goes wrong).
SPEAK_RVC = True  # False = plain Windows voice only (no model is loaded, no graphics memory is used)
RVC_MODEL = "voice_models/teto_utau.pth"  # her voice model and its index (both stay on this PC, git ignores the folder)
RVC_INDEX = "voice_models/teto_utau.index"  # trained on the official Teto voicebanks (2026-10-20); the old one is voice_models/teto.pth + teto.index
RVC_DEVICE = "auto"  # "auto" (graphics card if it has room, else the processor), "cpu" or "cuda:0"
RVC_PITCH = 0  # half tones up (+) or down (-); the Windows voice is female, so 0 is usually right
RVC_F0 = "rmvpe"  # pitch finder: "rmvpe" (best), "harvest", "crepe", "pm" (fastest)
RVC_INDEX_RATE = 0.5  # 0..1: how much of her recorded voice colour is mixed in (higher = more Teto, more artefacts)
RVC_RMS_MIX = 0.25  # 0..1: 0 keeps the loudness of the spoken words (quiet breaths and sentence ends stay quiet), 1 uses her own
RVC_PROTECT = 0.33  # 0..0.5: below 0.5 keeps more of the spoken breaths and consonants (0.5 = OFF, 0.33 = the library's)
RVC_STEADY_PITCH = True  # repair the pitch finder's mistakes (octave jumps, blips on breaths and croaks) before converting
RVC_FIX_SQUEAKS = False  # after converting: where she whistles over a breath or "s"/"h", the spoken sound is put back
# (off: Dawid heard Emma's voice sneak in through it - "the old way is better")
RVC_PITCH_CEILING = 0  # Hz, 0 = off: notes above this are softly held down (her model was trained on a limited sung
# range, so very high emotional notes glitch); Dawid liked 380 for very emotional speech, off for lively

# Her natural speaking voice (Dawid, 2026-10-19: "i would like a better thing than zira ... kokoro"): kokoro_client.py ->
# kokoro_worker.py in .venv_kokoro, built once with  python setup_kokoro.py . Kokoro (offline, English, on the processor,
# nothing leaves this PC) speaks the words with natural rhythm instead of the Windows voice above; RVC then makes it the
# Teto voice. The Windows voice stays as the fallback (still loading, not installed, crashed).
SPEAK_KOKORO = True  # False = the Windows voice speaks the words (no Kokoro process is started)
KOKORO_MODEL = "voice_models/kokoro-v1.0.onnx"  # the two model files (setup_kokoro.py downloads them; git ignores the folder)
KOKORO_VOICES = "voice_models/voices-v1.0.bin"
KOKORO_VOICE = "bf_emma"  # af_heart, af_bella, af_nicole, af_sarah, af_sky ... (a = American, b = British; f = female)
KOKORO_SPEED = 1.0  # 0.5 (slow) .. 2.0 (fast)
KOKORO_END_FADE = 0.3  # seconds: the end of each sentence fades out (its croak and breath would squeak/gurgle in RVC)
# Words Kokoro reads the English way but should say differently: the word -> a spelling that sounds right (whole words,
# any case). Dawid, 2026-10-19: "dawid sounds like down wit".
KOKORO_SAY_AS = {"Dawid": "David"}  # Dawid 2026-10-20: "just put david" (the Teto voice fixes the rest)

# Her emotional speaking voice (chatterbox_client.py -> chatterbox_worker.py in its own venv, made 2026-10-20 outside
# the repo). It copies the reference clip (Kokoro's Emma) and speaks with emotion; RVC then makes it Teto. It needs
# about 4 GB of graphics memory, so it only runs when the card has room (not next to a loaded LM Studio model; it is
# stopped before LM Studio loads one) and Kokoro speaks whenever it cannot.
SPEAK_CHATTERBOX = True
CHATTERBOX_PYTHON = "C:/dev/voice_training/chatterbox/venv/Scripts/python.exe"
CHATTERBOX_HF_HOME = "C:/dev/voice_training/chatterbox/hf"  # its model files (downloaded once; offline after that)
CHATTERBOX_REFERENCE = "voice_models/emma_reference.wav"  # 5-10 s of the voice to copy (git ignores the folder)
CHATTERBOX_EXAGGERATION = 0.7  # emotion: 0.5 calm, 0.7 lively (Dawid's pick), 1.0 very emotional
CHATTERBOX_CFG = 0.3  # pace: lower is slower and more expressive
CHATTERBOX_MIN_FREE_GB = 4.5  # it only starts with this much graphics memory free
CHATTERBOX_IDLE_MINUTES = 10.0  # it gives its memory back after this long without a sentence (0: never)

# AI Stacks (aistack.py, the AI Stacks page of the window; Dawid, 2026-10-18): a team of models, coordinated by code.
# Teto talks to you and does the normal work, Neru takes the hard tasks (Miku only chats since 2026-11-09). The page can change the routes, switch models
# off and set "ask first"; those choices are kept in data/aistack.json and win over the defaults below.
STACK_CONTROLLER = "teto"  # shown as the coordinator (the rules themselves are code, not a model)
STACK_ROSTER = {  # the models of the team: a name from MODEL_ALIASES (or an exact LM Studio id) and what it is for
    "teto": "Talks with you and does the work: small and normal tasks, coding, second opinions.",
    "neru": "Heavy debugging and hard reasoning. A big model: slow to load.",
}
STACK_ROUTES = {"easy": "teto", "medium": "teto", "hard": "neru"}  # which model takes which difficulty
STACK_ASK_FIRST = ("neru",)  # models that are only used after your explicit yes (a slow load, ~90 s)
STACK_REVIEW = "hard"  # second opinion from another model: "off", "hard" (hard tasks only) or "all"
STACK_MAX_ATTEMPTS = 3  # answers tried per task (escalating to a stronger tier each time the answer is not good)
STACK_RETRIES = 1  # extra tries of one model call that failed (timeout, server error) before another model is used
STACK_TEMPERATURE = 0.3
STACK_MAX_TOKENS = {"easy": 700, "medium": 2048, "hard": 4096}
STACK_HISTORY = 50  # finished tasks kept in memory
