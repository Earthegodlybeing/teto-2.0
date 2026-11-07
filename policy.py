"""policy.py - decides, with plain rules and no model, how much an action needs from you.

    AUTO   runs by itself (safe: it cannot send, buy, delete or leak anything)
    ASK    needs your yes in a popup / prompt (a bit dangerous, or we cannot tell)
    BLOCK  never runs on a guess (decided in control.py: AI picks that sound like actions)

The model never decides how safe something is. It only proposes; these rules judge.
Everything here is conservative: when unsure, ASK. The exception you chose: on the sites in
config.TRUSTED_SITES (Instagram, YouTube) clicking and typing a message do not ask; sending does. Names are matched case-insensitively
and also in Polish and Vietnamese, because that is what is on your screen.
"""
import re
from dataclasses import dataclass

import config
import matching

AUTO, ASK, BLOCK = "auto", "ask", "block"

# A text field where typing a short query is harmless (it searches, it does not send).
SEARCH_FIELD = re.compile(
    r"search|find|query|address|url|omnibox|tìm|szukaj|wyszukaj|suche|buscar|recherche|adres",
    re.IGNORECASE,
)
# Fields that hold secrets: never type into them automatically.
SECRET_FIELD = re.compile(
    r"pass(?:word|wd|code)?|hasło|haslo|mật khẩu|\bpin\b|cvv|cvc|card|iban|secret|token|otp|2fa",
    re.IGNORECASE,
)
# Pages where even harmless-looking input deserves a question first: money and logging in...
SENSITIVE_WINDOW = re.compile(
    r"bank|paypal|revolut|wallet|crypto|binance|bitwarden|keepass|1password|lastpass"
    r"|password|sign in|sign-in|signin|log in|login|checkout|payment|płatno|đăng nhập|logowanie",
    re.IGNORECASE,
)
# ...and messaging, except on the sites in config.TRUSTED_SITES (checked by their real address).
MESSAGING_WINDOW = re.compile(
    r"instagram|messenger|whatsapp|telegram|discord|\bmessages\b|\binbox\b|gmail|outlook|\bmail\b",
    re.IGNORECASE,
)
# Buttons that send something out or start something others see: they always ask.
OUTGOING_NAME = re.compile(
    r"\b(?:send|post|submit|publish|comment|reply all|call|follow|unfollow|subscribe|unsubscribe)\b",
    re.IGNORECASE,
)
# The address at the very END of the text: the browser route appends the real URL after the page
# title, and a page can put anything into its own title (even "https://www.instagram.com").
# A risky click that only CLOSES something (a window, a tab, an app) is worded so a spoken "yes" may answer it (Dawid
# 2026-11-07: "close should accept a spoken yes"); voice_core.risky_for_voice keeps a click for delete, send, pay...
# Apps ask before unsaved work is lost; "close without saving" or "discard" is not a plain close.
CLOSE_ONLY = re.compile(r"\b(?:close|exit|quit)\b", re.IGNORECASE)
LOSES_WORK = re.compile(
    r"\b(?:delete|remove|uninstall|shut ?down|restart|sign ?out|log ?out|erase|format|reset|discard)\b"
    r"|without saving|don'?t save|do not save",
    re.IGNORECASE,
)
CLOSE_REASON = "this closes a window or an app"
_ADDRESS = re.compile(r"(?:^|\s)https?://([^/\s:?#]+)[^\s]*\s*$", re.IGNORECASE)
# The browser's address bar counts as a search field, but an ADDRESS typed there opens a site
# without url_risk() ever seeing it ("go to <site>" is the way that checks the site).
ADDRESS_FIELD = re.compile(r"address|\burl\b|omnibox|adres", re.IGNORECASE)
LOOKS_LIKE_ADDRESS = re.compile(
    r"^\s*(?:[a-z][a-z0-9+.-]*:|www\.|(?:[a-z0-9-]+\.)+[a-z]{2,}(?:[/:?#]|\s*$))", re.IGNORECASE
)  # "https://...", "javascript:...", "file:...", "www.x", "evil.com/a" (not "lo-fi beats")
TEXT_KINDS = ("Edit", "ComboBox")  # clicking these only moves the text cursor
NAV_KEYS = frozenset({
    "tab", "esc", "up", "down", "left", "right", "pageup", "pagedown", "home", "end",
    "ctrl+f", "ctrl+l", "ctrl+t", "ctrl+tab", "ctrl+shift+tab", "alt+left", "alt+right",
    "ctrl+c",
})  # fmt: skip
MAX_AUTO_TYPE = 120

