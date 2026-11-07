"""intents.py - turns a control request ("can you open File Explorer?") into an Intent.

Rule-based on purpose: fast, predictable and easy to test. Anything it does not
understand becomes Intent("unknown") instead of a guess.

Manual test:  python intents.py "hey teto, can you open file explorer?"
"""
import re
import sys
from dataclasses import dataclass, replace

import actions

DEFAULT_SCROLL = 5

_LEAD = re.compile(
    r"^(?:(?:hey\s+)?teto\s*[,!.:]?\s+)?"
    r"(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:please\s+)?"
    r"(?:go\s+ahead\s+and\s+)?",
    re.IGNORECASE,
)
_FILLER = re.compile(
    r"(?:,?\s*(?:please|for me|on my (?:pc|computer|screen)|right now|now))?[\s?.!]*$",
    re.IGNORECASE,
)
_VERB = re.compile(
    r"^(?P<verb>open|launch|start|run|click|tap|select|press|hit|type|write|scroll"
    r"|go to|goto|visit|navigate to|double[- ]click|right[- ]click)\b\s*(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_QUOTED = re.compile(r"""^(?:"([^"]+)"|'([^']+)'|“([^”]+)”|\(([^)]+)\)|\[([^\]]+)\])""")
_TARGET_LEAD = re.compile(r"^(?:on\s+)?(?:the\s+|my\s+)?", re.IGNORECASE)
_TARGET_TAIL = re.compile(
    r"\s+(?:button|icon|tab|app|application|program|window)$", re.IGNORECASE
)
_SCROLL = re.compile(r"^(up|down)(?:\s+(?:by\s+)?(\d+))?\s*$", re.IGNORECASE)
_WINDOW = re.compile(
    r"^(?:in|on|inside|within)\s+(?:the\s+)?(?P<window>[^,:]{1,40}?)\s*[,:]\s*(?P<rest>.+)$",
    re.IGNORECASE | re.DOTALL,
)
_NOT_A_WINDOW = ("my pc", "my computer", "my screen", "the screen", "screen", "pc", "computer")
# A spoken self-correction: "can you open? I mean, click File" -> only the part after the last one counts.
_CORRECTION = re.compile(
    r"(?:^|(?<=[\s,.!?;:]))(?:no\s+)?(?:i\s+mean(?:t)?|sorry|no\s+wait|wait\s+no|scratch\s+that|actually)\b[\s,.!?:;]*",
    re.IGNORECASE,
)
_MESSAGE_START = re.compile(r"^(?:type|write|tell|send|text|message|dm)\b", re.IGNORECASE)
# "click File in Visual Studio": the last "in <window>" may name a window (control.py checks that it exists).
_IN_WINDOW = re.compile(
    r"^(?P<target>.+)\s+(?:in|inside|within)\s+(?:the\s+)?(?P<window>[^,:?!]{1,40})$", re.IGNORECASE | re.DOTALL
)
_DOMAIN = re.compile(r"^(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?$", re.IGNORECASE)


