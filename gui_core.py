"""gui_core.py - everything the GUI needs that is not a widget (so it can be tested).

  ConfirmBridge  lets the worker thread ask a yes/no question that the window answers
  Engine         runs Session.handle() in a background thread, one request at a time,
                 and reports progress through emit(kind, payload):
                   "lines"   list of text lines to show
                   "notice"  one dim status line (for example a model-swap warning)
                   "state"   {"busy": bool, "persona": str, "mode": str, "status": str | None}
                   "confirm" description of an action waiting for yes/no
  classify       decides how a line of output should look
  step_number / busy_text   the "working... step 3 done - 34 s" label while a request runs
  JOBS / job_argv / start_question / latest_log   the scripts the Jobs page can start
  JobRunner      runs those scripts as separate processes and streams their output:
                   emit("job", {"id", "text"}) for output, {"id", "exit"} when one ends
  in_background  runs one slow call (for example the model list) off the window's thread
Limit: stop() halts desktop actions and denies a pending question, but a model reply that
is already being generated cannot be interrupted (the HTTP call just finishes).
"""
import codecs
import contextlib
import html
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import voice_core

HERE = Path(__file__).resolve().parent
LOGS = HERE / "logs"


class ConfirmBridge:
    """confirm() is called from the worker thread; answer()/cancel() from the window."""

    def __init__(self, ask, timeout=120):
        self._ask = ask  # called with the description, must not block
        self._timeout = timeout
        self._answers = queue.Queue()

    def confirm(self, description):
        while True:  # forget answers that arrived when nothing was being asked
            try:
                self._answers.get_nowait()
            except queue.Empty:
                break
        self._ask(description)
        try:
            return bool(self._answers.get(timeout=self._timeout))
        except queue.Empty:
            return False  # nobody answered: the safe answer is no

    def answer(self, yes):
        self._answers.put(bool(yes))

    def cancel(self):
        self._answers.put(False)


class Engine:
    def __init__(self, session, hands, bridge, emit, *, status=None):
        self.session = session
        self.hands = hands
        self.bridge = bridge
        self._emit = emit
        self._status = status or (lambda: "")
        self._busy = threading.Lock()

    @property
    def busy(self):
        return self._busy.locked()

    def submit(self, text):
        """Start handling a line in the background. False if empty or already busy."""
        text = text.strip()
        if not text or not self._busy.acquire(blocking=False):
            return False
        threading.Thread(target=self._run, args=(text,), daemon=True).start()
        return True

    def refresh(self):
        """Update the status bar in the background (no-op while a request is running)."""
        if self._busy.acquire(blocking=False):
            threading.Thread(target=self._run, args=(None,), daemon=True).start()

    def set_live(self, live):
        """Switch between Live (chat requests really click and type) and Dry run (they only describe) while the
        window runs (Dawid 2026-10-23: a Live button). False while a request is running: it keeps the mode it
        started with, and the switch waits until it is done or stopped."""
        if self.busy:
            return False
        self.hands.dry_run = not live
        if hasattr(self.session, "dry_run"):
            self.session.dry_run = not live
        return True

    def stop(self):
        self.hands.abort()
        self.bridge.cancel()
        self._emit("notice", "(stop requested: no more desktop actions will run)")

    def _state(self, busy):
        status = None
        if not busy:
            try:
                status = self._status()
            except Exception:  # noqa: BLE001 - a broken status check must never break the window
                status = "unknown"
        mode = getattr(self.session, "chat_mode", "default")  # who answers chat (main.CHAT_MODES)
        return {"busy": busy, "persona": self.session.current, "mode": mode, "status": status}

    def _run(self, text):
        # The lock is already held by whoever started this thread; release exactly once.
        lines, state = [], None
        try:
            if text is not None:
                self.hands.reset_abort()
                self._emit("state", self._state(True))
                try:
                    lines = self.session.handle(text)
                except Exception as exc:  # noqa: BLE001 - the worker must report, never die silently
                    lines = [f"[error] unexpected: {exc}"]
            state = self._state(False)
        finally:
            self._busy.release()
        if lines:
            self._emit("lines", lines)
        if state is not None:
            self._emit("state", state)


def classify(line):
    """How a line should look: teto/miku/neru, ok, fail, note or plain."""
    head = line.split(">", 1)[0].strip().lower()
    if ">" in line and head in {"teto", "miku", "neru"}:
        return head
    if line.startswith("[done]"):
        return "ok"
    if line.startswith(("[not done]", "[error]")):
        return "fail"
    if line.startswith("("):
        return "note"
    return "plain"


