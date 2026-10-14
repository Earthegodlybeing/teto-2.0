"""router.py - picks the persona for a message and whether it is chat or control.

Rules (first match wins):
  1. Commands: /teto /miku /neru switch persona; /do <request> is a desktop-control request.
  2. A message that starts like a desktop request ("open ...", "click ...") is control
     mode on Teto, unless it also looks like code talk.
  3. A plain-English request for an action in a browser or on a known site ("can you get in
     opera then open instagram and click messages", "play lo-fi on youtube") is an agent goal,
     so nobody has to type /agent. It must be shaped like a request: statements, questions and
     code talk stay chat.
  4. While on Teto, code-looking messages go to Miku.
  5. Otherwise stay on the current persona. Staying put is deliberate: swapping
     models costs seconds on an 8 GB GPU. Neru is never chosen automatically.

Callers should update their "current persona" with next_current(), so a control request
does not change who you are chatting with.
"""
import re
from dataclasses import dataclass

import config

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
# "in opera, search youtube for lo-fi": a known app, then ANY request (not a question).
# The controller decides whether it is a clear step or a goal for the autopilot.
_APP_REQUEST = re.compile(
    rf"^{_POLITE}(?:in|on|inside|within)\s+(?:the\s+)?(?:"
    + "|".join(re.escape(name) for name in sorted(config.KNOWN_WINDOWS, key=len, reverse=True))
    + r")\s*[,:]\s*(?!(?:how|what|why|when|where|which|who|is|are|does|do|can|should|could|would)\b)\S",
    re.IGNORECASE,
)


# "in opera open instagram" (people forget the comma): a known app, then a verb. The comma is
# added so every later stage sees the normal form "in opera, open instagram".
_NO_COMMA = re.compile(
    rf"^(?P<head>{_POLITE}(?:in|on|inside|within)\s+(?:the\s+)?(?:"
    + "|".join(re.escape(name) for name in sorted(config.KNOWN_WINDOWS, key=len, reverse=True))
    + r"))\s+(?=(?:open|launch|start|click|search|find|play|watch|text|message|send|write|type"
    r"|go to|visit|navigate to|scroll|close|look up|check|show|download|press)\b)",
    re.IGNORECASE,
)
# Plain-English requests ("can you get in opera then open instagram", "play lo-fi on youtube").
# The sentence must be SHAPED like a request: after a greeting and politeness it has to open with
# an action, so statements ("I like to play valorant, use my browser") and questions stay chat.
_VERB = (
    r"open|click|search|find|play|watch|text|message|send|type|scroll|look up|visit|launch"
    r"|go to|navigate to"
)
_REQUEST = re.compile(
    r"^(?:(?:hey|ok|okay|yo)\s+)?(?:teto\s*[,!.:]?\s+)?"
    r"(?:(?:can|could|would|will)\s+you\s+|i(?:'d| would)?\s+(?:want|need|like)\s+you\s+to\s+|please\s+)*"
    rf"(?:(?:go|get|jump|hop)\s+(?:on|in|into|onto|to)\s+|use\s+|{_VERB})",
    re.IGNORECASE,
)
_ACTION = re.compile(rf"\b(?:{_VERB})\b", re.IGNORECASE)
_BROWSER_WORD = re.compile(
    r"\b(" + "|".join(re.escape(n) for n in sorted(config.BROWSER_WINDOW_NAMES, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)
_SITE_WORD = re.compile(  # a site counts when it is the place of the action ("on youtube", "search github")
    r"\b(?:on|in|into|to|at|from|via|using|open|visit|search|watch)\s+(?:the\s+)?(?:"
    + "|".join(re.escape(n) for n in sorted(config.SITES, key=len, reverse=True))
    + r")\b",
    re.IGNORECASE,
)


def _natural_goal(text):
    """"in <browser>, <text>" when the sentence is a request for an action in a browser, else None."""
    if not _REQUEST.match(text) or not _ACTION.search(text):
        return None
    named = _BROWSER_WORD.search(text)
    if named:
        return f"in {named.group(1).lower()}, {text}"
    if _SITE_WORD.search(text):  # no browser named: the Teto browser, never the desktop route
        return f"in teto browser, {text}"
    return None


def _add_missing_comma(text):
    return _NO_COMMA.sub(lambda match: match["head"] + ", ", text, count=1)


@dataclass(frozen=True)
class Route:
    persona: str  # "teto", "miku" or "neru"
    mode: str  # "chat", "control" or "agent"
    text: str  # the message with any command prefix removed (may be empty)
    reason: str  # "explicit", "control", "keyword", "sticky" or "default"


def route(text, current="teto"):
    text = _add_missing_comma(text.strip())
    match = _COMMAND.match(text)
    if match:
        cmd = match.group("cmd").lower()
        rest = _add_missing_comma(match.group("rest").strip())
        if cmd in PERSONA_COMMANDS:
            return Route(cmd, "chat", rest, "explicit")
        if cmd == "do":
            return Route("teto", "control", rest, "explicit")
        if cmd == "agent":  # one goal, many steps: look, act, look again
            return Route("teto", "agent", rest, "explicit")
        # Unknown /something (for example a file path): treat as normal text.

    looks_like_code = bool(_CODE.search(text))
    if (_CONTROL.match(text) or _SCOPED.match(text) or _APP_REQUEST.match(text)) and not looks_like_code:
        return Route("teto", "control", text, "control")
    goal = None if looks_like_code else _natural_goal(text)
    if goal:
        return Route("teto", "agent", goal, "natural")
    if current == "teto":
        if looks_like_code:
            return Route("miku", "chat", text, "keyword")
        return Route("teto", "chat", text, "default")
    return Route(current, "chat", text, "sticky")


def next_current(current, result):
    """Which persona we are chatting with after this route (control does not switch)."""
    return current if result.mode in ("control", "agent") else result.persona
