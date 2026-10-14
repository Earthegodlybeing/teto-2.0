"""commands.py - typed commands, and a few plain sentences, that go straight to a tool (toolbox.py).

No model is asked, so these answer in milliseconds instead of the 13-28 s a model call takes.

    /tools                    what the tools are and whether they are switched on
    /calc 2*(3+4)             /time
    /remember I like techno   /remember decision: voice comes last   (kinds: note, fact, preference, decision)
    /recall techno            /memories            /forget 3           /fix 3 <new text>
    /find TEXT_LIMIT          /read config.py      (only inside config.FILE_ROOTS, never secrets)

Plain sentences understood the same way: "remember that ...", "what time is it",
"what's the date today", "calculate 12*7", "what is 2^10" (only when the rest really is a
calculation; "what is love" stays chat). Anything else is not a command: parse() gives None.
"""
import re
from dataclasses import dataclass

import memory
import toolbox


@dataclass(frozen=True)
class Call:
    tool: str  # a toolbox.py tool name, or "tools" for the list
    args: dict
    spoken: bool = False  # from a plain sentence: if the tool cannot do it, it was probably chat


_GREETING = r"^(?:(?:hey|ok|okay|yo)\s+)?(?:teto\s*[,!.:]?\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
_REMEMBER = re.compile(_GREETING + r"remember(?:\s+that|\s*:)?\s+(?P<text>.+?)\s*$", re.IGNORECASE | re.DOTALL)
_TIME = re.compile(
    _GREETING + r"(?:what(?:'s|\s+is)\s+the\s+(?:time|date)|what\s+time\s+is\s+it|what(?:'s|\s+is)\s+today(?:'s\s+date)?"
    r"|what\s+day\s+is\s+(?:it|today))(?:\s+(?:now|today|right\s+now))?\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_CALC = re.compile(_GREETING + r"(?:calculate|compute|what(?:'s|s|\s+is))\s+(?P<expression>.+?)\s*[?=]*\s*$", re.IGNORECASE)
_CALC_WORDS = set(toolbox._FUNCTIONS) | set(toolbox._CONSTANTS) | {"x"}
_KIND = re.compile(rf"^(?P<kind>{'|'.join(memory.KINDS)})\s*:\s*(?P<text>.+)$", re.IGNORECASE | re.DOTALL)
_COMMAND = re.compile(r"^/(?P<name>[a-z]+)\b\s*(?P<rest>.*)$", re.IGNORECASE | re.DOTALL)


def _remember_args(text):
    kind = _KIND.match(text.strip())
    if kind:
        return {"text": kind["text"].strip(), "kind": kind["kind"].lower()}
    return {"text": text.strip()}


def looks_like_calculation(text):
    words = re.findall(r"[A-Za-z_]+", text)
    return (
        bool(re.search(r"\d", text))
        and bool(re.search(r"[-+*/%^×÷]|\d\s*x\s*\d|\w\(", text))
        and all(word.lower() in _CALC_WORDS for word in words)
    )


def _typed(name, rest):
    if name == "tools":
        return Call("tools", {})
    if name == "time":
        return Call("time", {})
    if name == "memories":
        return Call("memories", {})
    if name == "calc":
        return Call("calculator", {"expression": rest})
    if name == "remember":
        return Call("remember", _remember_args(rest))
    if name == "recall":
        return Call("recall", {"words": rest})
    if name == "forget":
        return Call("forget", {"number": rest})
    if name == "fix":
        number, _, text = rest.partition(" ")
        return Call("fix", {"number": number, "text": text.strip()})
    if name == "find":
        return Call("find", {"text": rest})
    if name == "read":
        return Call("read_file", {"path": rest.strip().strip("\"'")})
    return None  # /teto, /agent, /models ...: not a tool command


def parse(text):
    """The tool call this text asks for, or None (then it is chat, control or an agent goal)."""
    text = text.strip()
    typed = _COMMAND.match(text)
    if typed:
        return _typed(typed["name"].lower(), typed["rest"].strip())
    if text.endswith("?") and _REMEMBER.match(text) is None and _TIME.match(text) is None and _CALC.match(text) is None:
        return None
    if _TIME.match(text):
        return Call("time", {}, spoken=True)
    found = _REMEMBER.match(text)
    if found and not found["text"].rstrip().endswith("?"):  # "remember when we ...?" is a question
        return Call("remember", _remember_args(found["text"]), spoken=True)
    found = _CALC.match(text)
    if found and looks_like_calculation(found["expression"]):
        return Call("calculator", {"expression": found["expression"]}, spoken=True)
    return None


HELP = (
    "Tool commands (no model, instant): /calc, /time, /remember, /recall, /memories, /forget, /fix, "
    "/find, /read, /tools"
)
