"""control.py - carries out a desktop request: parse it, find the element, act, verify.

No AI model is involved. The steps are intents.parse, screen.snapshot, matching.resolve,
hands.execute, then a second screenshot to check that something on screen changed.
From the command line it is a dry run unless you pass --live.

Manual test:
    python control.py "can you open file explorer?"
    python control.py --live "click start"
"""
import json
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import actions
import config
import hands
import intents
import matching
import screen

OPEN_KINDS = ("Button", "SplitButton", "ListItem", "MenuItem", "Hyperlink")
HELP = (
    "I can open or click something by name, go to a site, type text, press a key, "
    "or scroll up/down. Try: open file explorer."
)
DEFAULT_TRACE = Path(__file__).parent / "logs" / "trace.jsonl"


@dataclass(frozen=True)
class Report:
    ok: bool
    message: str
    choices: tuple = ()  # candidate names when the request matched several things
    changed: bool | None = None  # did the screen visibly change? None = not checked


class Trace:
    """Appends one JSON line per request. Typed text is never written, only its length."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None

    def log(self, **event):
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), **event}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def is_browser(title, hints=None):
    cleaned = screen.clean_name(title).lower()
    wanted = config.BROWSER_HINTS if hints is None else hints
    return any(cleaned.endswith(hint.lower()) for hint in wanted)


def _trace_fields(intent):
    if intent.kind == "unknown":
        return {"intent": "unknown"}
    if intent.kind == "type":
        return {"intent": "type", "chars": len(intent.text)}
    if intent.kind == "scroll":
        return {"intent": "scroll", "amount": intent.amount}
    if intent.kind == "press":
        return {"intent": "press", "key": intent.text}
    return {"intent": intent.kind, "target": intent.target}


class Controller:
    def __init__(
        self,
        manager,
        *,
        snapshot=screen.snapshot,
        foreground_title=screen.foreground_title,
        sites=None,
        trace=None,
        settle=0.4,
        sleep=time.sleep,
        min_change=0.002,
    ):
        self.hands = manager
        self._snapshot = snapshot
        self._foreground_title = foreground_title
        self.sites = config.SITES if sites is None else sites
        self.trace = trace or Trace()
        self.settle = settle
        self._sleep = sleep
        self.min_change = min_change

    def handle(self, text):
        intent = intents.parse(text)
        try:
            report = self._dispatch(intent)
        except (actions.ActionError, hands.HandsError, screen.ScreenError) as exc:
            report = Report(False, f"Could not do that: {exc}")
        # Typed text can be a password, so the trace keeps only its length and the outcome.
        message = "(typed text not logged)" if intent.kind == "type" else report.message
        self.trace.log(**_trace_fields(intent), ok=report.ok, message=message)
        return report

    def _dispatch(self, intent):
        if intent.kind == "unknown":
            return Report(False, HELP)
        if intent.kind == "scroll":
            return self._simple({"action": "scroll", "amount": intent.amount})
        if intent.kind == "type":
            return self._simple({"action": "type", "text": intent.text})
        if intent.kind == "press":
            return self._simple({"action": "press", "key": intent.text})
        if intent.kind == "goto":
            url = intents.to_url(intent.target, self.sites)
            if url is None:
                known = ", ".join(sorted(self.sites))
                message = f"I only open http(s) addresses and known sites ({known})."
                return Report(False, message)
            return self._open_url(url)
        return self._find_and_click(intent)

    def _simple(self, data):
        action = actions.parse_action(data, self.hands.screen_size())
        result = self.hands.execute(action)
        return Report(result.ok, result.message)

    def _find_and_click(self, intent):
        before = self._snapshot()
        kinds = OPEN_KINDS if intent.kind == "open" else None
        found = matching.resolve(intent.target, before.elements, kinds)
        if found.status == "ambiguous":
            names = tuple(m.element.name for m in found.matches)
            listed = "; ".join(names[:5])
            return Report(False, f"That matches several things: {listed}. Which one?", names)
        if found.status == "none":
            url = intents.to_url(intent.target, self.sites) if intent.kind == "open" else None
            if url:
                return self._open_url(url)
            close = ", ".join(m.element.name for m in found.matches)
            hint = f" Closest: {close}." if close else ""
            return Report(False, f"I couldn't find '{intent.target}' on screen.{hint}")

        element = found.best.element
        x, y = element.center
        click = {
            "action": "click",
            "x": x,
            "y": y,
            "button": intent.button,
            "double": intent.double,
        }
        action = actions.parse_action(click, before.size)
        result = self.hands.execute(action)
        label = f"{result.message} -> '{element.name}'"
        if not result.ok or self.hands.dry_run:
            return Report(result.ok, label)
        self._sleep(self.settle)
        after = self._snapshot(use_uia=False)
        changed = screen.diff_ratio(before.image, after.image) >= self.min_change
        note = "screen changed" if changed else "nothing visibly changed"
        return Report(True, f"{label} ({note})", changed=changed)

    def _open_url(self, url):
        if not is_browser(self._foreground_title()):
            return Report(
                False, "Bring your browser to the front first; I only open addresses in it."
            )
        size = self.hands.screen_size()
        plan = [
            actions.parse_action(data, size)
            for data in (
                {"action": "press", "key": "ctrl+t"},
                {"action": "type", "text": url},
                {"action": "press", "key": "enter"},
            )
        ]
        description = f"open {url} in a new browser tab (Ctrl+T, type the address, Enter)"
        if not self.hands.dry_run and not self.hands.confirm(description):
            return Report(False, f"Cancelled: {description}")
        messages = []
        for index, action in enumerate(plan):
            if index:
                self._sleep(self.settle)
            messages.append(self.hands.execute(action, confirmed=True).message)
        return Report(True, "; ".join(messages))


def _main(argv):
    live = "--live" in argv
    words = [word for word in argv if word != "--live"]
    if not words:
        print(__doc__)
        return 2
    try:
        with hands.Hands(dry_run=not live) as manager:
            report = Controller(manager, trace=Trace(DEFAULT_TRACE)).handle(" ".join(words))
    except hands.HandsError as exc:
        print(f"[error] {exc}")
        return 1
    print(("OK: " if report.ok else "NOT DONE: ") + report.message)
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
