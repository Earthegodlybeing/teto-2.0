"""settings.py - what you can change on the Settings page of the window, kept in data/settings.json.

config.py keeps the defaults. data/settings.json (git-ignored, like the memory) only holds the values you changed.
They are put into the config module when Teto starts: gui.py, main.py and the chat jobs (run_whatsapp.py,
run_instagram.py) call Store.use_saved() before they build anything, so all code that reads config.X sees them.
Every value is checked against its definition below: unknown names, wrong types and values out of range are
skipped with a note, and a broken file never stops Teto (the defaults stay).

Some settings work as soon as you press Save (the code reads them every time), others when Teto starts again or
when the voice is switched on again: Setting.when says which, and the page shows it.

    store = Store()                 # data/settings.json, and the defaults from config.py as they are now
    notes = store.use_saved()       # put the saved values into config (call once, at start)
    store.save({"SPEAK_RATE": 2})   # keep it (only values that differ from the defaults are written)

Manual check:  python settings.py      (shows the file and what it would change; changes nothing)
"""
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

PATH = Path(__file__).parent / "data" / "settings.json"

NOW = "now"  # the code reads it every time: Save is enough
NEXT_START = "next start"  # read once when Teto starts
VOICE_ON = "voice on"  # the microphone listener reads it when Voice is switched on
RVC_RELOAD = "rvc reload"  # Save reloads her real voice with it (about half a minute)
WHEN_TEXT = {
    NOW: "works at once",
    NEXT_START: "after a restart of Teto",
    VOICE_ON: "restarts the listener",
    RVC_RELOAD: "reloads her real voice (about half a minute)",
}

_SITE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
# "co.uk" or "com.pl" would trust EVERY site that ends with it (policy.trusted_site also matches subdomains).
_SHARED_ENDINGS = frozenset({"co", "com", "org", "net", "gov", "edu", "ac", "or", "ne", "go", "gob", "nic", "info"})
MAX_TEXT = 120
MAX_SITES = 12


class SettingsError(ValueError):
    """A value that does not fit its setting."""


@dataclass(frozen=True)
class Setting:
    key: str  # the name in config.py
    section: str
    label: str
    kind: str  # "bool", "int", "float", "choice", "text", "sites" or "multi"
    help: str = ""
    low: float | None = None
    high: float | None = None
    choices: tuple = ()  # "choice": (value, shown text) pairs; "multi": the names that may be ticked
    when: str = NOW
    step: float = 1  # "float": the step of the spin box
    empty_is_none: bool = False  # "text": an empty box means None (for example the Windows default microphone)


SECTIONS = ("Chat", "Safety", "Teto speaking", "Listening (hey Teto)", "Memory", "Steps and limits")

