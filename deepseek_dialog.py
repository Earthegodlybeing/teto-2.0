"""deepseek_dialog.py - Teto and DeepSeek solve ONE problem together in the Teto browser (like chatgpt_dialog.py).

    python deepseek_dialog.py                 the default problem (chatgpt_dialog.PROBLEM)
    python deepseek_dialog.py "your problem"  any other problem

DeepSeek (chat.deepseek.com) must already be logged in in the Teto browser: this never types a password and
never clicks a log-in button. Same rules as chatgpt_dialog: Teto's idea, DeepSeek's reply, round after round,
until Teto says "resolved" AND DeepSeek starts its reply with AGREE (max MAX_ROUNDS rounds). A narrow gate
(chatgpt_test.ChatGate with hosts=deepseek.com) answers the y/N questions: deepseek.com only, a capped number of
sends. The talk is saved to logs/deepseek_dialog-<time>.md. If it cannot read DeepSeek's replies the error shows
what the page looks like; run `python deepseek_probe.py` after one message exists and update ASSISTANT_SELECTORS.
"""
import json
import sys
import time
from pathlib import Path

import cdp
import chatgpt_dialog as base
import chatgpt_test
import hands
import models
import wiki_eval

PARTNER = "DeepSeek"
HOSTS = ("chat.deepseek.com", "deepseek.com")
ASSISTANT_SELECTORS = (".ds-markdown", '[class*="ds-markdown"]', '[class*="markdown"]')
STOP_SELECTORS = ('[aria-label*="Stop"]', '[class*="stop"]')
BOX_NAMES = ("Message DeepSeek", "Ask anything", "Message")
LOGS = Path(__file__).parent / "logs"

_FIND_JS = """
  const selectors = SELECTORS;
  let nodes = [];
  for (const s of selectors) { nodes = document.querySelectorAll(s); if (nodes.length) break; }
  const busy = STOPS.some(s => !!document.querySelector(s));
""".replace("SELECTORS", json.dumps(list(ASSISTANT_SELECTORS)), 1).replace("STOPS", json.dumps(list(STOP_SELECTORS)), 1)

STATE_JS = """(() => {""" + _FIND_JS + """
  const last = nodes.length ? nodes[nodes.length - 1] : null;
  return JSON.stringify({count: nodes.length, text: last ? last.innerText : "", busy: busy});
})()"""

DIAG_JS = """(() => {""" + _FIND_JS + """
  return JSON.stringify({
    url: location.href, title: document.title, visibility: document.visibilityState,
    assistant: nodes.length, stop: busy, user: document.querySelectorAll('textarea').length,
    body: (document.body ? document.body.innerText : "").replace(/\\\\s+/g, " ").slice(-400)
  });
})()"""


class DeepSeekPage(base.ChatGPTPage):
    NAME = PARTNER
    URL_STEP = "go to chat.deepseek.com"
    STATE_JS = STATE_JS
    DIAG_JS = DIAG_JS
    BOXES = BOX_NAMES


def _main(argv):
    problem = " ".join(argv).strip() or base.PROBLEM
    LOGS.mkdir(exist_ok=True)
    gate = chatgpt_test.ChatGate(
        chatgpt_test.front_host, max_chars=base.MAX_CHARS + 20, max_sends=2 * base.MAX_ROUNDS + 2, hosts=HOSTS
    )
    try:
        manager = hands.Hands(dry_run=False, confirm=gate)
    except hands.HandsError as exc:
        print(f"[error] {exc}")
        return 1
    chat = models.ModelManager(notify=print).chat
    path = LOGS / f"deepseek_dialog-{time.strftime('%Y%m%d-%H%M%S')}.md"
    print(f"(problem: {problem})")
    started = time.perf_counter()
    with manager:
        web = wiki_eval._build_autopilot(manager, chat).browser
        web.max_type = base.MAX_CHARS
        page = DeepSeekPage(web)
        try:
            page.open()
            outcome = base.converse(problem, page.ask, base.teto_caller(chat), partner=PARTNER)
        except (base.DialogError, cdp.CDPError) as exc:
            print(f"[stopped] {exc}")
            return 1
    base.save(problem, outcome, path)
    path.write_text(path.read_text(encoding="utf-8").replace("# Teto and ChatGPT", f"# Teto and {PARTNER}", 1),
                    encoding="utf-8")  # fmt: skip
    known = base.CHECK.search(outcome.final) if outcome.final else None
    print(f"\n{'RESOLVED' if outcome.resolved else 'NOT RESOLVED'}: {outcome.reason}; {outcome.sends} sends, "
          f"{time.perf_counter() - started:.0f} s; known answer in the final text: {'yes' if known else 'no'}")  # fmt: skip
    print(f"(the talk is in {path})")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