_TAGS = (("[done]", "Done", "ok"), ("[not done]", "Not done", "fail"), ("[error]", "Error", "fail"))


def _escape(text):
    return html.escape(text).replace("\n", "<br>")


def render_line(line, kind, colors, display="sans-serif"):
    """One transcript entry as Qt rich text. Everything from outside is escaped (web pages name the elements
    Teto talks about, so their text must never become markup)."""
    if kind in ("teto", "miku", "neru", "you") and ">" in line:
        name, body = line.split(">", 1)
        chip = (f'<span style="background-color:{colors[kind]}; color:{colors["bg"]}; font-family:\'{display}\'; '
                f'font-weight:600;">&nbsp;{_escape(name.strip())}&nbsp;</span>')  # fmt: skip
        return (f'<p style="margin-top:18px; margin-bottom:2px; line-height:135%;">{chip}<br>'
                f'<span style="color:{colors["plain"]};">{_escape(body.strip())}</span></p>')  # fmt: skip
    for prefix, label, tag in _TAGS:
        if line.startswith(prefix):
            return (f'<p style="margin-top:8px; margin-bottom:0px;"><span style="color:{colors[tag]}; font-weight:600;">'
                    f'{label}</span>&nbsp;&nbsp;<span style="color:{colors["plain"]};">{_escape(line[len(prefix):].strip())}'
                    "</span></p>")  # fmt: skip
    if kind == "note":
        return f'<p style="margin-top:6px; margin-bottom:0px; color:{colors["note"]}; font-size:12px;">{_escape(line)}</p>'
    return f'<p style="margin-top:6px; margin-bottom:0px; color:{colors.get(kind, colors["plain"])};">{_escape(line)}</p>'


_STEP = re.compile(r"\(step (\d+)\)")


def step_number(line):
    """N from a progress line like "(step 3) click Search -> ok: ...", else None."""
    match = _STEP.match(line)
    return int(match.group(1)) if match else None


def busy_text(seconds, step=None):
    """The label shown while a request runs: how long, and the last step that finished."""
    seconds = max(0, int(seconds))
    parts = []
    if step is not None:
        parts.append(f"step {step} done")
    if seconds >= 60:
        parts.append(f"{seconds // 60} min {seconds % 60:02d} s")
    elif seconds >= 1:
        parts.append(f"{seconds} s")
    return "working..." + (" " + " - ".join(parts) if parts else "")


