"""webcontrol.py - the autopilot's hands for the Teto browser (a page seen and driven through cdp).

Same surface as control.Controller where the autopilot needs it (observe, act, begin_agent,
hands, trace), same safety rules (policy.py decides auto / ask, a model-chosen click on an action
word is refused unless the goal says it, typing needs a text field the previous click focused,
STOP and dry run are honoured), but nothing here moves the real mouse or presses real keys.

Typed text is never logged or repeated in a report. In a browser, "go to <site>" navigates the
tab directly; there is no address bar to find.
"""
import contextlib
import dataclasses
import re
import time
from urllib.parse import urlsplit

import actions
import cdp
import config
import control
import hands
import intents
import llm
import matching
import policy
import screen
import web
import webpage

_KIND_HINTS = (  # a word in the step that says which of two same-named elements is meant
    (re.compile(r"\b(?:box|field|input|bar|textbox)\b", re.IGNORECASE), ("Edit", "ComboBox")),
    (re.compile(r"\bbutton\b", re.IGNORECASE), ("Button",)),
    (re.compile(r"\blink\b", re.IGNORECASE), ("Hyperlink",)),
    (re.compile(r"\btab\b", re.IGNORECASE), ("TabItem",)),
)
_HINT_WORD = re.compile(r"\s+(?:box|field|input|bar|textbox|link|tab|button)$", re.IGNORECASE)
HELP = "In the browser I can go to a site, click something by name, type text, press a key or scroll."


def top_twin(elements):
    """The top one of same-named links, or of same-named text boxes; None for anything else.

    The model cannot tell such twins apart, and either one does the same job: a search result's
    title and its picture link, or a page's header search box and its own search box (Wikipedia's
    results page, seen 2026-10-14: "Edit Search Wikipedia; ComboBox Search Wikipedia" failed three
    times in a row). Buttons are never twins: two "Remove" buttons usually act on different rows.
    """
    elements = list(elements)
    names = {" ".join(e.name.split()).casefold() for e in elements}
    kinds = {e.kind for e in elements}
    if len(elements) < 2 or len(names) != 1 or not names.pop():
        return None
    if not (kinds <= {"Hyperlink"} or kinds <= set(policy.TEXT_KINDS)):
        return None
    return min(elements, key=lambda e: (e.rect[1], e.rect[0]))


SLOW_ACTION = 3.0  # an action that takes longer than this many seconds says where the time went


class _Laps:
    """A stopwatch with names: lap("click") books the seconds since the last lap under "click"."""

    def __init__(self, clock=time.perf_counter):
        self._clock = clock
        self.began = self._last = clock()
        self.parts = {}

    def lap(self, name):
        now = self._clock()
        self.parts[name] = self.parts.get(name, 0.0) + now - self._last
        self._last = now

    @property
    def total(self):
        return self._last - self.began

    def text(self):
        return ", ".join(f"{name} {seconds:.1f}s" for name, seconds in self.parts.items() if seconds >= 0.05)


def _signature(page):
    return (page.url, page.title, len(page.elements), tuple(e.name for e in page.elements[:60]))


