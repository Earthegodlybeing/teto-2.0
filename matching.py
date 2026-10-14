"""matching.py - finds the on-screen element a request is talking about (no AI needed).

Scores element names against what you asked for. A clear winner is accepted, several
close candidates are reported as ambiguous (so Teto can ask instead of guessing), and
nothing close enough is "none".

Read-only manual test against your live screen (it never clicks):
    python matching.py "file explorer"
"""
import difflib
import re
import sys
from dataclasses import dataclass

ACCEPT = 0.75  # minimum score to act on
MARGIN = 0.08  # runner-ups closer than this to the best make the result ambiguous
SHOW = 0.5  # minimum score to list as a suggestion
STOP_WORDS = ("the", "a", "an", "my", "button", "icon", "tab", "app", "application")


@dataclass(frozen=True)
class Match:
    element: object
    score: float
    fuzzy: bool = False  # only a spelling-like match ("play" ~ "Pay now"): a guess, not the name asked for


@dataclass(frozen=True)
class Resolution:
    status: str  # "ok", "ambiguous" or "none"
    matches: tuple  # best first

    @property
    def best(self):
        return self.matches[0] if self.matches else None


def normalize_name(text):
    """Lower-case, drop taskbar noise ("pinned", "1 running window") and punctuation."""
    text = text.lower()
    text = re.sub(r"\b\d+ running windows?\b", " ", text)
    text = re.sub(r"\bpinned\b", " ", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


_LIST_ENTRY = re.compile(r"[·•]\s*\d+\s*(?:s|m|min|h|d|w|y)\s*$", re.IGNORECASE)


def is_list_entry(name):
    """A chat / notification row that ends in its age ("knoxy :3 You: send me the link · 2h").

    Its words are somebody's message, not what clicking it does: clicking only opens the entry.
    """
    return bool(name) and _LIST_ENTRY.search(name) is not None


def normalize_query(text):
    words = normalize_name(text).split()
    kept = [word for word in words if word not in STOP_WORDS]
    return " ".join(kept or words)


def score(query, name):
    """0.0 to 1.0: how well a normalised name matches a normalised query."""
    if not query or not name:
        return 0.0
    if query == name:
        return 1.0
    query_words, name_words = query.split(), name.split()
    extra = len(name_words) - len(query_words)
    if set(query_words) <= set(name_words):
        return 0.9 - min(0.15, 0.01 * extra)  # shorter names are more specific
    if query in name:
        return 0.75 - min(0.1, 0.01 * len(name))
    closest = max(
        [difflib.SequenceMatcher(None, query, name).ratio()]
        + [difflib.SequenceMatcher(None, query, word).ratio() for word in name_words]
    )
    return 0.9 * closest  # typo tolerance


def spelled_alike_only(query, name):
    """True when the name does not contain the query's words or text: only the typo tolerance
    of score() matched it ("send" ~ "Spend 100 coins", "play" ~ "Pay now")."""
    if not query or not name or query == name:
        return False
    return not (set(query.split()) <= set(name.split()) or query in name)


def rank(query, elements, kinds=None, limit=5):
    full = normalize_name(query)  # "new tab" as typed, for exact matches
    query = normalize_query(query)  # "new": the filler word "tab" is dropped
    matches = []
    for element in elements:
        if kinds is not None and element.kind not in kinds:
            continue
        name = normalize_name(element.name)
        value = max(score(query, name), score(full, name))
        if value >= SHOW:
            fuzzy = spelled_alike_only(query, name) and spelled_alike_only(full, name)
            matches.append(Match(element, value, fuzzy))
    matches.sort(key=lambda m: (-m.score, len(m.element.name), m.element.id))
    return matches[:limit]


def resolve(query, elements, kinds=None):
    matches = rank(query, elements, kinds)
    if not matches or matches[0].score < ACCEPT:
        return Resolution("none", tuple(matches[:3]))
    close = [m for m in matches if m.score >= ACCEPT and matches[0].score - m.score < MARGIN]
    if len(close) > 1:
        return Resolution("ambiguous", tuple(close))
    return Resolution("ok", (matches[0],))


def _main(argv):
    import screen  # imported here so the pure logic above has no desktop dependency

    if not argv:
        print(__doc__)
        return 2
    try:
        snap = screen.snapshot()
    except screen.ScreenError as exc:
        print(f"[error] {exc}")
        return 1
    result = resolve(" ".join(argv), snap.elements)
    note = " - the UI walk hit its limit, some elements are missing" if snap.truncated else ""
    print(f"{result.status.upper()} ({len(snap.elements)} elements searched){note}")
    for match in result.matches:
        element = match.element
        label = f"#{element.id} {element.kind} {element.name!r} at {element.center}"
        print(f"  {match.score:.2f}  {label}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
