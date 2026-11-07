"""control.py - carries out a desktop request: parse it, find the element, act, verify.

The steps are intents.parse, screen.snapshot, matching.resolve, hands.execute, then a second
screenshot to check that something on screen changed. If no element name matches and a picker
is given (picker.pick), a model chooses from the element list; that choice is confirmed first.
From the command line it is a dry run unless you pass --live.

Manual test:
    python control.py "can you open file explorer?"
    python control.py --live "click start"
"""
import json
import re
import sys
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import actions
import apps
import chain
import config
import hands
import intents
import llm
import matching
import picker
import policy
import screen

OPEN_KINDS = ("Button", "SplitButton", "ListItem", "MenuItem", "Hyperlink")
HELP = (
    "I can open or click something by name, go to a site, type text, press a key, "
    "or scroll up/down. Try: open file explorer. To work inside another window: "
    "in opera, click the search box. Chains work too: click the search box, type lo-fi, "
    "press enter."
)
# What people call a window -> a regex for its title. "browser" means any known browser.
WINDOW_ALIASES = {
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "code": "Visual Studio Code",
    "explorer": "File Explorer",
    "settings": "Settings",
}
DEFAULT_TRACE = Path(__file__).parent / "logs" / "trace.jsonl"
# Clicking something with one of these words in its name asks for confirmation first.
RISKY_NAME = re.compile(
    r"\b(?:close|exit|quit|delete|remove|uninstall|shut ?down|restart|sign out|log out"
    r"|erase|format|reset)\b"
)
# The model may only click things that navigate. Anything that sounds like an action
# (sync, push, delete, ...) is refused unless the user's own words contain that word.
AI_ACTION_WORDS = re.compile(
    r"\b(?:sync|synchronize|push|pull|publish|commit|send|submit|post|delete|remove|erase"
    r"|uninstall|install|pay|buy|purchase|order|sign out|log out|logout|shut ?down|restart"
    r"|format|reset|close|exit|quit|stop|kill|discard|clear|empty)\b"
)


@dataclass(frozen=True)
class Report:
    ok: bool
    message: str
    choices: tuple = ()  # candidate names when the request matched several things
    changed: bool | None = None  # did the screen visibly change? None = not checked
    retry: bool = False  # nothing was done and the target may simply not be on screen yet
    refused: bool = False  # the safety rules (or you, in a popup) said no: the same step must not be retried
    answer: str = ""  # the autopilot's answer to a question goal ("1889"), read from the page


@dataclass(frozen=True)
class View:
    """What the last observe() looked at."""

    title: str
    truncated: bool = False  # the UI walk ran out of time or nodes before reaching everything
    nodes: int = 0  # how many UI nodes the walk read
    errors: int = 0  # reads that failed and were skipped
    first_error: str = ""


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


def _is_risky(name):
    if matching.is_list_entry(name):  # a chat row: "delete" in a message preview deletes nothing
        return False
    return RISKY_NAME.search(matching.normalize_name(name)) is not None


def action_refusal(name, word):
    """The report for a click on something that sounds like an action the request never mentioned."""
    return Report(
        False,
        f"'{name}' sounds like an action ('{word}') and your request doesn't mention it, "
        "so I won't click it on a guess. Say it in your request if you mean it.",
        refused=True,
    )


# normalize_name turns "don't" into "don t", so a lone "t" is what is left of n't
_NEGATIONS = frozenset({"not", "never", "without", "no", "nor", "avoid", "stop", "neither", "cannot", "dont", "t"})


def asked_for(word, text):
    """Does the person's own text ask for this action? "send it" does; "but don't send it",
    "without sending" and "stop sending" do not (a negation within the 3 words before it).
    When unsure the answer is no: the step is refused, and they can say it again plainly."""
    normalized = matching.normalize_name(text)
    stem = word.removesuffix("e")  # delete -> delet: also deleting, deleted
    for found in re.finditer(rf"\b{re.escape(stem)}\w*", normalized):
        if not _NEGATIONS.intersection(normalized[: found.start()].split()[-3:]):
            return True
    return False