# "Use apps like normal" (Dawid 2026-10-26: "normal keys + clicks, except core system apps and VS Code"): in an ordinary
# desktop app, a click the AI only guessed and the everyday keys below do not ask. Everything else here still asks:
# destructive or outgoing buttons, sensitive and messaging windows, secret fields, typing outside search boxes.
# Never "normal": a browser (its page can say anything), a window we cannot read, and these protected apps.
PROTECTED_APP = re.compile(
    r"visual studio|\bvs ?code\b|pycharm|intellij|\bcursor\b|windsurf|antigravity|sublime|powershell|command prompt|\bcmd\b"
    r"|terminal|\bconsole\b|\bbash\b|\bwsl\b|ubuntu|\bshell\b|task manager|registry|regedit|control panel"
    r"|^\s*settings\s*$|device manager|computer management|disk management|diskpart|\bservices\b|event viewer"
    r"|task scheduler|group policy|system configuration|msconfig|windows security|defender|firewall|bios"
    r"|user account control|\bsetup\b|install|uninstall|\bupdate\b|\bformat\b|\bdelete\b|\bremove\b|\berase\b"
    r"|file explorer|this pc|\bgit\b|\bssh\b|\bftp\b|anydesk|teamviewer|\bvpn\b|balenaetcher|diskgenius",
    re.IGNORECASE,
)
NORMAL_KEYS = frozenset({
    "enter", "space", "backspace", "ctrl+s", "ctrl+z", "ctrl+y", "ctrl+shift+z", "ctrl+a", "ctrl+c", "ctrl+v",
    "ctrl+x", "ctrl+n", "ctrl+b", "ctrl+i", "ctrl+u", "ctrl+enter",
})  # fmt: skip


@dataclass(frozen=True)
class Decision:
    level: str  # AUTO, ASK or BLOCK
    reasons: tuple = ()

    @property
    def auto(self):
        return self.level == AUTO


def _ask(*reasons):
    return Decision(ASK, tuple(reasons))


def trusted_site(window_title):
    """True when the text ENDS with an address on a site in config.TRUSTED_SITES (or a subdomain).

    Only the real address counts, and the browser route puts it last ("<page title> <url>"):
    a page that calls itself "Instagram", or puts "https://www.instagram.com" into its own title,
    is not trusted, and neither is instagram.com.evil.io or evil.io/instagram.com. A desktop
    window title ends with the browser's name ("... - Opera"), so it is never trusted.
    """
    found = _ADDRESS.search(window_title or "")
    if found is None:
        return False
    host = found[1].lower().rstrip(".")
    return any(host == site or host.endswith("." + site) for site in config.TRUSTED_SITES)


def _sensitive(window_title):
    title = window_title or ""
    if SENSITIVE_WINDOW.search(title):
        return True
    return MESSAGING_WINDOW.search(title) is not None and not trusted_site(title)


def normal_app(window_title):
    """True for an ordinary desktop app we may use without asking about guessed clicks and everyday keys
    (config.NORMAL_APPS_TRUSTED). False for an unreadable title, a browser or web page, a sensitive or messaging
    window, and the protected apps (editors with terminals, shells, system tools, installers, remote desktops)."""
    title = (window_title or "").strip()
    if not config.NORMAL_APPS_TRUSTED or not title:
        return False
    if _ADDRESS.search(title) or _sensitive(title) or PROTECTED_APP.search(title):
        return False
    lowered = title.lower()
    return not any(hint.lower() in lowered for hint in config.BROWSER_HINTS)


def is_search_field(name):
    """Typing here only searches, so Enter right after it may run by itself."""
    return bool(name) and SEARCH_FIELD.search(name) is not None and SECRET_FIELD.search(name) is None


def _outgoing(name):
    """A short button name like "Send", "Post" or "Video call" (a long chat preview such as
    "knoxy: send me the link · 2h" is not a button that sends)."""
    if not name or matching.is_list_entry(name):
        return False
    return len(name.split()) <= 4 and OUTGOING_NAME.search(name) is not None