SETTINGS = (
    Setting("CHAT_MODE", "Chat", "Who answers chat when Teto starts", "choice",
            "The buttons on the Chat page change it for the running session.",
            choices=(("teto", "Teto only"), ("auto", "Auto: Teto, code talk goes to Miku"), ("miku", "Miku only"),
                     ("neru", "Neru only (a big model, slow to load)")), when=NEXT_START),
    Setting("TIMEOUT_DEFAULT", "Chat", "Seconds to wait for a model answer", "int",
            "Teto's usual limit; Miku and Neru have their own longer ones for their first, slow load.", 10, 600),
    Setting("AUTO_APPROVE_SAFE", "Safety", "Safe actions run without asking", "bool",
            "Off: every typing, key press and opening asks first. Sending, deleting, logging in and payments always "
            "ask either way."),
    Setting("NORMAL_APPS_TRUSTED", "Safety", "Use normal apps without asking (guessed clicks, everyday keys)", "bool",
            "In an ordinary desktop app, a click the AI guessed and keys like Enter, Space, Backspace and Ctrl+S/Z/C/V "
            "do not ask. Browsers, messaging and login windows, VS Code and other editors with terminals, shells, system "
            "tools and installers always ask, and so do send, delete and payment buttons."),
    Setting("CONFIRM_AI_PICKS", "Safety", "Ask before clicking what the AI only guessed", "bool",
            "When no name matches, a model picks the element (right about 93 % of the time, not always)."),
    Setting("TRUSTED_SITES", "Safety", "Sites where she may type a message without asking", "sites",
            "Comma separated, like instagram.com, youtube.com. Pressing Send, log-in pages and password fields "
            "still ask on these sites."),
    Setting("APPS_ENABLED", "Safety", "Start installed apps by name (\"open notepad\")", "bool",
            "Shells, admin tools and installers always ask first."),
    Setting("WORK_SCREEN", "Safety", "Teto's screen (where she sees, clicks and types)", "choice",
            "Her browser and the apps she opens go there too, so your main screen stays yours.",
            choices=(("second", "Screen 2 (the other monitor)"), ("primary", "The main screen"))),
    Setting("WORK_SCREEN_MOVE_WINDOWS", "Safety", "Move the windows she works in to her screen", "bool",
            "Apps she starts and windows you name (\"in spotify, ...\") are moved there and maximised."),
    Setting("SPEAK", "Teto speaking", "Speak answers aloud when Teto starts", "bool",
            "The Speak button on the Chat page switches it for the running session.", when=NEXT_START),
    Setting("SPEAK_KOKORO", "Teto speaking", "Natural voice for the words (Kokoro)", "bool",
            "English, runs on the processor, nothing leaves this PC. Off: the Windows voice speaks the words, which "
            "sounds more robotic. Needs setup_kokoro.py once."),
    Setting("KOKORO_VOICE", "Teto speaking", "Natural voice", "choice",
            "Which Kokoro voice speaks. The Teto voice is made from it, so pitch may need a new tuning below.",
            choices=(("af_heart", "Heart (warm, the best rated)"), ("af_bella", "Bella (bright)"),
                     ("af_nicole", "Nicole (soft)"), ("af_sarah", "Sarah (even)"), ("af_sky", "Sky (light)"),
                     ("af_nova", "Nova"), ("af_jessica", "Jessica"), ("af_kore", "Kore"),
                     ("bf_emma", "Emma (British)"), ("bf_isabella", "Isabella (British)"))),
    Setting("KOKORO_SPEED", "Teto speaking", "Natural voice speed", "float", "1.0 is normal, lower is slower.", 0.5,
            2.0, step=0.05),
    Setting("KOKORO_END_FADE", "Teto speaking", "Sentence end fade (seconds)", "float",
            "How long the last word of each sentence fades out. Shorter cuts the croak and breath (they make squeaks "
            "and gurgles in her voice) but can sound cut off; longer sounds natural but lets more of them through.",
            0.0, 0.5, step=0.01),
    Setting("SPEAK_CHATTERBOX", "Teto speaking", "Emotional voice (Chatterbox)", "bool",
            "Speaks with feeling, copying Emma's voice. Needs about 4 GB of graphics memory, so it only runs when the "
            "card has room (not next to a loaded LM Studio model: her brain always comes first); the natural voice "
            "speaks whenever it cannot."),
    Setting("CHATTERBOX_EXAGGERATION", "Teto speaking", "Emotion", "float",
            "0.5 is calm, 0.7 lively, 1.0 very emotional.", 0.25, 1.5, step=0.05),
    Setting("CHATTERBOX_CFG", "Teto speaking", "Emotional voice pace", "float",
            "Lower is slower and more expressive (0.3 goes with lively emotion).", 0.0, 1.0, step=0.05),
    Setting("SPEAK_VOICE", "Teto speaking", "Windows voice (fallback)", "text",
            "Used when the natural voice is off or not ready. Part of an installed voice name (Zira is the female US "
            "voice). Empty: the Windows default."),
    Setting("SPEAK_RATE", "Teto speaking", "Windows voice speed", "int", "-10 is slow, 0 normal, 10 fast.", -10, 10),
    Setting("SPEAK_VOLUME", "Teto speaking", "Volume", "int", "0 to 100.", 0, 100),
    Setting("SPEAK_RVC", "Teto speaking", "Her real Teto voice (RVC)", "bool",
            "Off: only the plain Windows voice, and no graphics memory is used for the voice.", when=RVC_RELOAD),
    Setting("RVC_PITCH", "Teto speaking", "Pitch of the real voice (half tones)", "int",
            "Up (+) or down (-). The words come from a female voice, so 0 is where to start.", -12, 12,
            when=RVC_RELOAD),
    Setting("RVC_INDEX_RATE", "Teto speaking", "How much of her recorded voice colour", "float",
            "Higher sounds more like Teto, but with more artefacts.", 0.0, 1.0, when=RVC_RELOAD, step=0.05),
    Setting("RVC_RMS_MIX", "Teto speaking", "Loudness: follow the spoken words (0) or her own (1)", "float",
            "0 keeps quiet breaths and sentence ends quiet; it helps against squeaks and glitches at the end of a "
            "sentence.", 0.0, 1.0, when=RVC_RELOAD, step=0.05),
    Setting("RVC_PROTECT", "Teto speaking", "Protect breaths and soft consonants", "float",
            "Below 0.5 keeps more of the spoken breaths and consonants: lower protects more, 0.5 is OFF "
            "(the library's default is 0.33).", 0.0, 0.5, when=RVC_RELOAD, step=0.05),
    Setting("RVC_STEADY_PITCH", "Teto speaking", "Steady pitch (no squeaks or gurgles)", "bool",
            "Repairs the pitch finder's mistakes before the conversion: sudden jumps up or down, and short pitch "
            "blips on breaths and croaky sentence ends.", when=RVC_RELOAD),
    Setting("RVC_FIX_SQUEAKS", "Teto speaking", "Repair squeaks (whistles on breaths and s/h sounds)", "bool",
            "Her model was trained on singing, so it sometimes whistles where the spoken words have no note. This "
            "puts the spoken sound back there (or turns a squeak over a note down). Off by default: Emma's voice "
            "can be heard through it.", when=RVC_RELOAD),
    Setting("RVC_PITCH_CEILING", "Teto speaking", "High-note ceiling (Hz, 0 = off)", "int",
            "Very high emotional notes glitch or sound out of breath in her voice: notes above this are softly held "
            "down (the melody stays). 380 suits very emotional speech; 0 for lively.", 0, 800, when=RVC_RELOAD),
    Setting("RVC_F0", "Teto speaking", "Pitch finder", "choice", "rmvpe is the best; pm the fastest.",
            choices=(("rmvpe", "rmvpe (best)"), ("harvest", "harvest"), ("crepe", "crepe"), ("pm", "pm (fastest)")),
            when=RVC_RELOAD),
    Setting("RVC_DEVICE", "Teto speaking", "Real voice runs on", "choice", "Auto: the graphics card if it has room.",
            choices=(("auto", "Auto"), ("cuda:0", "Graphics card"), ("cpu", "Processor")), when=RVC_RELOAD),
    Setting("VOICE_AUTOSTART", "Listening (hey Teto)", "Listen as soon as the window opens", "bool",
            "The Voice button switches the microphone on and off at any time.", when=NEXT_START),
    Setting("VOICE_NEEDS_HEY", "Listening (hey Teto)", "Only commands that start with \"hey Teto\"", "bool",
            "Off: \"Teto, open notepad\" works too, with more false alarms when you talk about her.", when=VOICE_ON),
    Setting("VOICE_LANGUAGE", "Listening (hey Teto)", "Language you speak to her", "choice", "",
            choices=(("en", "English"), ("pl", "Polish"), ("vi", "Vietnamese"), ("de", "German"),
                     ("auto", "Find out by itself")), when=VOICE_ON),
    Setting("VOICE_ID", "Listening (hey Teto)", "Only my voice wakes her (voice ID)", "bool",
            "Needs your voice print: Jobs > Voice > Teach Teto your voice. With it, the language does not matter; "
            "without it, the setting below decides.", when=VOICE_ON),
    Setting("VOICE_ID_MIN", "Listening (hey Teto)", "Voice match a call needs (0 = from your own samples)", "float",
            "Higher: other voices get through less, but your own calls are missed more. logs/voice_gate.log shows "
            "the match of every call.", 0.0, 0.95, when=VOICE_ON, step=0.05),
    Setting("VOICE_ANSWERS", "Listening (hey Teto)", "Answer her \"Allow Teto to ...?\" box by saying yes or no", "bool",
            "Only with voice ID, only a lone \"yes\" or \"no\" in your voice while the box is open. A yes to anything "
            "that could send, delete, pay or install still needs a click (Enter and closing a window or app are fine); a no "
            "always works.", when=VOICE_ON),
    Setting("VOICE_ENGLISH_ONLY", "Listening (hey Teto)", "Ignore Vietnamese speech (only the English \"hey Teto\")", "bool",
            "On: a sentence that sounds like Vietnamese can never wake her or become a command. "
            "logs/voice_gate.log says what was dropped.", when=VOICE_ON),
    Setting("VOICE_MODEL", "Listening (hey Teto)", "Speech model", "choice",
            "Bigger understands better but answers slower (it runs on the processor).",
            choices=(("tiny", "tiny (fastest)"), ("base", "base"), ("small", "small (best)")), when=VOICE_ON),
    Setting("VOICE_WAIT", "Listening (hey Teto)", "Seconds a lone \"hey Teto\" waits for the command", "float", "",
            2.0, 30.0, when=VOICE_ON, step=0.5),
    Setting("VOICE_DEVICE", "Listening (hey Teto)", "Microphone", "text",
            "Pick one from the list, or type part of its name (C920 is the webcam). Empty: the Windows default. "
            "The Chat page has the same picker next to the voice status.", when=VOICE_ON,
            empty_is_none=True),
    Setting("MEMORY_ENABLED", "Memory", "Long-term memory", "bool", "Off: she keeps nothing between chats.",
            when=NEXT_START),
    Setting("MEMORY_AUTO_CHAT", "Memory", "A short note after every chat answer", "bool"),
    Setting("MEMORY_AUTO_JOBS", "Memory", "A note when a job from the Jobs page ends", "bool"),
    Setting("MEMORY_AUTO_SOCIAL", "Memory", "One short summary after an auto-chat run in", "multi",
            "Applies to runs started after Save.", choices=("Instagram", "WhatsApp", "Messenger", "Discord")),
    Setting("MEMORY_RECALL", "Memory", "Your memories added to a chat message when they match", "int",
            "0: never.", 0, 10),
    Setting("MEMORY_RECALL_AUTO", "Memory", "Automatic notes added to a chat message when they match", "int",
            "0: never.", 0, 5),
    Setting("MEMORY_AUTO_KEEP", "Memory", "Automatic notes kept at most", "int",
            "The oldest beyond this are deleted. Your own memories are never trimmed.", 20, 5000),
    Setting("MEMORY_EXPIRE_DAYS_AUTO", "Memory", "Forget automatic notes unused for (days)", "int", "0: never.",
            0, 365),
    Setting("MEMORY_EXPIRE_DAYS_OWN", "Memory", "Forget YOUR memories unused for (days)", "int",
            "0: never (the default: what you asked her to keep stays).", 0, 3650),
    Setting("AGENT_MAX_STEPS", "Steps and limits", "Steps an /agent goal may take", "int", "", 3, 50),
    Setting("AGENT_MAX_SECONDS", "Steps and limits", "Seconds an /agent goal may take", "int", "", 30, 1800),
    Setting("CHAIN_MAX_STEPS", "Steps and limits", "Steps in one request (\"click x, type y, press enter\")",
            "int", "", 1, 20),
)  # fmt: skip
BY_KEY = {setting.key: setting for setting in SETTINGS}