class WebController:
    def __init__(
        self,
        manager,
        *,
        browser=None,
        trace=None,
        sites=None,
        pick=None,
        notify=None,
        sleep=time.sleep,
        settle=0.4,
        max_type=None,
    ):
        self.max_type = actions.MAX_TYPE_CHARS if max_type is None else max_type  # longest text one "type" step may type
        self.hands = manager  # abort, dry_run and confirm() are shared with the desktop side
        self.browser = browser or cdp.Browser()
        self.trace = trace or control.Trace()
        self.sites = config.SITES if sites is None else sites
        self._pick = pick
        self._notify = notify or (lambda text: None)
        self._sleep = sleep
        self.settle = settle
        self._agent_goal = None
        self._step_text = ""
        self._field = None  # name of the thing we clicked last (where typing would go)
        self._searched = False  # did we just type into a search box by ourselves?
        self._laps = None  # the stopwatch of the action in progress
        self.last_view = control.View("")
        self._placed = False  # the browser window was put on Teto's screen once (live only)

    # -- seeing --------------------------------------------------------------------------------

    @contextlib.contextmanager
    def _session(self):
        tab = self.browser.active_tab()
        self._place(tab)
        session = self.browser.open(tab)
        try:
            web.prepare(session)
            self._lap("connect")
            yield session
        finally:
            session.close()

    def _place(self, tab):
        """Once per run, live only: the Teto browser goes to Teto's screen (config.WORK_SCREEN)."""
        if self._placed or self.hands.dry_run or not config.WORK_SCREEN_MOVE_WINDOWS:
            return
        self._placed = True
        place = getattr(self.browser, "place_window", None)
        if place is None:
            return
        try:
            area = self.hands.work_area() if hasattr(self.hands, "work_area") else None
            if area is not None and place(area, tab):
                self._notify("(moved the Teto browser to my screen)")
        except (cdp.CDPError, hands.HandsError, OSError) as exc:
            self.trace.log(kind="browser", ok=False, message=f"could not move the browser window: {exc}")

    def _lap(self, name):
        if self._laps is not None:
            self._laps.lap(name)

    @staticmethod
    def _title(page):
        host = urlsplit(page.url).hostname or ""
        return f"{page.title} ({host})" if host else page.title

    @staticmethod
    def _policy_title(page):
        return f"{page.title} {page.url}"  # the address counts too: instagram.com, /login...

    def observe(self, window=""):
        """(title, elements) of the tab in front. Raises screen.ScreenError.

        A page that is being replaced (right after a click or Enter) can fail a read for a
        moment, so a few tries are made before giving up.
        """
        problem = None
        for _ in range(3):
            try:
                with self._session() as session:
                    page = webpage.read_page(session)
                break
            except cdp.CDPError as exc:
                problem = exc
                self._sleep(0.5)
        else:
            raise screen.ScreenError(str(problem)) from problem
        title = self._title(page)
        self.last_view = control.View(title)
        return title, page.elements

    def read_text(self):
        """The page text for the autopilot's "read page" step (webpage.read_text: from where the
        page is scrolled to, main content only). Read-only. Raises screen.ScreenError."""
        try:
            with self._session() as session:
                return webpage.read_text(session)
        except cdp.CDPError as exc:
            raise screen.ScreenError(str(exc)) from exc

    def begin_agent(self):
        self._field = None
        self._searched = False

    # -- acting --------------------------------------------------------------------------------

    def act(self, step, goal):
        """Run one model-chosen step with the same rules as a typed request."""
        intent = intents.parse_step(step)  # what the model asks to type is typed exactly
        self._agent_goal = goal
        self._step_text = step
        self._laps = _Laps()
        try:
            return self._handle(intent)
        finally:
            self._agent_goal = None
            laps, self._laps = self._laps, None
            laps.lap("the rest")
            if laps.total >= SLOW_ACTION:  # say where the time went, so slowness can be fixed, not guessed
                parts = laps.text()
                self._notify(f"(slow action, {laps.total:.1f}s" + (f": {parts})" if parts else ")"))

    def _handle(self, intent):
        try:
            if self.hands.aborted:
                raise hands.Aborted("stopped")
            report = self._dispatch(intent)
        except (cdp.CDPError, web.UnsupportedKey, hands.HandsError, actions.ActionError) as exc:
            report = control.Report(False, f"Could not do that: {exc}")
        message = "(typed text not logged)" if intent.kind == "type" else report.message
        self.trace.log(**control._trace_fields(intent), ok=report.ok, message=message, via="browser")
        return report

    def _dispatch(self, intent):
        if intent.kind == "unknown":
            return control.Report(False, HELP)
        if intent.kind == "goto":
            return self._goto(intent.target)
        if intent.kind == "type":
            return self._type(intent.text)
        if intent.kind == "press":
            return self._press(intent.text)
        if intent.kind == "scroll":
            return self._scroll(intent.amount)
        return self._click(intent)

    def _confirmed(self, decision, description):
        """True when the action may go ahead: automatic, or the person said yes."""
        if decision.auto:
            return True
        question = f"{description} ({'; '.join(decision.reasons)})" if decision.reasons else description
        return bool(self.hands.confirm(question))

    def _goto(self, target):
        url = intents.to_url(target, self.sites)
        if url is None:
            known = ", ".join(sorted(self.sites))
            return control.Report(False, f"I only open http(s) addresses and known sites ({known}).")
        description = f"open {url} in the Teto browser"
        if self.hands.dry_run:
            return control.Report(True, f"[dry run] would {description}")
        if not self._confirmed(policy.url_risk(url, set(self.sites.values())), description):
            return control.Report(False, f"Cancelled: {description}", refused=True)
        self._field = None
        self._searched = False
        with self._session() as session:
            web.go_to(session, url)
        return control.Report(True, f"opened {url} in the Teto browser")

    def _after_action(self, session, before):
        """Give the page a moment, then wait until a page the action started loading is ready."""
        self._sleep(self.settle)
        web.wait_after_action(session, before)

    def _kind_hint(self):
        """The element kinds a word in the step points at ("click Search box" -> text fields)."""
        for pattern, kinds in _KIND_HINTS:
            if pattern.search(self._step_text):
                return kinds
        return None

    def _resolve(self, intent, elements):
        """Match the target by name. A kind word ("Search box", "Search button") narrows first."""
        kinds = self._kind_hint()
        if kinds:
            fitting = [e for e in elements if e.kind in kinds]
            narrowed = matching.resolve(_HINT_WORD.sub("", intent.target).strip() or intent.target, fitting)
            if narrowed.status == "ok":
                return narrowed
        return matching.resolve(intent.target, elements)

    def _click(self, intent):
        with self._session() as session:
            page = webpage.read_page(session)
            self._lap("read page")
            found = self._resolve(intent, page.elements)
            self._lap("match")
            element, ai_pick, fuzzy, twins = None, False, False, 0
            if found.status == "ok":
                element = found.best.element
                fuzzy = found.best.fuzzy  # only spelled alike ("play" ~ "Pay now"): a guess, same rules as AI picks
            elif found.status == "ambiguous" and (twin := top_twin(m.element for m in found.matches)):
                element = twin
                fuzzy = any(m.fuzzy for m in found.matches)
                twins = len(found.matches)
            elif found.status == "ambiguous":
                names = tuple(f"{m.element.kind} {m.element.name}" for m in found.matches)
                listed = "; ".join(names[:5])
                return control.Report(
                    False,
                    f"That matches several things: {listed}. Say which one, for example "
                    "'click Search box' or 'click Search button'.",
                    names,
                )
            else:
                try:
                    element = (
                        control.ask_picker(self._pick, intent.target, page.elements, self._agent_goal is not None)
                        if self._pick
                        else None
                    )
                    self._lap("AI pick")
                except llm.LLMError as exc:
                    return control.Report(
                        False, f"I couldn't find '{intent.target}' by name and the AI helper failed: {exc}"
                    )
                if element is None:
                    close = ", ".join(m.element.name for m in found.matches)
                    hint = f" Closest: {close}." if close else ""
                    return control.Report(
                        False, f"I couldn't find '{intent.target}' on the page.{hint}", retry=True
                    )
                ai_pick = True
            report = self._click_element(session, page, element, intent, ai_pick, fuzzy)
            if twins and report.ok:
                note = f"{twins} have this name, I took the top one"
                text = report.message
                text = f"{text[:-1]}; {note})" if text.endswith(")") else f"{text} ({note})"
                report = dataclasses.replace(report, message=text)
            return report

    def _click_element(self, session, page, element, intent, ai_pick, fuzzy=False):
        guess = " [AI pick]" if ai_pick else " [close spelling, not the name you said]" if fuzzy else ""
        ai_pick = ai_pick or fuzzy  # a guess either way: confirmation and the action-word check apply
        asked = self._agent_goal if self._agent_goal is not None else intent.target
        if ai_pick or self._agent_goal is not None:
            word = control.ai_blocked_word(element.name, asked)
            if word:
                return control.action_refusal(element.name, word)
        decision = policy.click_risk(
            risky=control._is_risky(element.name),
            ai_pick=ai_pick,
            kind=element.kind,
            window_title=self._policy_title(page),
            name=element.name,
        )
        label = f"click '{element.name}' on '{page.title}'" + guess
        if self.hands.dry_run:
            return control.Report(True, f"[dry run] would {label}")
        if not self._confirmed(decision, label):
            return control.Report(False, f"Cancelled: {label}", refused=True)
        self._field = element.name  # typing right after this goes into it
        self._searched = False
        x, y = element.center
        before = web.page_id(session)
        web.click(session, x, y, button=intent.button, double=intent.double, lap=self._lap)
        self._after_action(session, before)
        self._lap("settle")
        changed = _signature(webpage.read_page(session)) != _signature(page)
        self._lap("re-read")
        note = "page changed" if changed else "nothing visibly changed"
        field = web.focused_field(session)
        if (
            element.kind in policy.TEXT_KINDS
            and not (field and field.get("editable"))
            and web.focus_editable_at(session, x, y)  # the click hit a placeholder over the box
        ):
            field = web.focused_field(session)
        self._lap("focus")
        if element.kind in policy.TEXT_KINDS and field and field.get("editable"):
            note += "; this is a text box and it has focus, so the next step is: type <text>"
        return control.Report(True, f"clicked '{element.name}' ({note})", changed=changed)

    def _type(self, text):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if any(not char.isprintable() and char != "\n" for char in text) or len(text) > self.max_type:
            return control.Report(False, f"I only type printable text up to {self.max_type} characters.")
        if self.hands.dry_run:
            return control.Report(True, f"[dry run] would type {len(text)} characters")
        with self._session() as session:
            field = web.focused_field(session)
            focused_for_you = False
            if not field or not field.get("editable"):
                field = self._focus_the_only_text_box(session)
                if isinstance(field, control.Report):
                    return field
                focused_for_you = True
            if not self._field:  # focused before this run (an earlier question left it there): use its label
                self._field = str(field.get("label") or "").strip() or None
            name = f"Password {self._field}" if field.get("type") == "password" else self._field
            title = session.evaluate("document.title + ' ' + location.href")
            decision = policy.type_risk(text, name, title)
            if not self._confirmed(decision, f"type {len(text)} characters into '{self._field}'"):
                return control.Report(False, "denied: typing was not allowed", refused=True)
            self._lap("checks")
            if policy.is_search_field(name):  # a new search replaces the old one (live: "Eiffel TowerPython...")
                web.select_all_in_field(session)
            web.insert_text(session, text)
            self._lap("insert")
        self._searched = decision.auto and policy.is_search_field(name)  # never after a message
        extra = f" into '{self._field}' (I focused it for you)" if focused_for_you else ""
        return control.Report(True, f"typed {len(text)} characters{extra}")

    def _focus_the_only_text_box(self, session):
        """Nothing editable has focus. If the page has exactly one text box, click it (same rules
        as any click); otherwise say which ones exist. Returns the focused field, or a Report."""
        page = webpage.read_page(session)
        boxes = [
            e for e in page.elements
            if e.kind in policy.TEXT_KINDS and not policy.SECRET_FIELD.search(e.name)
        ]  # fmt: skip
        twin = top_twin(boxes)
        if twin is not None:
            boxes = [twin]  # "Search Wikipedia" twice: either one takes the text
        if len(boxes) != 1:
            names = ", ".join(repr(e.name) for e in boxes[:5])
            where = f"The page has {len(boxes)} text boxes: {names}." if boxes else "I see no text box here."
            return control.Report(False, f"No text field has focus. {where} Click the right one first, then type.")
        box = boxes[0]
        decision = policy.click_risk(
            risky=False, ai_pick=False, kind=box.kind, window_title=self._policy_title(page)
        )
        if not self._confirmed(decision, f"click '{box.name}' on '{page.title}'"):
            return control.Report(
                False, f"Cancelled: click '{box.name}' first, then type.", refused=True
            )
        web.click(session, *box.center)
        self._field = box.name
        self._searched = False
        field = web.focused_field(session)
        if not (field and field.get("editable")) and web.focus_editable_at(session, *box.center):
            field = web.focused_field(session)
        if not field or not field.get("editable"):
            return control.Report(False, f"I clicked '{box.name}' but it did not take the focus.")
        return field

    def _press(self, key):
        keys = actions.parse_action({"action": "press", "key": key}, (1, 1)).keys
        web.check_key(keys)
        combo = "+".join(keys)
        if self.hands.dry_run:
            return control.Report(True, f"[dry run] would press {combo}")
        with self._session() as session:
            title = session.evaluate("document.title + ' ' + location.href")
            decision = policy.press_risk(combo, after_search_type=self._searched, window_title=title)
            if not self._confirmed(decision, f"press {combo}"):
                return control.Report(False, f"denied: press {combo}", refused=True)
            before = web.page_id(session)
            moved = web.press(session, keys)
            self._lap("press")
            self._after_action(session, before)
            self._lap("settle")
        self._field = None  # whatever we clicked before has moved on
        self._searched = False
        if not moved:
            return control.Report(False, "There is no earlier or later page to go to.")
        return control.Report(True, f"pressed {combo}")

    def _scroll(self, amount):
        direction = f"{'up' if amount > 0 else 'down'} {abs(amount)}"
        if self.hands.dry_run:
            return control.Report(True, f"[dry run] would scroll {direction}")
        with self._session() as session:
            web.scroll(session, amount)
        return control.Report(True, f"scrolled {direction}")
