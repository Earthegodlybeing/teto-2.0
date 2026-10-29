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


_CHAT_OPTIONS = (
    Option("ask", "Ask me before every send", "flag", "--ask", False,
           "Teto shows each draft here and waits for y (send), n (skip), e (edit) or q (quit)."),
    Option("hours", "Watch for (hours)", "number", "--hours", 0,
           "How long Teto keeps watching the chat: hours plus minutes, at most 24 hours in all.", 0, 24, skip_default=True),
    Option("minutes", "and (minutes)", "number", "--minutes", 10, "The minutes on top of the hours (0 to 59).", 0, 59),
    Option("once", "Answer the newest message once, then stop", "flag", "--once", False),
    Option("style", "Reply style", "choice", "--style", "teto",
           "Who writes the replies, like the chat modes: Teto (sassy and playful) or Miku (cheerful and precise).",
           choices=("teto", "miku")),
    Option("no_signature", "No \" - by teto\" / \" - by miku\" at the end", "flag", "--no-signature", False),
    Option("no_intro", "No \"Hi! I'm Teto\" / \"Hi! I'm Miku\" first", "flag", "--no-intro", False),
)  # fmt: skip


_DISCORD_OPTIONS = _CHAT_OPTIONS + (
    Option("kind", "Chat type", "choice", "--kind", "auto",
           "Auto: a server channel or a group DM with 3 or more people is a group, anything else a 1:1 chat. "
           "Direct: answer every new message. Group: answer only messages that ping you (a @mention or a reply to you).",
           choices=("auto", "direct", "group")),
)  # fmt: skip


def _problem(tip):
    return Option("problem", "Problem (empty = the built-in one)", "text", "", "", tip)