def elapsed_text(seconds):
    """'12 s', '3 min 04 s', '1 h 05 min' for how long a job has been running."""
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600} h {seconds % 3600 // 60:02d} min"
    if seconds >= 60:
        return f"{seconds // 60} min {seconds % 60:02d} s"
    return f"{seconds} s"


# -- jobs: the scripts that run on their own -------------------------------------------------------


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    kind: str  # "flag" (a switch), "number" (flag + whole number), "value" (flag + text), "text" (the free argument),
    #            "choice" (flag + one of `choices`)
    flag: str = ""
    default: object = None
    tip: str = ""
    low: int = 1
    high: int = 600
    choices: tuple = ()
    skip_default: bool = False  # a number that is left out of the command line while it has its default (hours = 0)
    harmless: bool = False  # a flag that, when ticked, makes the job do nothing by itself (no start question)


@dataclass(frozen=True)
class Job:
    id: str
    title: str
    group: str
    script: str
    about: str  # what it does, in plain words
    acts: str  # what it does by itself once started (shown before it starts)
    options: tuple = ()
    browser: bool = True  # needs the Teto browser's front tab (only one such job at a time)
    log_prefix: str = ""  # logs/<prefix>-<time>.md, or a fixed file name
    answers: bool = False  # it may ask questions in its output (y / n / quit buttons)
    paste_box: bool = False  # the Claude review: the packet to copy and a box for Claude's answer
    result_box: bool = False  # a box with its newest log (the result at the top), updated while it runs


_CHAT_OPTIONS = (
    Option("ask", "Ask me before every send", "flag", "--ask", False,
           "Teto shows each draft here and waits for y (send), n (skip), e (edit) or q (quit)."),
    Option("hours", "Watch for (hours)", "number", "--hours", 0,
           "How long Teto keeps watching the chat: hours plus minutes, at most 24 hours in all.", 0, 24, skip_default=True),
    Option("minutes", "and (minutes)", "number", "--minutes", 10, "The minutes on top of the hours (0 to 59).", 0, 59),
    Option("once", "Answer the newest message once, then stop", "flag", "--once", False),
    Option("style", "Reply style", "choice", "--style", "teto",
           "Who writes the replies: Teto or Miku, Ese AI (Discord only), or Neru (Discord only; large, slow local model).",
           choices=("teto", "miku", "ese-ai", "neru")),
    Option("no_signature", "No \" - by teto\" / \" - by miku\" at the end", "flag", "--no-signature", False),
    Option("no_intro", "No \"Hi! I'm Teto\" / \"Hi! I'm Miku\" first", "flag", "--no-intro", False),
)  # fmt: skip


CHAT_APPS = {"whatsapp": "WhatsApp", "instagram": "Instagram", "messenger": "Messenger", "discord": "Discord"}
CHOICE_LABELS = {**CHAT_APPS, "diff": "My diff", "duel": "Code duel", "ese-ai": "Ese AI"}  # how a drop-down shows a choice (else: its name, capitalized)


def choice_label(choice):
    return CHOICE_LABELS.get(choice, str(choice).capitalize())

_APP_OPTION = Option("app", "App", "choice", "--app", "whatsapp",
                     "The app whose chat is open and in front in the Teto browser (you log in yourself).",
                     choices=tuple(CHAT_APPS))  # fmt: skip
_CHAT_JOB_OPTIONS = (_APP_OPTION, *_CHAT_OPTIONS,
    Option("kind", "Discord: chat type", "choice", "--kind", "auto",
           "Only for Discord. Auto: a server channel or a group DM with 3 or more people is a group, anything else a "
           "1:1 chat. Direct: answer every new message. Group: answer only messages that ping you (a @mention or a "
           "reply to you).",
           choices=("auto", "direct", "group")),
)  # fmt: skip


def _problem(tip):
    return Option("problem", "Problem (empty = the built-in one)", "text", "", "", tip)


JOBS = (
    Job("chat", "Chat in an app", "Chats and AIs", "run_chat.py",
        "Teto answers new messages in her own voice in the chat that is open and in front in the Teto browser: "
        "WhatsApp, Instagram, Messenger or Discord (pick the app). Discord: a direct message gets every message "
        "answered, a group or server channel only the messages that ping you; Discord's rules forbid automating an "
        "account, so use it with friends who know. In a group, mentioning Teto or Miku in your own message also calls "
        "her. Instagram, Messenger and Discord are not tried live much yet.",
        "Teto will answer new messages by herself in the {app} chat that is open and in front in the Teto browser "
        "(every new message until the watch time ends, 20 s apart, links and numbers are never sent).",
        _CHAT_JOB_OPTIONS, log_prefix="whatsapp|instagram|messenger|discord", answers=True),
    Job("meetup", "AI meetup", "Chats and AIs", "run_meetup.py",
        "Talk: Teto hosts any mix of AIs on ONE problem: tick who joins. She says hello to each in turn, passes every answer "
        "on round the circle with a line of her own, and asks ALL of them to confirm before she calls it solved. "
        "ChatGPT and DeepSeek talk in their tabs in the Teto browser (logged in by you); Codex answers read-only from "
        "an empty folder; Solver Teto (Teto herself, no swap), Neru and Miku run in LM Studio on this PC. The Result box shows the answer and the whole talk, "
        "also while it runs (saved as logs/meetup-<time>.md). Code duel: Teto, ChatGPT and DeepSeek each write code for "
        "the problem, hunt for bugs in the others' code, then vote for the best (the ticks are ignored).",
        "Teto will type into the ticked chat sites in the Teto browser by herself (they must be logged in), start "
        "Codex on your ChatGPT account if ticked (it uses your Codex limits, read-only) and ask Neru or Miku in LM "
        "Studio if ticked (Neru is big: loading it, and swapping with Teto's model, can take minutes). A code duel "
        "types into chatgpt.com and chat.deepseek.com (both logged in); stopping it early loses its log.",
        (
            Option("kind", "Kind", "choice", "--kind", "talk",
                   "Talk: the ticked AIs solve one problem together. Code duel: Teto, ChatGPT and DeepSeek write code "
                   "and vote (the ticks are ignored).", choices=("talk", "duel")),
            Option("chatgpt", "ChatGPT (Teto browser)", "flag", "--chatgpt", True),
            Option("deepseek", "DeepSeek (Teto browser)", "flag", "--deepseek", True),
            Option("codex", "Codex (read-only, your Codex limits)", "flag", "--codex", False),
            Option("teto", "Teto herself (LM Studio, the host's model: no swap)", "flag", "--teto", False),
            Option("neru", "Neru (LM Studio, big and slow)", "flag", "--neru", False),
            Option("miku", "Miku (LM Studio)", "flag", "--miku", False),
            _problem("Any problem with a checkable answer (Talk; nothing ticked means ChatGPT and DeepSeek), or a "
                     "small Python function with examples (Code duel)."),
        ), log_prefix="meetup|code_challenge", result_box=True),
    Job("grow", "Grow Teto", "Teto herself", "run_grow.py",
        "Teto gets new code, safely. Auto: Codex writes it from your idea (logs/idea.txt); if Codex fails, Antigravity "
        "tries. Or give a diff you wrote. Only toolbox.py, commands.py and new test_grow_*.py may change; the whole "
        "suite and ruff must pass; then one commit on its own branch (the teto2-grow folder) and the review packet. "
        "Neru takes a first look; Claude has the last word in the review box below (Copy packet, paste into a NEW "
        "Claude chat, paste its whole answer back, Read answer: approve, change or reject; anything else is "
        "\"unclear\", never a yes). Merging stays yours.",
        "Teto will make a local git branch in a folder next to the Teto folder and run the whole test suite twice and "
        "ruff there (this runs the new code inside the tests). Codex uses your Codex limits (only that folder, network "
        "off); Antigravity your Google limits (text only); Neru loads in LM Studio if ticked; with ANTHROPIC_API_KEY "
        "the packet goes to the Anthropic API. Main, your working copy and GitHub are never touched. 3 to 25 minutes.",
        (
            Option("by", "Who writes it", "choice", "--by", "auto",
                   "Auto: Codex first, Antigravity if Codex is missing or fails. Codex / Antigravity: only that one. "
                   "Diff: the diff file you wrote goes through the same gate.",
                   choices=("auto", "codex", "antigravity", "diff")),
            Option("idea", "Idea file", "value", "--idea", "logs/idea.txt", "Your idea, word for word."),
            Option("diff", "Diff file (only for Diff)", "value", "--diff", "logs/change.diff",
                   "The unified diff you wrote (git diff > logs/change.diff). Codex ignores it."),
            Option("slug", "Branch name (a few words)", "value", "--slug", "", "Empty: the first words of the idea."),
            Option("not_tested", "Not tested (optional)", "value", "--not-tested", "", "Goes into the review packet."),
            Option("no_baseline", "Skip the clean run first (saves about 90 s)", "flag", "--no-baseline", False,
                   "The clean run tells a broken worktree from a broken change: keep it unless you are sure."),
            Option("no_review", "No automatic review", "flag", "--no-review", False,
                   "No Neru first look and no Claude through the Anthropic API (that one needs ANTHROPIC_API_KEY, a few "
                   "cents). The packet still waits in the review box for you to paste."),
            Option("neru", "Neru takes a first look (local, free)", "flag", "--neru", True,
                   "Without an Anthropic API key, Neru (the big model in LM Studio) reviews a passed change first: free, "
                   "nothing leaves the PC, but it loads for a minute or two. Claude by hand stays the last word."),
            Option("probe", "Only check that it is there (sends nothing)", "flag", "--probe", False,
                   "Prints where Codex or Antigravity (agy) is and its version, and nothing else runs.", harmless=True),
        ), browser=False, log_prefix="grow", paste_box=True),
    Job("voiceid", "Teach Teto your voice", "Teto herself", "setup_voice_id.py",
        "Only your voice wakes her: you say a few short phrases (\"Hey Teto, open notepad\"...) and she keeps a voice "
        "print, numbers that describe your voice (data/voice_id.json; never sound; delete it and she forgets). The first "
        "run installs sherpa-onnx (about 2 MB) into the voice add-on and downloads a speaker model (about 26 MB).",
        "Teto will listen to the microphone for the phrases shown here (Voice listening pauses meanwhile and comes back "
        "after). Speak each phrase when it appears, from where you usually sit.",
        (Option("count", "Phrases", "number", "--count", 8, "More phrases make a steadier voice print (3 to 15).",
                low=3, high=15),),
        browser=False),
    Job("checks", "Tests and lint", "Teto herself", "run_checks.py",
        "Runs every unit test, then ruff. Nothing is clicked or typed.",
        "", browser=False, log_prefix="checks.txt"),
)  # fmt: skip
JOB_BY_ID = {job.id: job for job in JOBS}


def defaults(job):
    return {option.key: option.default for option in job.options}


def job_argv(job, values):
    """The command-line arguments for the script, from the values on the page (missing = default)."""
    args, free = [], []
    for option in job.options:
        value = values.get(option.key, option.default)
        if option.key == "style" and value in {"ese-ai", "neru"} and values.get("app", "whatsapp") != "discord":
            value = option.default
        if option.kind == "flag":
            if value:
                args.append(option.flag)
        elif option.kind == "number":
            try:
                number = int(value)
            except (TypeError, ValueError):
                number = int(option.default)
            number = min(max(number, option.low), option.high)
            if not (option.skip_default and number == option.default):
                args += [option.flag, str(number)]
        elif option.kind == "value":
            text = " ".join(str(value or "").split())
            if text:
                args += [option.flag, text]
        elif option.kind == "choice":
            if value in option.choices and value != option.default:  # the default is what the script does anyway
                args += [option.flag, str(value)]
        elif option.kind == "text":
            text = " ".join(str(value or "").split())
            if text:
                free.append(text)
    return args + free


def start_question(job, values):
    """The yes/no question before a job starts, or "" for a job that does nothing by itself."""
    if not job.acts or any(option.harmless and values.get(option.key) for option in job.options):
        return ""
    miku = values.get("style") == "miku" and any(option.key == "style" for option in job.options)
    ese_ai = values.get("style") == "ese-ai" and values.get("app") == "discord"
    neru = values.get("style") == "neru" and values.get("app") == "discord"
    who = "Neru" if neru else "Ese AI" if ese_ai else "Miku" if miku else "Teto"
    app = CHAT_APPS.get(values.get("app"), CHAT_APPS["whatsapp"])
    title = f"{job.title} ({app})" if "{app}" in job.acts else job.title
    if values.get("ask"):
        return f"Start {title}? {who} drafts every reply and waits for your answer on this page before sending."
    acts = job.acts.replace("{app}", app)
    return f"Start {title}? " + (acts.replace("Teto will", f"{who} will") if (miku or ese_ai or neru) else acts)


def latest_log(job, logs=LOGS):
    """The newest log file this job wrote, or None."""
    if not job.log_prefix:
        return None
    if "." in job.log_prefix:
        path = logs / job.log_prefix
        return path if path.is_file() else None
    found = [path for prefix in job.log_prefix.split("|") for path in logs.glob(f"{prefix}-*.md")]
    found.sort(key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


STILL_RUNNING = "Result: RUNNING"


def result_text(job, running, logs=None):
    """(file name, text) of the job's newest log for its Result box; ("", "") when there is none yet. A log that
    still says RUNNING while the job is not running was cut short (Stop, or a crash): the box says so."""
    path = latest_log(job, LOGS if logs is None else logs)
    if path is None:
        return "", ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return path.name, f"(could not read {path.name}: {exc})"
    if not running and STILL_RUNNING in text:
        text = text.replace(STILL_RUNNING, "Result: STOPPED - the job ended before the talk was over (Stop pressed, "
                            "or an error: the output below says which). The talk so far:", 1)  # fmt: skip
    return path.name, text


def browser_conflict(job, running):
    """The title of a running job that needs the Teto browser too ("" when this one may start)."""
    if not job.browser:
        return ""
    for other in running:
        if other != job.id and JOB_BY_ID[other].browser:
            return JOB_BY_ID[other].title
    return ""


class JobRunner:
    """Starts job scripts as separate processes (their own safety gates stay in charge) and streams their
    output back through emit("job", ...). One process per job id."""

    def __init__(self, emit, *, popen=subprocess.Popen, python=sys.executable, root=HERE, on_finish=None):
        self._emit = emit
        self._popen = popen
        self._python = python
        self._root = Path(root)
        self._on_finish = on_finish  # on_finish(job_id, exit code, seconds, last output, stopped by you) when a job ends
        self._procs = {}
        self._started = {}
        self._stopped = set()
        self._lock = threading.Lock()

    def running(self):
        with self._lock:
            return [job_id for job_id, proc in self._procs.items() if proc.poll() is None]

    def is_running(self, job_id):
        return job_id in self.running()

    def start(self, job, argv):
        """False when this job is already running."""
        with self._lock:
            old = self._procs.get(job.id)
            if old is not None and old.poll() is None:
                return False
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            proc = self._popen(
                [self._python, "-u", str(self._root / job.script), *argv], cwd=str(self._root), env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags,
            )  # fmt: skip
            self._procs[job.id] = proc
            self._started[job.id] = time.monotonic()
            self._stopped.discard(job.id)
        threading.Thread(target=self._read, args=(job.id, proc), daemon=True).start()
        return True

    def _read(self, job_id, proc):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        stream = proc.stdout
        last = ""  # the end of the output, for the job's memory note
        while True:
            chunk = stream.read1(4096) if hasattr(stream, "read1") else stream.read(4096)
            if not chunk:
                break
            text = decoder.decode(chunk)
            if text:
                last = (last + text)[-1500:]
                self._emit("job", {"id": job_id, "text": text.replace("\r\n", "\n")})
        tail = decoder.decode(b"", final=True)
        if tail:
            last = (last + tail)[-1500:]
            self._emit("job", {"id": job_id, "text": tail})
        code = proc.wait()
        for pipe in (stream, getattr(proc, "stdin", None)):  # give the pipes back (a job can run many times a day)
            try:
                if pipe is not None:
                    pipe.close()
            except (OSError, ValueError):
                pass
        self._emit("job", {"id": job_id, "exit": code})
        if self._on_finish is not None:
            with self._lock:
                seconds = time.monotonic() - self._started.get(job_id, time.monotonic())
                stopped = job_id in self._stopped
            with contextlib.suppress(Exception):  # a note that cannot be filed must never break the job's end
                self._on_finish(job_id, code, seconds, last.replace("\r\n", "\n"), stopped)

    def answer(self, job_id, text):
        """Type a line into the job (for its y / n questions). False when it is not running."""
        with self._lock:
            proc = self._procs.get(job_id)
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return False
        try:
            proc.stdin.write((text + "\n").encode("utf-8"))
            proc.stdin.flush()
        except (OSError, ValueError):  # ValueError: the job ended a moment ago and its pipe is closed
            return False
        return True

    def stop(self, job_id):
        """End the job's process at once. False when it was not running."""
        with self._lock:
            proc = self._procs.get(job_id)
        if proc is None or proc.poll() is not None:
            return False
        with self._lock:
            self._stopped.add(job_id)  # so its memory note says "stopped by you", not "failed"
        proc.kill()
        return True

    def stop_all(self):
        return [job_id for job_id in self.running() if self.stop(job_id)]


class VoiceListener:
    """Starts voice_worker.py in the voice venv and turns the "@voice {json}" lines it prints into
    emit("voice", event). Nothing else crosses over: the window only ever sees recognised commands."""

    def __init__(self, emit, *, popen=subprocess.Popen, root=HERE, python=None, args=()):
        self._emit = emit
        self._popen = popen
        self._root = Path(root)
        self._python = Path(python) if python else voice_core.voice_python(root)
        self._args = list(args)
        self._proc = None
        self._lock = threading.Lock()

    def set_args(self, args):
        """Options for the next start (the Settings page can change them while the window is open)."""
        self._args = list(args)

    def missing(self):
        """Why the voice add-on cannot start (not installed), else None."""
        if not self._python.exists():
            return "the voice add-on is not installed yet: run  python setup_voice.py  once"
        if not (self._root / "voice_worker.py").exists():
            return "voice_worker.py is missing"
        return None

    def running(self):
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start(self):
        """None when started (or already running), else the reason it could not start."""
        problem = self.missing()
        if problem:
            return problem
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return None
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            try:
                proc = self._popen(
                    [str(self._python), "-u", str(self._root / "voice_worker.py"), *self._args],
                    cwd=str(self._root), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, creationflags=flags,
                )  # fmt: skip
            except OSError as exc:
                return f"could not start the listener: {exc}"
            self._proc = proc
        threading.Thread(target=self._read, args=(proc,), daemon=True).start()
        return None

    def _read(self, proc):
        tail = []
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        buffer = ""
        stream = proc.stdout
        while True:
            chunk = stream.read1(4096) if hasattr(stream, "read1") else stream.read(4096)
            if not chunk:
                break
            buffer += decoder.decode(chunk)
            *lines, buffer = buffer.split("\n")
            for line in lines:
                event = voice_core.decode(line)
                if event is not None:
                    self._emit("voice", event)
                elif line.strip():
                    tail = [*tail, line.strip()][-8:]
        code = proc.wait()
        for pipe in (stream, getattr(proc, "stdin", None)):
            try:
                if pipe is not None:
                    pipe.close()
            except (OSError, ValueError):
                pass
        with self._lock:
            current = self._proc is proc
        self._emit("voice", {"event": "exit", "code": code, "tail": tail, "current": current})

    def send(self, word):
        """Tell the running listener something ("mute" while Teto talks, "unmute" after). False if it is not running."""
        with self._lock:
            proc = self._proc
        stream = getattr(proc, "stdin", None)
        if proc is None or stream is None or proc.poll() is not None:
            return False
        try:
            stream.write(f"{word}\n".encode())
            stream.flush()
        except (OSError, ValueError):
            return False
        return True

    def stop(self):
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=5)  # let Windows release the process before anything else touches its folder
            except subprocess.TimeoutExpired:
                pass
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except (OSError, ValueError):
                pass
            return True
        return False


def in_background(call, emit, kind):
    """Run call() in a thread; emit(kind, result) afterwards, or emit(kind, ["[error] ..."]) if it raised."""

    def run():
        try:
            result = call()
        except Exception as exc:  # noqa: BLE001 - a status check must never break the window
            result = [f"[error] {exc}"]
        emit(kind, result)

    threading.Thread(target=run, daemon=True).start()


def pick_font(candidates, available):
    """The first family in candidates that this PC has (case does not matter), else the last candidate."""
    have = {name.casefold(): name for name in available}
    for name in candidates:
        if name.casefold() in have:
            return have[name.casefold()]
    return candidates[-1]


# -- Home page and the status orb: what Teto is doing right now -----------------------------------------
# Dawid 2026-10-23: "remake the gui so it looks better", Teto-themed, with a Home page and a status orb, using his
# own reference pictures. The pictures are HIS files in data/theme/ (git-ignored: fan art is not ours to commit);
# without them the window draws a plain heart instead.
THEME_DIR = HERE / "data" / "theme"
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
STATES = ("speaking", "listening", "thinking", "working", "alert", "ready", "idle")  # strongest first
_MOODS = {  # which picture each state shows: the first name found in data/theme wins
    "speaking": ("speaking", "happy", "idle"),
    "listening": ("listening", "playful", "idle"),
    "thinking": ("thinking", "idle"),
    "working": ("working", "thinking", "idle"),
    "alert": ("alert", "playful", "idle"),
    "ready": ("ready", "happy", "idle"),
    "idle": ("idle",),
}
_QUIPS = {  # Teto's own little lines on the Home page (written for this window)
    "speaking": ("Shh, I'm talking.", "Listen closely, this is the good part."),
    "listening": ("I'm all ears. Well, all drills.", "Go on, I'm listening :)"),
    "thinking": ("Hold on, my two brain cells are arguing.", "Thinking... don't rush a genius."),
    "working": ("Jobs running. I'm basically a CEO now.", "Busy busy. Bread break later."),
    "alert": ("Psst! Your friends left messages for you.", "Somebody wants you. Check the bell."),
    "ready": ('Ears on. Say "hey Teto" and make it interesting.', "Waiting for my cue, boss."),
    "idle": ("Bread first. Then world domination.", "Not idle. Buffering cuteness.",
             "Poke me with a command, I dare you."),
}


def teto_state(*, voice_on=False, hearing=False, busy=False, speaking=False, jobs=0, unread=0):
    """One word for what Teto is doing (STATES, strongest first): talking beats listening beats thinking..."""
    if speaking:
        return "speaking"
    if hearing:
        return "listening"
    if busy:
        return "thinking"
    if jobs:
        return "working"
    if unread:
        return "alert"
    return "ready" if voice_on else "idle"


def state_text(state, *, jobs=0, unread=0):
    """(short label, one line of detail) for the orb and the Home page."""
    jobs_word = f"{jobs} job{'s' if jobs != 1 else ''}"
    return {
        "speaking": ("Talking", "reading her answer aloud"),
        "listening": ("Listening", "say your command"),
        "thinking": ("Thinking", "working on your request"),
        "working": ("Working", f"{jobs_word} running"),
        "alert": ("Something new", f"{unread} notification{'s' if unread != 1 else ''} for you"),
        "ready": ("Ready", 'say "hey Teto"'),
        "idle": ("Idle", "voice is off"),
    }.get(state, ("Idle", ""))


UI_DIR = HERE / "assets" / "ui"  # Dawid's own drawings in Teto's colours (tools/make_ui_art.py): the frame and the faces
FACE_FPS = 8  # mouth pictures a second while she talks
FACE_TALK = ("talk1", "talk2", "open", "talk2", "talk1", "open", "talk1", "talk1", "talk2", "open")
BLINK_EVERY, BLINK_FOR = 4.6, 0.14  # seconds: she blinks while she is awake
FRAME_GLITCH = ("glitch1", "glitch2", "glitch1", "glitch3", "glitch4", "glitch3")  # Dawid's animation, in his order
GLITCH_FPS = 12  # pictures a second during a glitch: the whole burst takes half a second
GLITCH_PAUSES = (9.0, 6.0, 13.0, 7.5)  # seconds of calm between two bursts, in turn (it must not tick like a clock)


def frame_name(since):
    """Which frame picture the Home card shows `since` seconds after a glitch burst began (a file
    assets/ui/<name>.png): his glitch pictures one after the other, then the calm frame again."""
    step = int(since * GLITCH_FPS) if since >= 0 else -1
    return f"frame_{FRAME_GLITCH[step]}" if 0 <= step < len(FRAME_GLITCH) else "frame"


def face_name(state, seconds):
    """Which face the Home card shows (a file assets/ui/face_<name>.png) for her state, `seconds` after the card
    appeared: asleep when idle, angry when something waits for Dawid, a blank stare while she thinks,
    a moving mouth while she talks, otherwise open eyes that blink now and then (never while she listens)."""
    if state == "idle":
        return "closed"
    if state == "alert":
        return "angry"
    if state == "thinking":
        return "think"
    if state == "speaking":
        return FACE_TALK[int(max(seconds, 0.0) * FACE_FPS) % len(FACE_TALK)]
    if state != "listening" and max(seconds, 0.0) % BLINK_EVERY > BLINK_EVERY - BLINK_FOR:
        return "closed"
    return "open"


def theme_images(folder=THEME_DIR):
    """{name without extension, lower case: path} for the pictures in data/theme ({} when there is none)."""
    try:
        files = sorted(Path(folder).iterdir())
    except OSError:
        return {}
    found = {}
    for path in files:
        if path.is_file() and path.suffix.lower() in IMAGE_TYPES:
            found.setdefault(path.stem.lower(), path)
    return found


def mood_image(images, state):
    """The picture for a state: its own, else the next mood that fits, else any picture, else None."""
    for name in _MOODS.get(state, ("idle",)):
        if name in images:
            return images[name]
    return next(iter(images.values()), None)


def greeting(hour, name="Dawid"):
    if hour < 5:
        return f"Still up, {name}?"
    if hour < 12:
        return f"Good morning, {name}"
    if hour < 18:
        return f"Good afternoon, {name}"
    return f"Good evening, {name}"


def quip(state, turn=0):
    """One of Teto's lines for this state (turn picks which, so it changes now and then)."""
    lines = _QUIPS.get(state, _QUIPS["idle"])
    return lines[turn % len(lines)]


def recent_lines(lines, count=5, width=110):
    """The last chat lines worth showing on the Home page (who said what, no notes), newest last."""
    picked = [line for line in lines if line.strip() and classify(line) in ("teto", "miku", "neru", "plain", "ok", "fail")
              and not line.startswith("(")]  # fmt: skip
    picked = [" ".join(line.split()) for line in picked[-count:]]
    return [line if len(line) <= width else line[: width - 1].rstrip() + "…" for line in picked]


# -- microphones: the picker on the Chat page and in Settings (Dawid 2026-10-23: "change input device") ----------
_MIC_ALIASES = ("microsoft sound mapper", "primary sound capture driver")  # Windows' names for "the default one"


def parse_microphones(text):
    """The microphone names in voice_worker.py --list-microphones output, once each. Windows lists every microphone
    under several sound systems (MME, DirectSound, WASAPI, WDM-KS); the MME copy is kept when there is one, because
    the listener takes the FIRST device whose name contains the setting, and that is the MME one (it opens at any
    sample rate). Windows' own "default" aliases are left out (the picker has its own "Windows default")."""
    found = []
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            found.append(item)
    if any(item.get("api") == "MME" for item in found):
        found = [item for item in found if item.get("api") == "MME"]
    names = []
    for item in found:
        name = " ".join(item["name"].split())
        if name and not name.lower().startswith(_MIC_ALIASES) and name not in names:
            names.append(name)
    return names


def list_microphones(root=HERE, *, python=None, run=subprocess.run, timeout=30):
    """The microphones of this PC (asks the voice venv, which has the sound package). RuntimeError when it cannot."""
    python = Path(python) if python else voice_core.voice_python(root)
    if not python.exists():
        raise RuntimeError("the voice add-on is not installed yet: run  python setup_voice.py  once")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        done = run([str(python), str(Path(root) / "voice_worker.py"), "--list-microphones"], cwd=str(root),
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                   creationflags=flags)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"could not ask for the microphones: {exc}") from exc
    names = parse_microphones(done.stdout or "")
    if done.returncode != 0 and not names:
        tail = [line.strip() for line in (done.stdout or "").splitlines() if line.strip()]
        raise RuntimeError(f"could not list the microphones (code {done.returncode}): {tail[-1] if tail else 'no message'}")
    return names


def match_microphone(names, wanted):
    """The listed name that the setting (part of a name, like "C920", or None) picks, like the listener does."""
    if not wanted:
        return None
    wanted = str(wanted).lower()
    return next((name for name in names if wanted in name.lower()), None)
