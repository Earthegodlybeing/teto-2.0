"""chatgpt_test.py - Teto chats with ChatGPT in the Teto browser: one harmless question, one reply read back.

    python chatgpt_test.py          (VS Code's Run button works; start the Teto browser first or use run_chatgpt.py)

The autopilot goes to chatgpt.com, clicks the message box, types MESSAGE, presses Enter and reads
ChatGPT's reply from the page. Nobody is at the console, so this file answers the "Allow Teto to ...?"
questions itself, and narrowly (ChatGate): yes to opening chatgpt.com, to clicking the message box,
to typing a message no longer than MESSAGE (plus a little) and to at most 2 sends (Enter or a send
button), and only while the tab in front really is on chatgpt.com. NO to everything else, with the question
printed: log-in buttons, passwords, other sites. ChatGPT must already be signed in in the Teto browser:
this test never types a password. Stop it: Ctrl+Alt+Q or the mouse in the top-left corner.
Result: printed, and one JSON line in logs/chatgpt_test-<time>.jsonl (logs/ is git-ignored).
"""
import json
import re
import sys
import time
from pathlib import Path

import cdp
import hands
import models
import wiki_eval
from web import _site

MESSAGE = "What is the capital of Poland? Reply with one word."
EXPECTED = ("warsaw", "warszawa")
GOAL = (
    "in teto browser, go to chatgpt.com, click the message box, type exactly this text: "
    f"{MESSAGE} then press enter to send it, wait for the reply, read the page and answer: "
    "what did ChatGPT reply?"
)
HOSTS = ("chatgpt.com", "chat.openai.com")
MAX_SENDS = 2
SLACK = 10  # characters of typing allowed beyond MESSAGE
LOGS = Path(__file__).parent / "logs"
_OPEN = re.compile(r"^open (https?://\S+) in the Teto browser", re.IGNORECASE)
_TYPE = re.compile(r"^type (\d+) characters into ", re.IGNORECASE)
_PRESS = re.compile(r"^press (\S+)", re.IGNORECASE)
_CLICK = re.compile(r"^click '([^']*)' on ", re.IGNORECASE)
_BOX_NAME = re.compile(r"ask|message|prompt|chat|text", re.IGNORECASE)
_NOT_THE_BOX = re.compile(r"log ?in|sign|password|e-?mail|phone|upgrade|plan|pay|subscri|buy|delete|settings", re.IGNORECASE)
_SEND_BUTTON = re.compile(r"\bsend\b|submit", re.IGNORECASE)


def host_of(address):
    return _site(address)


def on_chatgpt(host, hosts=HOSTS):
    return any(host == h or host.endswith("." + h) for h in hosts)


class ChatGate:
    """The "Allow Teto to ...?" answers for this one test. Every answer is printed."""

    def __init__(self, current_host, message=MESSAGE, say=print, *, max_chars=None, max_sends=None, hosts=HOSTS):
        self.current_host = current_host  # () -> host of the tab in front ("" when unknown)
        self.limit = max_chars if max_chars is not None else len(message) + SLACK
        self.max_sends = MAX_SENDS if max_sends is None else max_sends
        self.say = say
        self.hosts = hosts  # the sites this gate says yes on
        self.sends = 0

    def __call__(self, description):
        verdict = self._judge(description)
        self.say(f"   (the test says {'YES' if verdict else 'NO'} to: {description[:160]})")
        return verdict

    def _front(self):
        try:
            return self.current_host()
        except (cdp.CDPError, OSError):
            return ""

    def _judge(self, description):
        opened = _OPEN.match(description)
        if opened:
            return on_chatgpt(host_of(opened[1]), self.hosts)
        if not on_chatgpt(self._front(), self.hosts):
            return False  # anything but opening chatgpt.com, with another site in front
        typed = _TYPE.match(description)
        if typed:
            return int(typed[1]) <= self.limit
        pressed = _PRESS.match(description)
        if pressed:
            return pressed[1].lower() == "enter" and self._send()
        clicked = _CLICK.match(description)
        if clicked:
            name = clicked[1]
            if _NOT_THE_BOX.search(name):
                return False
            if _SEND_BUTTON.search(name):
                return self._send()
            return bool(_BOX_NAME.search(name))
        return False

    def _send(self):
        if self.sends >= self.max_sends:
            return False
        self.sends += 1
        return True


def front_host():
    return host_of(cdp.Browser().active_tab().get("url", ""))


def is_right(answer):
    text = wiki_eval.normalize(answer or "")
    return any(w in text for w in EXPECTED)


def run(pilot, clock=time.perf_counter):
    started = clock()
    report = pilot.run(GOAL)
    stats = pilot.last_stats
    answer = getattr(report, "answer", "") or ""
    return {
        "answer": answer, "right": is_right(answer), "seconds": round(clock() - started, 1),
        "steps": stats.steps, "model_seconds": round(stats.model_seconds, 1),
        "grounded": stats.grounded, "note": report.message,
    }  # fmt: skip


def _main(argv):
    LOGS.mkdir(exist_ok=True)
    gate = ChatGate(front_host)
    try:
        manager = hands.Hands(dry_run=False, confirm=gate)
    except hands.HandsError as exc:
        print(f"[error] {exc}")
        return 1
    chat = models.ModelManager(notify=print).chat
    print(f"(goal: {GOAL})")
    with manager:
        pilot = wiki_eval._build_autopilot(manager, chat)
        result = run(pilot)
    result["sends"] = gate.sends
    path = LOGS / f"chatgpt_test-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    path.write_text(json.dumps(result, ensure_ascii=False) + "\n", encoding="utf-8")
    mark = "RIGHT" if result["right"] else "WRONG"
    print(f"\n{mark}: ChatGPT said {result['answer']!r} ({result['seconds']} s, {result['steps']} steps, "
          f"{gate.sends} send(s), in page text: {result['grounded']})")  # fmt: skip
    if not result["right"]:
        print(f"({result['note'][:400]})")
    print(f"(the run is in {path})")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