JOBS = (
    Job("whatsapp", "WhatsApp chat", "Chat apps", "run_whatsapp.py",
        "Teto answers new messages in the WhatsApp chat that is open in the Teto browser, in her own voice.",
        "Teto will answer new messages by herself in the WhatsApp chat that is open and in front in the Teto browser "
        "(every new message until the watch time ends, 20 s apart, links and numbers are never sent).",
        _CHAT_OPTIONS, log_prefix="whatsapp", answers=True),
    Job("instagram", "Instagram chat", "Chat apps", "run_instagram.py",
        "The same as WhatsApp, in the Instagram DM that is open in the Teto browser. Not tried live yet.",
        "Teto will answer new messages by herself in the Instagram chat that is open and in front in the Teto browser "
        "(every new message until the watch time ends, 20 s apart, links and numbers are never sent).",
        _CHAT_OPTIONS, log_prefix="instagram", answers=True),
    Job("messenger", "Messenger chat", "Chat apps", "run_messenger.py",
        "The same as WhatsApp, in the Messenger chat that is open on messenger.com (or facebook.com) in the Teto browser. "
        "Not tried live yet.",
        "Teto will answer new messages by herself in the Messenger chat that is open and in front in the Teto browser "
        "(every new message until the watch time ends, 20 s apart, links and numbers are never sent).",
        _CHAT_OPTIONS, log_prefix="messenger", answers=True),
    Job("discord", "Discord chat", "Chat apps", "run_discord.py",
        "The same as WhatsApp, in the Discord chat that is open on discord.com in the Teto browser: a direct message "
        "(answers every new message), a group DM or a server channel (answers only messages that ping you). Not tried live yet. "
        "Discord's rules forbid automating an account: use it with friends who know.",
        "Teto will answer by herself in the Discord chat that is open and in front in the Teto browser: every new message in "
        "a direct message, only messages that ping you in a group (20 s apart, links and numbers are never sent, she never "
        "types a @mention).",
        _DISCORD_OPTIONS, log_prefix="discord", answers=True),
    Job("trio", "ChatGPT and DeepSeek", "AI meetups", "run_trio_dialog.py",
        "Teto hosts ChatGPT and DeepSeek in two tabs and passes their answers back and forth until both agree.",
        "Teto will type into chatgpt.com and chat.deepseek.com in the Teto browser by herself (both must be logged in).",
        (_problem("A maths or logic problem with one right answer works best."),), log_prefix="trio_dialog"),
    Job("code", "Code duel", "AI meetups", "run_code_challenge.py",
        "Teto, ChatGPT and DeepSeek each write code, hunt for bugs in the others' code, then vote for the best.",
        "Teto will type into chatgpt.com and chat.deepseek.com in the Teto browser by herself (both must be logged in). "
        "Stopping early loses the talk log.",
        (_problem("A small Python function to write, with examples."),), log_prefix="code_challenge"),
    Job("chatgpt", "Teto and ChatGPT", "AI meetups", "run_chatgpt_dialog.py",
        "Teto and ChatGPT solve one problem together, round by round.",
        "Teto will type into chatgpt.com in the Teto browser by herself (ChatGPT must be logged in).",
        (_problem("Any problem with a checkable answer."),), log_prefix="chatgpt_dialog"),
    Job("deepseek", "Teto and DeepSeek", "AI meetups", "run_deepseek_dialog.py",
        "Teto and DeepSeek solve one problem together, round by round.",
        "Teto will type into chat.deepseek.com in the Teto browser by herself (DeepSeek must be logged in).",
        (_problem("Any problem with a checkable answer."),), log_prefix="deepseek_dialog"),
    Job("claudepacket", "Claude review: make the packet", "AI meetups", "run_claude_packet.py",
        "Writes the one file Claude reviews: your original idea word for word, then the diff, the real test output and "
        "what was not tested. It refuses a diff that touches a protected file (policy.py, tests...) or a packet that is "
        "too long for one message. The files sit in logs/ (git-ignored: nothing private gets committed). Nothing is sent anywhere: you paste the packet "
        "into Claude by hand.",
        "", (
            Option("idea", "Idea file", "value", "--idea", "logs/idea.txt", "A text file with your original idea, word for word."),
            Option("diff", "Diff file", "value", "--diff", "logs/change.diff", "The unified diff to review (git diff > logs/change.diff)."),
            Option("tests", "Test output file (optional)", "value", "--tests", "", "The real output of the tests and ruff."),
            Option("not_tested", "Not tested (optional)", "value", "--not-tested", "voice, Discord, screen clicks",
                   "What the tests do not cover."),
            Option("out", "Write the packet to", "value", "--out", "logs/review_packet.md", "Where the packet file goes."),
        ), browser=False),
    Job("claudeverdict", "Claude review: read the answer", "AI meetups", "run_claude_verdict.py",
        "After you pasted the packet into claude.ai: copy Claude's whole answer (its copy button) into logs/claude_reply.txt."
        " This reads the verdict (approve, change or reject; anything else is \"unclear\", never a yes) and "
        "saves it, and any proposed fix as a .diff, in logs/. Nothing is sent, applied or run.",
        "", (Option("reply", "Answer file", "value", "--reply", "logs/claude_reply.txt", "The file with Claude's whole answer."),),
        browser=False, log_prefix="claude_review"),
    Job("grow", "Grow: check a change", "AI meetups", "run_grow_check.py",
        "The gate of the grow loop (stage 1: diffs written by hand, no models yet). A diff may only change toolbox.py and "
        "add new test_grow_*.py files. It goes onto a new local branch in its own folder (teto2-grow, next to the Teto "
        "folder); the whole suite runs before and after it, then ruff; only then one commit on that branch and "
        "logs/review_packet.md for Claude. Report: logs/grow-<time>.md.",
        "Teto will make a local git branch in a separate folder next to the Teto folder, apply the diff there and run the "
        "whole test suite twice and ruff (this runs the diff's code inside the tests). Main, your working copy and GitHub "
        "are never touched. It takes about 3 minutes.",
        (
            Option("diff", "Diff file", "value", "--diff", "logs/change.diff", "The unified diff (git diff > logs/change.diff)."),
            Option("idea", "Idea file", "value", "--idea", "logs/idea.txt", "Your original idea, word for word."),
            Option("slug", "Branch name (a few words)", "value", "--slug", "", "Empty: the diff file's name."),
            Option("not_tested", "Not tested (optional)", "value", "--not-tested", "", "Goes into the review packet."),
            Option("no_baseline", "Skip the clean run before the diff (saves about 90 s)", "flag", "--no-baseline", False,
                   "The clean run tells a broken worktree from a broken diff: keep it unless you are sure."),
        ), browser=False, log_prefix="grow"),
    Job("growcodex", "Grow: let Codex write it", "AI meetups", "run_grow_codex.py",
        "Codex (OpenAI's coding agent, on your ChatGPT account) writes the change for the idea in logs/idea.txt, in its "
        "own branch folder, and then the same gate decides: only toolbox.py, commands.py and new test_grow_*.py files, "
        "the whole suite and ruff. A failed check goes back to Codex once. A pass ends as one local commit on that branch "
        "and logs/review_packet.md for Claude. Tick \"Only check\" first: it finds Codex and sends nothing.",
        "Teto will start Codex on your ChatGPT account (it uses your Codex limits) in a separate folder on a new local git "
        "branch. Codex may edit files and run commands only inside that folder, with the network off; then the whole test "
        "suite runs twice and ruff (this runs Codex's code inside the tests). Main, your working copy and GitHub are never "
        "touched. It can take 10 minutes or more.",
        (
            Option("probe", "Only check that Codex is found (sends nothing)", "flag", "--probe", False,
                   "Prints where Codex is and its version. Nothing is sent to any model."),
            Option("idea", "Idea file", "value", "--idea", "logs/idea.txt", "Your idea, word for word."),
            Option("slug", "Branch name (a few words)", "value", "--slug", "", "Empty: the first words of the idea."),
            Option("not_tested", "Not tested (optional)", "value", "--not-tested", "", "Goes into the review packet."),
            Option("no_baseline", "Skip the clean run before Codex (saves about 90 s)", "flag", "--no-baseline", False),
        ), browser=False, log_prefix="grow"),
    Job("voiceid", "Teach Teto your voice", "Voice", "setup_voice_id.py",
        "Only your voice wakes her: you say a few short phrases (\"Hey Teto, open notepad\"...) and she keeps a voice "
        "print, numbers that describe your voice (data/voice_id.json; never sound; delete it and she forgets). The first "
        "run installs sherpa-onnx (about 2 MB) into the voice add-on and downloads a speaker model (about 26 MB).",
        "Teto will listen to the microphone for the phrases shown here (Voice listening pauses meanwhile and comes back "
        "after). Speak each phrase when it appears, from where you usually sit.",
        (Option("count", "Phrases", "number", "--count", 8, "More phrases make a steadier voice print (3 to 15).",
                low=3, high=15),),
        browser=False),
    Job("checks", "Tests and lint", "Checks", "run_checks.py",
        "Runs every unit test, then ruff. Nothing is clicked or typed.",
        "", browser=False, log_prefix="checks.txt"),
    Job("wiki", "Wikipedia browsing test", "Checks", "run_wiki_live.py",
        "Teto answers quiz questions by browsing Wikipedia in the Teto browser, to measure how well she browses.",
        "Teto will click and type in the Teto browser by herself (Wikipedia only).",
        (Option("only", "Questions", "value", "--only", "1,2,3", "Question numbers from evals/wiki_questions.json."),),
        log_prefix="wiki_eval"),
)  # fmt: skip
JOB_BY_ID = {job.id: job for job in JOBS}


def defaults(job):
    return {option.key: option.default for option in job.options}


def job_argv(job, values):
    """The command-line arguments for the script, from the values on the page (missing = default)."""
    args, free = [], []
    for option in job.options:
        value = values.get(option.key, option.default)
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
    if not job.acts:
        return ""
    miku = values.get("style") == "miku" and any(option.key == "style" for option in job.options)
    who = "Miku" if miku else "Teto"
    if values.get("ask"):
        return f"Start {job.title}? {who} drafts every reply and waits for your answer on this page before sending."
    return f"Start {job.title}? " + (job.acts.replace("Teto will", "Miku will") if miku else job.acts)


def latest_log(job, logs=LOGS):
    """The newest log file this job wrote, or None."""
    if not job.log_prefix:
        return None
    if "." in job.log_prefix:
        path = logs / job.log_prefix
        return path if path.is_file() else None
    found = sorted(logs.glob(f"{job.log_prefix}-*.md"), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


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