# Quoted or bracketed text is protected while a request is split into steps.
_PROTECTED = re.compile(
    r"""\"[^\"]*\"|“[^”]*”|(?<!\w)'[^']*'(?!\w)|\([^)]*\)|\[[^\]]*\]"""
)
_STEP_SEP = re.compile(
    r"\s*(?:;|,\s*and\s+then\b|,\s*then\b|\band\s+then\b|\bthen\b|\bafter\s+that\b"
    r"|\bafterwards\b|,\s*and\b|\band\b|,)\s*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Intent:
    kind: str  # open, click, type, press, scroll, goto or unknown
    target: str = ""  # what to open or click, or the site/URL to go to
    text: str = ""  # text to type, key to press, or the original request if unknown
    amount: int = 0  # scroll: positive = up, negative = down
    button: str = "left"
    double: bool = False
    window: str = ""  # "in opera, click ...": read and click inside this window


def _corrected(text):
    """What comes after the last self-correction ("open? I mean, click File" -> "click File"), when that part is a
    request of its own. Text to type or send is left alone: "type sorry I'm late" is a message."""
    found = list(_CORRECTION.finditer(text))
    if not found:
        return text
    last = found[-1]
    before, after = text[: last.start()], text[last.end():].strip()
    if _MESSAGE_START.match(_LEAD.sub("", before.strip(), count=1)):
        return text
    return after if _VERB.match(_LEAD.sub("", after, count=1)) else text


def normalize(text):
    """Strip politeness ("hey teto, can you please ...") and trailing filler; keep only a spoken correction."""
    text = _LEAD.sub("", _corrected(text.strip()), count=1)
    previous = None
    while previous != text:
        previous = text
        text = _FILLER.sub("", text).strip()
    return text


def _payload(text):
    """The part to type: a quoted or bracketed piece if there is one, else everything."""
    text = text.strip()
    found = _QUOTED.match(text)
    if found:
        return next(group for group in found.groups() if group).strip()
    return text


_TYPE_STEP = re.compile(r"^(?:type|write)\s+(?P<text>.+)$", re.IGNORECASE | re.DOTALL)


def parse_step(step):
    """parse() for ONE step the autopilot's model wrote.

    What it asks to type is typed exactly. In a spoken request ("can you type hello now?") the
    "now" and the "?" are not part of the text, but "type teto worked!" or "type i love you now"
    is a message and must arrive as written.
    """
    intent = parse(step)
    found = _TYPE_STEP.match(step.strip())
    if intent.kind == "type" and found:
        return replace(intent, text=_payload(found["text"]))
    return intent


# The autopilot shows the model its elements as "- Edit 'Message...'" and the model copies that:
# "click Edit 'Message...'" means the element named Message... (the kind word is not part of the name).
_LISTED = re.compile(
    r"^(?:button|edit|hyperlink|link|combobox|checkbox|radiobutton|tabitem|menuitem|listitem|splitbutton"
    r"|slider|treeitem|dataitem|text|image|document|group|pane)\s+(?P<q>['\"])(?P<name>.+)(?P=q)$",
    re.IGNORECASE | re.DOTALL,
)


LISTED = _LISTED  # "Hyperlink 'Marie Curie'": an element as the autopilot's list shows it


def _target(text):
    listed = _LISTED.match(text.strip())
    if listed:
        return listed["name"].strip()
    text = _TARGET_LEAD.sub("", text.strip(" ?!.,;:"), count=1)
    text = _TARGET_TAIL.sub("", text).strip()
    return _payload(text) if _QUOTED.match(text) else text


def _is_key(text):
    try:
        actions.parse_action({"action": "press", "key": text}, (1, 1))
    except actions.ActionError:
        return False
    return True


def parse(text):
    request = normalize(text)
    scoped = _WINDOW.match(request)
    if scoped and scoped["window"].strip().lower() in _NOT_A_WINDOW:
        return parse(scoped["rest"])  # "on my pc, open ..." is just politeness
    if scoped:
        inner = parse(scoped["rest"])
        if inner.kind not in ("open", "click"):  # typing and keys need the window in front
            return Intent("unknown", text=request)
        return replace(inner, window=scoped["window"].strip())
    found = _VERB.match(request)
    if not found:
        return Intent("unknown", text=request)
    verb = re.sub(r"[\s-]+", " ", found["verb"].lower())
    rest = found["rest"].strip()
    if not rest:
        return Intent("unknown", text=request)

    if verb == "scroll":
        direction = _SCROLL.match(rest)
        if not direction:
            return Intent("unknown", text=request)
        amount = min(int(direction[2] or DEFAULT_SCROLL), actions.MAX_SCROLL)
        if amount == 0:
            return Intent("unknown", text=request)
        return Intent("scroll", amount=amount if direction[1].lower() == "up" else -amount)
    if verb in ("type", "write"):
        return Intent("type", text=_payload(rest))
    if verb in ("press", "hit") and _is_key(rest):
        return Intent("press", text=rest)
    if verb in ("go to", "goto", "visit", "navigate to"):
        return Intent("goto", target=_target(rest))
    if verb in ("open", "launch", "start", "run"):
        return Intent("open", target=_target(rest))
    if verb in ("double click", "right click"):
        return Intent(
            "click",
            target=_target(rest),
            double=verb == "double click",
            button="right" if verb == "right click" else "left",
        )
    return Intent("click", target=_target(rest))  # click, tap, select, press/hit a thing


def trailing_window(target):
    """("File", "Visual Studio") for the target "File in Visual Studio"; None when there is no "in <window>" at the
    end. Only a guess: "Sign in with Google" is a name, so the caller tries the whole name first and uses this only
    when a window with that name is really open."""
    found = _IN_WINDOW.match(target.strip())
    if not found or found["window"].strip().lower() in _NOT_A_WINDOW:
        return None
    return _target(found["target"]), found["window"].strip()


def leading_window(text):
    """("opera", "click ...") for "in opera, click ..."; ("", request) when there is no window.

    What follows the window loses its greeting too ("in opera, hey teto, can you open x" gives
    "open x"): the autopilot's model reads this as its goal, and a "hey teto," in it is noise to a
    small model (and, in a message that says "teto worked", a second "teto" to be confused by).
    """
    request = normalize(text)
    scoped = _WINDOW.match(request)
    if not scoped:
        return "", request
    name = scoped["window"].strip()
    goal = _LEAD.sub("", scoped["rest"].strip(), count=1)
    return ("" if name.lower() in _NOT_A_WINDOW else name), goal


def split_steps(text):
    """Split "click the search box, then type lo-fi and press enter" into step strings.

    Returns None unless the request has at least two parts and EVERY part is a request we
    understand (so "click Save and Close" stays one request). A window prefix ("in opera,")
    is added to the click/open steps; typing and keys act on whatever is in front.
    """
    request = normalize(text)
    window = ""
    scoped = _WINDOW.match(request)
    if scoped:
        name = scoped["window"].strip()
        request = scoped["rest"]
        if name.lower() not in _NOT_A_WINDOW:
            window = name
    saved = []

    def protect(found):
        saved.append(found.group(0))
        return f"\x00{len(saved) - 1}\x00"

    masked = _PROTECTED.sub(protect, request)
    parts = [p.strip() for p in _STEP_SEP.split(masked) if p and p.strip()]
    steps = []
    for part in parts:
        part = re.sub(r"\x00(\d+)\x00", lambda m: saved[int(m.group(1))], part)
        intent = parse(part)
        if intent.kind == "unknown":
            return None
        steps.append(f"in {window}, {part}" if window and intent.kind in ("open", "click") else part)
    return steps if len(steps) >= 2 else None


MAX_MESSAGE = 500  # a longer "message" is more likely a misread sentence than a chat message
_DOUBLE_QUOTED = re.compile(r'"([^"]+)"|“([^”]+)”')
_MESSAGING_VERB = re.compile(r"\b(?:text|dm|message|msg|send|write|tell|ping|chat)\b", re.IGNORECASE)
_MESSAGE_LABELS = (  # words that introduce the text; "message" as the VERB ("message knoxy hi") is not one
    re.compile(  # ", message X", "... and message X", "... on instagram message X" (dictation has no commas)
        r"(?:[,;:.]\s*|\b(?:and|then)\s+|\bon\s+[\w.-]+\s+)(?:the\s+)?message\s*[:,]?\s+(?=\S)", re.IGNORECASE
    ),
    re.compile(r"\bwith\s+(?:the\s+)?message\s*[:,]?\s+(?=\S)", re.IGNORECASE),
    re.compile(r"\b(?:saying|that\s+says)\s+(?=\S)", re.IGNORECASE),
)
_MESSAGE_END = re.compile(  # ", but don't press enter" or " and do not send it" are for Teto, not the chat
    r"(?:\s*[,;]\s*(?:(?:but|and|then|just|also)\s+)*|\s+(?:but|and|then)\s+(?:(?:just|also)\s+)*)"
    r"(?:don'?t|do\s+not|dont|never|without|no\s+need|stop|leave\s+it|please)\b.*$",
    re.IGNORECASE | re.DOTALL,
)


def message_text(request):
    """The exact text a request wants typed as a message, or None when it does not say so clearly.

    "text knoxy on instagram, message teto worked!, but don't press enter" gives "teto worked!".
    Read: a "double quoted" text after a messaging word (text, dm, message, send, write, tell),
    ", message X", "with the message X" and "saying X". The text ends where an instruction to Teto
    starts (", but don't ...", " and do not ..."); one trailing full stop is the end of the sentence.
    Not read: "message knoxy hi" (message as the verb: where the name ends is a guess), two
    possible texts, a text over MAX_MESSAGE. A wrong guess puts the wrong words in somebody's chat,
    so None is the safe answer and the model has to work it out from the screen.
    """
    text = " ".join(request.split())
    quoted = list(_DOUBLE_QUOTED.finditer(text))
    if quoted:
        first = quoted[0]
        if len(quoted) > 1 or not _MESSAGING_VERB.search(text[: first.start()]):
            return None
        found = next(group for group in first.groups() if group).strip()
        return found if 0 < len(found) <= MAX_MESSAGE else None
    labels = [
        label
        for position, pattern in enumerate(_MESSAGE_LABELS)
        for label in pattern.finditer(text)
        if position > 0 or _MESSAGING_VERB.search(text[: label.start()])  # ", message" needs "text knoxy" first
    ]
    if len(labels) != 1:
        return None
    rest = _MESSAGE_END.sub("", text[labels[0].end() :], count=1).strip().rstrip(",;").strip()
    if rest.endswith(".") and not rest.endswith(".."):
        rest = rest[:-1].rstrip()
    return rest if 0 < len(rest) <= MAX_MESSAGE else None


def to_url(target, sites):
    """http(s) URL for a known site name or a domain-looking target, else None."""
    target = target.strip()
    if target.lower() in sites:
        return sites[target.lower()]
    if _DOMAIN.match(target):
        return target if target.lower().startswith("http") else "https://" + target
    return None


if __name__ == "__main__":
    print(parse(" ".join(sys.argv[1:])))