def check(setting, value):
    """The value in the form config.py uses, or SettingsError saying why it does not fit."""
    kind = setting.kind
    if kind == "bool":
        if not isinstance(value, bool):
            raise SettingsError(f"{setting.label}: must be on or off")
        return value
    if kind in ("int", "float"):
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise SettingsError(f"{setting.label}: must be a number")
        if kind == "int":
            if isinstance(value, float) and not value.is_integer():
                raise SettingsError(f"{setting.label}: must be a whole number")
            value = int(value)
        else:
            value = float(value)
        if (setting.low is not None and value < setting.low) or (setting.high is not None and value > setting.high):
            raise SettingsError(f"{setting.label}: must be between {setting.low:g} and {setting.high:g}")
        return value
    if kind == "choice":
        allowed = [choice for choice, _ in setting.choices]
        if value not in allowed:
            raise SettingsError(f"{setting.label}: must be one of {', '.join(allowed)}")
        return value
    if kind == "text":
        if value is None and setting.empty_is_none:
            return None
        if not isinstance(value, str):
            raise SettingsError(f"{setting.label}: must be text")
        value = value.strip()
        if len(value) > MAX_TEXT or not value.isprintable():
            raise SettingsError(f"{setting.label}: must be one short line of text")
        return None if (not value and setting.empty_is_none) else value
    if kind == "sites":
        if isinstance(value, str):
            value = value.split(",")
        if not isinstance(value, list | tuple):
            raise SettingsError(f"{setting.label}: must be a list of sites")
        sites = []
        for raw in value:
            site = str(raw).strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.")
            site = site.rstrip("/")
            if not site:
                continue
            if not _SITE.match(site):
                raise SettingsError(f"{setting.label}: '{raw}' is not a site name like instagram.com")
            labels = site.split(".")
            if len(labels) == 2 and labels[0] in _SHARED_ENDINGS:
                raise SettingsError(f"{setting.label}: '{raw}' is an ending many sites share, not one site")
            if site not in sites:
                sites.append(site)
        if len(sites) > MAX_SITES:
            raise SettingsError(f"{setting.label}: at most {MAX_SITES} sites")
        return tuple(sites)
    if kind == "multi":
        if not isinstance(value, list | tuple):
            raise SettingsError(f"{setting.label}: must be a list")
        picked = tuple(choice for choice in setting.choices if choice in value)
        unknown = [str(item) for item in value if item not in setting.choices]
        if unknown:
            raise SettingsError(f"{setting.label}: unknown {', '.join(unknown)}")
        return picked
    raise SettingsError(f"{setting.label}: unknown kind {kind}")