def ai_blocked_word(name, target):
    """The action word that makes an AI-picked element too risky to click, else None."""
    if matching.is_list_entry(name):  # "knoxy: send me the link · 2h" opens a chat, it sends nothing
        return None
    for word in AI_ACTION_WORDS.findall(matching.normalize_name(name)):
        if not asked_for(word, target):
            return word
    return None


_NEXT_STEP = re.compile(
    r"(?:,|;|\bthen\b|\band\b)\s*(?:click|type|press|open|go to|scroll|pick|select|choose"
    r"|text|message|send|search|find|play|watch|write|look up|check|download)\b",
    re.IGNORECASE,
)


def looks_compound(intent):
    """A click/open whose "target" swallowed a second instruction ("..., type lo-fi then pick")."""
    return intent.kind in ("click", "open", "goto") and _NEXT_STEP.search(intent.target) is not None


def _is_type(step):
    return intents.parse(step).kind == "type"


def public_step(step):
    """A step as it may be shown in summaries and logs: typed text is never repeated."""
    return "type (text hidden)" if _is_type(step) else step


def _trace_fields(intent):
    if intent.kind == "unknown":
        return {"intent": "unknown"}
    if intent.kind == "type":
        return {"intent": "type", "chars": len(intent.text)}
    if intent.kind == "scroll":
        return {"intent": "scroll", "amount": intent.amount}
    if intent.kind == "press":
        return {"intent": "press", "key": intent.text}
    fields = {"intent": intent.kind, "target": intent.target}
    if intent.window:
        fields["window"] = intent.window
    return fields


def ask_picker(pick, target, elements, agent_run):
    """Call the picker. Inside an autopilot run it uses the agent's model, so the run never swaps models."""
    if agent_run and config.AGENT_MODEL != config.PICKER_MODEL:
        return pick(target, elements, model=config.AGENT_MODEL)
    return pick(target, elements)


