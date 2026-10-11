"""router.py - picks the persona for a message and whether it is chat or control.

Rules (first match wins):
  1. Commands: /teto /miku /neru switch persona; /do <request> is a desktop-control request.
  2. A message that starts like a desktop request ("open ...", "click ...") is control
     mode on Teto, unless it also looks like code talk.
  3. While on Teto, code-looking messages go to Miku.
  4. Otherwise stay on the current persona. Staying put is deliberate: swapping
     models costs seconds on an 8 GB GPU. Neru is never chosen automatically.

Callers should update their "current persona" with next_current(), so a control request
does not change who you are chatting with.
"""
import re
from dataclasses import dataclass

PERSONA_COMMANDS = ("teto", "miku", "neru")

_COMMAND = re.compile(r"^/(?P<cmd>[a-z]+)\b\s*(?P<rest>.*)$", re.IGNORECASE | re.DOTALL)
_CODE = re.compile(
    r"```|\btraceback\b|\bstack ?trace\b|\bsyntax ?error\b|\bexception\b|\bbug\b"
    r"|\bdebug\b|\brefactor\b|\bcompile\b|\bregex\b|\bunittest\b|\bpytest\b|\bruff\b"
    r"|\bpip\b|\bvenv\b|\bscript\b|\bfunction\b|\bclass\b|\bpython\b"
    r"|\.(?:py|js|ts|json|cpp|cs|java)\b",
    re.IGNORECASE,
)
_POLITE = (
    r"(?:(?:hey\s+)?teto\s*[,!.:]?\s+)?"
    r"(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:please\s+)?"
)
_VERBS = (
    r"(?:open|launch|click|double[- ]click|right[- ]click|tap|type|press"
    r"|scroll|close|go to|visit|navigate to|move the mouse)\b"
)
_CONTROL = re.compile(rf"^{_POLITE}{_VERBS}", re.IGNORECASE)
# "in opera, click the search box": a window prefix, then a normal control request.
_SCOPED = re.compile(
    rf"^{_POLITE}(?:in|on|inside|within)\s+(?:the\s+)?[^,:]{{1,40}}?\s*[,:]\s*{_POLITE}{_VERBS}"
    r"(?!\s+(?:is|are|was|were|has|have|does|do|can|will)\b)",  # "click is overrated"
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Route:
    persona: str  # "teto", "miku" or "neru"
    mode: str  # "chat" or "control"
    text: str  # the message with any command prefix removed (may be empty)
    reason: str  # "explicit", "control", "keyword", "sticky" or "default"


def route(text, current="teto"):
    text = text.strip()
    match = _COMMAND.match(text)
    if match:
        cmd = match.group("cmd").lower()
        rest = match.group("rest").strip()
        if cmd in PERSONA_COMMANDS:
            return Route(cmd, "chat", rest, "explicit")
        if cmd == "do":
            return Route("teto", "control", rest, "explicit")
        # Unknown /something (for example a file path): treat as normal text.

    looks_like_code = bool(_CODE.search(text))
    if (_CONTROL.match(text) or _SCOPED.match(text)) and not looks_like_code:
        return Route("teto", "control", text, "control")
    if current == "teto":
        if looks_like_code:
            return Route("miku", "chat", text, "keyword")
        return Route("teto", "chat", text, "default")
    return Route(current, "chat", text, "sticky")


def next_current(current, result):
    """Which persona we are chatting with after this route (control does not switch)."""
    return current if result.mode == "control" else result.persona