def _comparable(value):
    return list(value) if isinstance(value, tuple) else value


def _module():
    import config

    return config


class Store:
    """The saved settings file plus the defaults it is compared with.

    Make it BEFORE the saved values are applied: it remembers config.py's values as the defaults.
    path=None keeps nothing on disk (tests, or a window without a file)."""

    def __init__(self, path=PATH, module=None):
        self.path = Path(path) if path is not None else None
        self.module = module if module is not None else _module()
        self.defaults = {s.key: getattr(self.module, s.key) for s in SETTINGS if hasattr(self.module, s.key)}

    def current(self):
        """What is in effect now (config's values), for every setting."""
        return {key: getattr(self.module, key) for key in self.defaults}

    def load(self):
        """(checked saved values, notes about anything that was skipped). Never raises."""
        if self.path is None or not self.path.exists():
            return {}, []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return {}, [f"{self.path.name} could not be read ({exc}); the defaults are used"]
        if not isinstance(data, dict):
            return {}, [f"{self.path.name} is not a settings file; the defaults are used"]
        values, notes = {}, []
        for key, raw in data.items():
            setting = BY_KEY.get(key)
            if setting is None or key not in self.defaults:
                notes.append(f"unknown setting {key} skipped")
                continue
            try:
                values[key] = check(setting, raw)
            except SettingsError as exc:
                notes.append(f"{exc} (the default stays)")
        return values, notes

    def apply(self, values):
        """Put checked values into config. Returns the keys whose value really changed."""
        changed = []
        for key, value in values.items():
            if key in self.defaults and getattr(self.module, key) != value:
                setattr(self.module, key, value)
                changed.append(key)
        return changed

    def use_saved(self):
        """At start: apply the saved values. Returns notes (what was skipped), empty when all is well."""
        values, notes = self.load()
        self.apply(values)
        return notes

    def save(self, values):
        """Check every value, then keep the ones that differ from the defaults. Raises SettingsError on a bad value
        (nothing is written then) and OSError when the file cannot be written."""
        checked = {key: check(BY_KEY[key], value) for key, value in values.items() if key in self.defaults}
        keep = {key: _comparable(value) for key, value in checked.items()
                if _comparable(value) != _comparable(self.defaults[key])}  # fmt: skip
        if self.path is None:
            return checked
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(keep, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)  # all or nothing: a crash never leaves half a file
        return checked


def _main(argv):
    store = Store()
    values, notes = store.load()
    print(f"{store.path}: {len(values)} saved value(s)")
    for key, value in values.items():
        print(f"  {key} = {value!r} (default {store.defaults.get(key)!r}, {WHEN_TEXT[BY_KEY[key].when]})")
    for note in notes:
        print(f"  [skipped] {note}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