def click_risk(*, risky, ai_pick, kind, window_title="", name=""):
    """risky: the name sounds destructive. ai_pick: the model chose it, no exact match."""
    reasons = []
    if risky:
        only_closes = bool(name) and CLOSE_ONLY.search(name) and not LOSES_WORK.search(name)
        reasons.append(CLOSE_REASON if only_closes else "this can close or delete things")
    if kind not in TEXT_KINDS and _outgoing(name):
        reasons.append("this sends, posts or calls")
    if _sensitive(window_title):
        reasons.append("this window looks sensitive (bank, login, payment, messages...)")
    if ai_pick and config.CONFIRM_AI_PICKS and kind not in TEXT_KINDS and not normal_app(window_title):
        reasons.append("a guess, not an exact match (picked by the AI, or only spelled alike)")
    return _ask(*reasons) if reasons else Decision(AUTO)


def type_risk(text, field_name, window_title=""):
    """field_name: the thing we clicked just before (None if we did not click anything)."""
    if not config.AUTO_APPROVE_SAFE:
        return _ask("auto-approve is off")
    if field_name is None:
        return _ask("I don't know which field the text goes into")
    if _sensitive(window_title):
        return _ask("this window looks sensitive (bank, login, payment, messages...)")
    if SECRET_FIELD.search(field_name):
        return _ask("this field looks like it holds a secret")
    if "\n" in text or len(text) > MAX_AUTO_TYPE:
        return _ask("long or multi-line text")
    if ADDRESS_FIELD.search(field_name) and LOOKS_LIKE_ADDRESS.match(text):
        return _ask("this types a web address into the address bar, which opens that site; 'go to <site>' checks it first")
    if trusted_site(window_title):  # you allowed typing messages here; Enter still asks
        return Decision(AUTO)
    if not SEARCH_FIELD.search(field_name):
        return _ask(f"'{field_name}' is not a search box, so this could be a message or a form")
    return Decision(AUTO)


def press_risk(key, *, after_search_type, window_title=""):
    if not config.AUTO_APPROVE_SAFE:
        return _ask("auto-approve is off")
    if _sensitive(window_title):
        return _ask("this window looks sensitive (bank, login, payment, messages...)")
    key = key.lower()
    if key in NAV_KEYS:
        return Decision(AUTO)
    if key in NORMAL_KEYS and normal_app(window_title):
        return Decision(AUTO)
    if key == "enter" and after_search_type:
        return Decision(AUTO)
    if key == "enter":
        if trusted_site(window_title):
            return _ask("Enter in a message box sends the message")
        return _ask("Enter can submit or send something")
    return _ask(f"'{key}' can change or trigger something")


def url_risk(url, known_urls):
    if not config.AUTO_APPROVE_SAFE:
        return _ask("auto-approve is off")
    if url in known_urls:
        return Decision(AUTO)
    return _ask("this address is not one of your known sites")


# Starting these is not like starting a game: a shell, an admin tool or an installer can change the PC.
RISKY_APP = re.compile(
    r"powershell|command prompt|\bcmd\b|terminal|\bshell\b|regedit|registry|task scheduler|services"
    r"|computer management|device manager|disk management|event viewer|group policy|\bmsconfig\b|system configuration"
    r"|windows security|defender|firewall|\bbios\b|\bwsl\b|ubuntu|\bdiskpart\b|\bsetup\b|\binstall\w*"
    r"|\bupdate\b|\bscript\b|\bpython\b|\bnode\b",
    re.IGNORECASE,
)


def app_risk(name, *, fuzzy=False, goal=None):
    """Starting an installed app (apps.py). goal: the user's own request when a MODEL chose the app
    (the autopilot); the app must be named in it, or Teto asks."""
    if not config.AUTO_APPROVE_SAFE:
        return _ask("auto-approve is off")
    reasons = []
    if RISKY_APP.search(name) or SENSITIVE_WINDOW.search(name):
        reasons.append("this app can change the PC or holds passwords or money")
    if fuzzy:
        reasons.append("a guess, not the name you said (only spelled alike)")
    if goal is not None and not set(matching.normalize_name(name).split()) & set(matching.normalize_name(goal).split()):
        reasons.append("the AI chose this app; you did not name it")
    return _ask(*reasons) if reasons else Decision(AUTO)
