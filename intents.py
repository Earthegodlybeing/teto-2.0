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
_DOMAIN = re.compile(r"^(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?$", re.IGNORECASE)


@dataclass(frozen=True)
class Intent:
    kind: str  # open, click, type, press, scroll, goto or unknown
    target: str = ""  # what to open or click, or the site/URL to go to
    text: str = ""  # text to type, key to press, or the original request if unknown
    amount: int = 0  # scroll: positive = up, negative = down
    button: str = "left"
    double: bool = False
    window: str = ""  # "in opera, click ...": read and click inside this window


def normalize(text):
    """Strip politeness ("hey teto, can you please ...") and trailing filler."""
    text = _LEAD.sub("", text.strip(), count=1)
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


def _target(text):
    text = _TARGET_LEAD.sub("", text.strip(), count=1)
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