class Controller:
    def __init__(
        self,
        manager,
        *,
        snapshot=screen.snapshot,
        foreground_title=screen.foreground_title,
        find_windows=screen.find_windows,
        sites=None,
        trace=None,
        settle=0.4,
        sleep=time.sleep,
        min_change=0.002,
        pick=None,
        window_at=screen.window_at,
        planner=None,
        notify=None,
        clock=time.monotonic,
        app_index=None,
        move_window=screen.move_to_work_area,
        own_window=screen.is_own_window,
    ):
        self.hands = manager
        self._own_window = own_window  # (hwnd) -> True for Teto's own control panel, which she ignores
        self._move_window = move_window  # (hwnd) -> True when it is on Teto's screen now (screen.move_to_work_area)
        self._snapshot = snapshot
        self._foreground_title = foreground_title
        self._find_windows = find_windows
        self.sites = config.SITES if sites is None else sites
        self.trace = trace or Trace()
        self.settle = settle
        self._sleep = sleep
        self.min_change = min_change
        self._window_at = window_at
        self._pick = pick  # callable(target, elements) -> Element or None, or None
        self._planner = planner  # callable(request) -> list of step strings, or None
        self._notify = notify or (lambda text: None)
        self._clock = clock
        self.app_index = app_index  # apps.AppIndex (installed apps by name), or None: only what is on screen
        self.autopilot = None  # autopilot.Autopilot, set by the program that builds us
        self._agent_goal = None  # the goal while a model-chosen step is running
        self._field = None  # name of the thing we clicked last (where typing would go)
        self._searched = False  # did we just type into a search box by ourselves?
        self.last_view = View("")

    def handle(self, text, *, agent=False):
        """Do a request. agent=True (/agent) hands the whole goal to the autopilot."""
        if agent:
            if self.autopilot is None:
                return Report(False, "The autopilot is not available here.")
            return self.autopilot.run(text)
        steps = intents.split_steps(text)
        first = intents.parse(text)
        unclear = first.kind == "unknown" or looks_compound(first)
        if steps is None and self.autopilot is not None and unclear:
            return self.autopilot.run(text)
        if steps is None and self._planner is not None and unclear:
            planned = self._plan(text)
            if isinstance(planned, Report):
                return planned
            steps = planned
        if steps:
            return self._run_chain(steps)
        return self._handle_one(text)

    def observe(self, window=""):
        """(title of the window in front, its elements) for the autopilot. Raises ScreenError.

        Web pages are big, so this reads with a larger budget than a one-off click does.
        self.last_view says whether even that budget ran out.
        """
        stats = {}
        budget = {
            "timeout": config.AGENT_UIA_TIMEOUT,
            "max_nodes": config.AGENT_UIA_MAX_NODES,
            "stats": stats,
        }
        if window:
            scope = self._resolve_window(window)
            if isinstance(scope, Report):
                raise screen.ScreenError(scope.message)
            title, snap = scope[1], self._snapshot(hwnds=[scope[0]], **budget)
        else:
            title, snap = self._foreground_title(), self._snapshot(**budget)
        self.last_view = View(
            title,
            bool(getattr(snap, "truncated", False)),
            stats.get("nodes", 0),
            stats.get("errors", 0),
            stats.get("first_error", ""),
        )
        return title, snap.elements

    def begin_agent(self):
        """A fresh autopilot run: forget which field was clicked in an earlier request."""
        self._field = None
        self._searched = False

    def act(self, step, goal):
        """Run one model-chosen step. Same rules as a typed request, plus: nothing that sounds
        like an action (send, buy, delete...) is clicked unless the goal itself says so."""
        if intents.parse(step).kind == "type" and self._field is None:
            return Report(False, "Nothing is focused yet: click a text field first, then type.")
        self._agent_goal = goal
        try:
            return self._handle_one(step)
        finally:
            self._agent_goal = None

    def _plan(self, text):
        """Steps from the planner model, [] if it says no, or a failure Report."""
        try:
            steps = self._planner(text)
        except (chain.PlanError, llm.LLMError) as exc:
            return Report(False, f"I couldn't turn that into steps: {exc}")
        if steps:
            self._notify(f"(plan: {' -> '.join(steps)})")
        return steps

    def _handle_one(self, text):
        intent = intents.parse_step(text) if self._agent_goal is not None else intents.parse(text)
        try:
            report = self._dispatch(intent)
        except (actions.ActionError, hands.HandsError, screen.ScreenError) as exc:
            report = Report(False, f"Could not do that: {exc}")
        # Typed text can be a password, so the trace keeps only its length and the outcome.
        message = "(typed text not logged)" if intent.kind == "type" else report.message
        self.trace.log(**_trace_fields(intent), ok=report.ok, message=message)
        return report

    def _run_chain(self, steps):
        """Run the steps in order. Stops at the first failure, on STOP, or when done."""
        total = len(steps)
        if total > config.CHAIN_MAX_STEPS:
            return Report(False, f"That is {total} steps; I do at most {config.CHAIN_MAX_STEPS} in one go.")
        started = self._clock()
        shown = [public_step(step) for step in steps]
        for number, step in enumerate(steps, 1):
            stop = self._should_stop(started)
            if stop:
                return self._chain_report(False, number - 1, total, shown, stop)
            report = self._run_step(step)
            self._notify(f"({number}/{total}) {'ok' if report.ok else 'FAILED'}: {report.message}")
            if not report.ok:
                reason = "typing was not done" if _is_type(step) else report.message
                return self._chain_report(False, number - 1, total, shown, reason)
            if intents.parse(step).kind == "goto" and not self.hands.dry_run:
                self._sleep(config.PAGE_LOAD_WAIT)  # let the page load before the next step
        return self._chain_report(True, total, total, shown, "")

    def _should_stop(self, started):
        if self.hands.aborted:
            return "stopped"
        if self._clock() - started > config.CHAIN_MAX_SECONDS:
            return f"it took longer than {config.CHAIN_MAX_SECONDS} s"
        return None

    def _chain_report(self, ok, done, total, shown, reason):
        if ok:
            message = f"Chain done ({total}/{total}): " + "; ".join(shown)
        else:
            so_far = "; ".join(shown[:done]) or "nothing"
            message = (
                f"Stopped after {done}/{total} steps at '{shown[done] if done < total else '-'}': "
                f"{reason}. Done so far: {so_far}."
            )
        self.trace.log(intent="chain", steps=total, done=done, ok=ok)
        return Report(ok, message)

    def _run_step(self, step):
        """One step, retried a couple of times if its target may not be on screen yet."""
        report = self._handle_one(step)
        tries = 0
        while not report.ok and report.retry and tries < config.CHAIN_RETRIES and not self.hands.aborted:
            tries += 1
            self._notify("(not on screen yet, waiting a moment...)")
            self._sleep(config.CHAIN_RETRY_WAIT)
            report = self._handle_one(step)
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
        if action.kind in ("type", "press") and not self.hands.dry_run:
            title = self._foreground_title()
            if screen.is_own_title(title):
                return Report(
                    False,
                    "My own window is in front, so keys would go into me. "
                    "Click the field you mean in the other window first.",
                )
        decision = self._decide(action)
        if not decision.auto and not self.hands.dry_run and actions.needs_confirmation(action):
            description = actions.describe(action)
            question = f"{description} ({'; '.join(decision.reasons)})" if decision.reasons else description
            if not self.hands.confirm(question):  # the popup says WHY it is asking
                return Report(False, f"denied: {description}", refused=True)
        result = self.hands.execute(action, confirmed=True)
        self._searched = (
            action.kind == "type" and decision.auto and result.ok and policy.is_search_field(self._field)
        )  # Enter after typing a message is never automatic
        if action.kind == "press":
            self._field = None  # whatever we clicked before has moved on
        return Report(result.ok, result.message)

    def _decide(self, action):
        """Policy for typing and key presses (the only actions that normally ask)."""
        if action.kind == "type":
            return policy.type_risk(action.text, self._field, self._foreground_title())
        if action.kind == "press":
            return policy.press_risk(
                "+".join(action.keys), after_search_type=self._searched, window_title=self._foreground_title()
            )
        return policy.Decision(policy.AUTO)

    @staticmethod
    def _window_pattern(name):
        key = name.strip().lower()
        if key in ("browser", "web browser", "my browser"):
            return "(?:" + "|".join(re.escape(h) for h in config.BROWSER_HINTS) + ")$"
        return re.escape(WINDOW_ALIASES.get(key, name.strip()))

    def _open_windows(self, name):
        """(handle, title) of the open windows with that name; never Teto's own."""
        return [match for match in self._find_windows(self._window_pattern(name)) if not screen.is_own_title(match[1])]

    def _resolve_window(self, name):
        """(handle, title) of the window the user named, or a failure Report."""
        found = self._open_windows(name)
        if not found:
            return Report(False, f"I couldn't find a window called '{name}'.", retry=True)
        chosen = found[0]
        if len(found) > 1:  # several matches (popups, other windows): prefer the one in front
            front = self._foreground_title()
            chosen = next((match for match in found if match[1] == front), found[0])
        self._to_work_screen(chosen[0])
        return chosen

    def _to_work_screen(self, hwnd):
        """A window she is told to work in goes to her screen first (config.WORK_SCREEN; never in a dry run, which
        changes nothing). Returns True when it was moved or is there already."""
        if self.hands.dry_run or not config.WORK_SCREEN_MOVE_WINDOWS:
            return False
        try:
            return bool(self._move_window(hwnd))
        except (OSError, screen.ScreenError) as exc:
            self.trace.log(kind="window", ok=False, message=f"could not move the window: {exc}")
            return False

    def _find_and_click(self, intent):
        scope = None
        if intent.window:
            scope = self._resolve_window(intent.window)
            if isinstance(scope, Report):
                return scope
            before = self._snapshot(hwnds=[scope[0]])
        else:
            before = self._snapshot()
        kinds = OPEN_KINDS if intent.kind == "open" else None
        found = matching.resolve(intent.target, before.elements, kinds)
        if found.status == "ambiguous":
            names = tuple(m.element.name for m in found.matches)
            listed = "; ".join(names[:5])
            return Report(False, f"That matches several things: {listed}. Which one?", names)
        ai_pick, fuzzy = False, False
        if found.status == "none" and intent.kind == "click" and not intent.window:
            split = intents.trailing_window(intent.target)  # "File in Visual Studio": File, inside that window
            if split and split[0] and self._open_windows(split[1]):
                return self._find_and_click(replace(intent, target=split[0], window=split[1]))
        if found.status == "none":
            url = intents.to_url(intent.target, self.sites) if intent.kind == "open" else None
            if url:
                return self._open_url(url)
            if intent.kind == "open" and not intent.window:
                started = self._open_app(intent.target)
                if started is not None:
                    return started
            try:
                element = self._ask_picker(intent.target, before.elements, kinds)
            except llm.LLMError as exc:
                message = f"I couldn't find '{intent.target}' by name and the AI helper failed: {exc}"
                return Report(False, message)
            if element is None:
                close = ", ".join(m.element.name for m in found.matches)
                hint = f" Closest: {close}." if close else ""
                message = f"I couldn't find '{intent.target}' on screen.{hint}"
                return Report(False, message, retry=True)
            ai_pick = True
        else:
            element = found.best.element
            fuzzy = found.best.fuzzy  # "play" matched "Pay now" only by spelling: a guess, same rules as AI picks
        return self._click_element(element, intent, before, ai_pick, scope, fuzzy)

    def _open_app(self, name):
        """Start the installed app called `name` (apps.py). None = no such app / no list: carry on as before."""
        if self.app_index is None or not config.APPS_ENABLED:
            return None
        try:
            found = self.app_index.find(name)
        except apps.AppError as exc:
            self.trace.log(kind="apps", ok=False, message=str(exc))
            return None
        if found.status == "none":
            return None
        if found.status == "ambiguous":
            names = tuple(app.name for app in found.apps)
            return Report(False, f"That matches several apps: {'; '.join(names)}. Which one?", names)
        app = found.apps[0]
        decision = policy.app_risk(app.name, fuzzy=found.fuzzy, goal=self._agent_goal)
        question = f"start the app '{app.name}'" + (f" ({'; '.join(decision.reasons)})" if decision.reasons else "")
        if self.hands.dry_run:
            return Report(True, f"[dry run] would {question}")
        if not decision.auto and not self.hands.confirm(question):
            return Report(False, f"Cancelled: {question}", refused=True)
        before = self._foreground_title()
        try:
            self.app_index.start(app)
        except apps.AppError as exc:
            return Report(False, str(exc))
        self._field = None  # whatever we clicked before is gone
        self._searched = False
        shown = self._wait_for_window(app.name, before)
        placed = False
        if shown:
            try:
                windows = [w for w in self._find_windows(re.escape(app.name.split(" (")[0])) if not screen.is_own_title(w[1])]
            except screen.ScreenError:
                windows = []
            placed = sum(bool(self._to_work_screen(handle)) for handle, _ in windows) > 0  # every one of its windows
        where = " on my screen" if placed else ""
        return Report(True, f"started '{app.name}'" + (f" (its window is up{where})" if shown else " (I can't see its window yet)"))

    def _wait_for_window(self, name, before):
        """True once a window with the app's name is on screen, or the window in front changed."""
        pattern = re.escape(name.split(" (")[0])
        tries = max(1, int(config.APPS_LAUNCH_WAIT / config.APPS_LAUNCH_POLL))
        for _ in range(tries):
            self._sleep(config.APPS_LAUNCH_POLL)
            try:
                if self._find_windows(pattern) or self._foreground_title() != before:
                    return True
            except screen.ScreenError:
                return False
        return False

    def _ask_picker(self, target, elements, kinds):
        if self._pick is None:
            return None
        allowed = [e for e in elements if kinds is None or e.kind in kinds]
        return ask_picker(self._pick, target, allowed, self._agent_goal is not None)

    def _click_element(self, element, intent, before, ai_pick, scope=None, fuzzy=False):
        guess = " [AI pick]" if ai_pick else " [close spelling, not the name you said]" if fuzzy else ""
        ai_pick = ai_pick or fuzzy  # a guess either way: confirmation and the action-word check apply
        if ai_pick or self._agent_goal is not None:
            # In agent mode the target was written by the model, so only the USER's goal counts.
            asked = intent.target if self._agent_goal is None else self._agent_goal
            word = ai_blocked_word(element.name, asked)
            if word:
                return action_refusal(element.name, word)
        x, y = element.center
        if self._own_window(self._window_at(x, y)):
            return Report(False, f"My own window (the Teto control panel) is on top of '{element.name}', so I won't "
                                 "click there. Move it off my screen and try again.")  # fmt: skip
        if scope is not None and self._window_at(x, y) != scope[0]:
            message = (
                f"'{element.name}' is in '{scope[1]}', but another window is on top of that "
                "spot, so I won't click there. Bring that window to the front and try again."
            )
            return Report(False, message)
        title = scope[1] if scope else self._foreground_title()
        decision = policy.click_risk(
            risky=_is_risky(element.name), ai_pick=ai_pick, kind=element.kind, window_title=title,
            name=element.name,
        )
        if not decision.auto and not self.hands.dry_run:
            question = f"click '{element.name}' ({'; '.join(decision.reasons)})"
            if not self.hands.confirm(question):
                return Report(False, f"Cancelled: {question}", refused=True)
        self._field = element.name  # typing right after this goes into it
        self._searched = False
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
        label += f" in '{scope[1]}'" if scope else ""
        label += guess
        if not result.ok or self.hands.dry_run:
            return Report(result.ok, label)
        self._sleep(self.settle)
        after = self._snapshot(use_uia=False)
        changed = screen.diff_ratio(before.image, after.image) >= self.min_change
        note = "screen changed" if changed else "nothing visibly changed"
        return Report(True, f"{label} ({note})", changed=changed)

    def _find_browser_window(self):
        for hint in config.BROWSER_HINTS:
            found = self._find_windows(re.escape(hint) + "$")
            if found:
                return hint, found[0][1]
        return None

    def _bring_browser_forward(self):
        """Click the browser's taskbar button, then check that it really is in front."""
        browser = self._find_browser_window()
        if browser is None:
            return Report(False, "I couldn't find an open browser window.")
        hint, title = browser
        suffix = rf"\s*[-\u2013\u2014]\s*{re.escape(hint)}$"
        label = re.sub(suffix, "", screen.clean_name(title), flags=re.IGNORECASE)
        snap = self._snapshot()
        found = matching.resolve(label, snap.elements, ("Button",))
        if found.status != "ok":
            return Report(False, f"I couldn't find your browser's taskbar button ('{label}').")
        element = found.best.element
        x, y = element.center
        action = actions.parse_action({"action": "click", "x": x, "y": y}, snap.size)
        result = self.hands.execute(action)
        text = f"{result.message} -> '{element.name}' (browser)"
        if self.hands.dry_run or not result.ok:
            return Report(result.ok, text)
        for _ in range(6):
            self._sleep(self.settle)
            if is_browser(self._foreground_title()):
                return Report(True, text)
        return Report(
            False, "I clicked the browser's taskbar button, but it did not come forward."
        )

    def _open_url(self, url):
        need_focus = not is_browser(self._foreground_title())
        size = self.hands.screen_size()
        plan = [
            actions.parse_action(data, size)
            for data in (
                {"action": "press", "key": "ctrl+t"},
                {"action": "type", "text": url},
                {"action": "press", "key": "enter"},
            )
        ]
        first = "bring the browser forward, " if need_focus else ""
        steps = "Ctrl+T, type the address, Enter"
        description = f"open {url} in a new browser tab ({first}{steps})"
        decision = policy.url_risk(url, set(self.sites.values()))
        if not decision.auto and not self.hands.dry_run and not self.hands.confirm(description):
            return Report(False, f"Cancelled: {description}", refused=True)
        self._field = None
        self._searched = False
        messages = []
        if need_focus:
            focus = self._bring_browser_forward()
            if not focus.ok:  # never type anything unless a browser is really in front
                return focus
            messages.append(focus.message)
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
            report = Controller(manager, trace=Trace(DEFAULT_TRACE), pick=picker.pick).handle(" ".join(words))
    except hands.HandsError as exc:
        print(f"[error] {exc}")
        return 1
    print(("OK: " if report.ok else "NOT DONE: ") + report.message)
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
