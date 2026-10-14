"""gui_core.py - everything the GUI needs that is not a widget (so it can be tested).

  ConfirmBridge  lets the worker thread ask a yes/no question that the window answers
  Engine         runs Session.handle() in a background thread, one request at a time,
                 and reports progress through emit(kind, payload):
                   "lines"   list of text lines to show
                   "notice"  one dim status line (for example a model-swap warning)
                   "state"   {"busy": bool, "persona": str, "status": str | None}
                   "confirm" description of an action waiting for yes/no
  classify       decides how a line of output should look
  step_number / busy_text   the "working... step 3 done - 34 s" label while a request runs
Limit: stop() halts desktop actions and denies a pending question, but a model reply that
is already being generated cannot be interrupted (the HTTP call just finishes).
"""
import queue
import re
import threading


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
        return {"busy": busy, "persona": self.session.current, "status": status}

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
