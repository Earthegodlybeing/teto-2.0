"""loopguard.py - notices when the autopilot goes round in circles, BEFORE the step runs.

Idea taken from OpenJarvis' LoopGuard (agents/loop_guard.py), rewritten small for Teto.
Three patterns, all on the steps the model already took:
  - repeat:  the same step again after it already ran twice ("click Search" x3);
  - cycle:   the proposed step completes two rounds of a 2- or 3-step pattern
             ("scroll down, scroll up, scroll down, scroll up", "click a, click b, click c" x2);
  - budget:  too many scrolls in one run (scrolling hunts for things the list already shows).
Warn before block: the first time a pattern shows up the step is NOT run; the model is told
why and gets one more try. The same pattern again, or a third warning of any kind, stops the run.
Steps are compared by step_key(), so a chat name whose age ticks ("· 8m" -> "· 11m") stays one step.
"""
import re
from dataclasses import dataclass

MAX_SAME = 2  # a step may run this many times; the next identical one is a loop
MAX_SCROLLS = 4  # scroll up/down together, per run
MAX_WARNINGS = 2  # after this many warnings the next pattern stops the run
IGNORED = ("wait", "read page")  # "scroll down, read page" twice is reading a long page, not a circle

_AGE = re.compile(r"\s*[·•]\s*\d+\s*(?:s|m|min|h|d|w|y)\b.*$", re.IGNORECASE)
_KIND_AFTER_VERB = re.compile(  # the element list says "Button 'Send'"; people and models say "Send"
    r"^(click|open|double-click|right-click)\s+(?:button|edit|hyperlink|link|combobox|checkbox|radiobutton"
    r"|tabitem|menuitem|listitem|splitbutton|slider|treeitem|dataitem)\s+(?=\S)"
)
_QUOTED = re.compile(r"^(\S+)\s+(['\"])(.*)$")


def step_key(step):
    """One form for steps that mean the same thing.

    A clock that ticked ("chat · 8m" -> "chat · 11m"), the kind word the element list adds
    ("click Button 'Send'" -> "click Send") and quotes around the name do not make a new step.
    """
    key = _AGE.sub("", " ".join(step.lower().split()))
    key = _KIND_AFTER_VERB.sub(r"\1 ", key)
    quoted = _QUOTED.match(key)
    if quoted:
        key = f"{quoted[1]} {quoted[3]}".removesuffix(quoted[2])
    return key


@dataclass(frozen=True)
class Verdict:
    action: str  # "ok", "warn" (do not run it, tell the model) or "stop"
    reason: str = ""


def _cycle(keys):
    """The repeating pattern when keys end with two full rounds of 2 or 3 different steps."""
    for period in (2, 3):
        tail = keys[-2 * period :]
        if len(tail) < 2 * period:
            continue
        pattern = tail[:period]
        if len(set(pattern)) > 1 and tail[period:] == pattern:
            return pattern
    return None


class LoopGuard:
    def __init__(self, max_same=MAX_SAME, max_scrolls=MAX_SCROLLS, max_warnings=MAX_WARNINGS):
        self.max_same = max_same
        self.max_scrolls = max_scrolls
        self.max_warnings = max_warnings
        self._warned = set()

    def check(self, previous, step):
        """previous: the steps tried so far (oldest first); step: the one the model wants now."""
        if step in IGNORED:  # reading changes nothing; the step and time limits still apply
            return Verdict("ok")
        keys = [step_key(s) for s in previous if s not in IGNORED]
        key = step_key(step)
        found = None
        if keys.count(key) >= self.max_same:
            found = (
                ("repeat", key),
                f"I kept repeating '{step}'",
                f"'{step}' was already tried {keys.count(key)} times",
            )
        elif (pattern := _cycle([*keys, key])) is not None:
            found = (
                ("cycle", *pattern),
                f"I went round in circles ({', '.join(pattern)})",
                f"the steps {', '.join(pattern)} are going round in a circle",
            )
        elif key.startswith("scroll") and sum(k.startswith("scroll") for k in keys) >= self.max_scrolls:
            found = (
                ("scroll",),
                f"I scrolled {self.max_scrolls} times without getting anywhere",
                f"you already scrolled {self.max_scrolls} times; every element is already in the list",
            )
        if found is None:
            return Verdict("ok")
        pattern_id, stop_reason, warning = found
        if pattern_id in self._warned or len(self._warned) >= self.max_warnings:
            return Verdict("stop", stop_reason)
        self._warned.add(pattern_id)
        return Verdict("warn", f"NOT done: {warning}. Do something different, or answer fail")
