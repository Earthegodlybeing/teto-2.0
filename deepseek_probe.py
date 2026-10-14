"""deepseek_probe.py - READ-ONLY look at DeepSeek in the Teto browser: is it logged in, how does the page mark things?

Opens chat.deepseek.com in a NEW tab of the Teto browser (nothing is clicked or typed), waits a few seconds and
prints: the final address (a log-in page means NOT logged in), whether there is a password box, the placeholders of
the text boxes, the text of the first buttons/links (cut to 30 characters), how many elements match candidate
selectors for messages, and the first 200 characters of the page text. Also written to logs/deepseek_probe.txt.

    python deepseek_probe.py            (VS Code's Run button works through run_deepseek_probe.py)
"""
import json
import sys
import time
from pathlib import Path

import cdp

URL = "https://chat.deepseek.com/"
SELECTORS = (
    ".ds-markdown", '[class*="markdown"]', "textarea", '[contenteditable="true"]', "[role=button]",
    '[class*="think"]', '[class*="message"]',
)  # fmt: skip
WAIT = 7.0
LOGS = Path(__file__).parent / "logs"

JS = """((selectors) => {
  const out = {url: location.href, title: document.title, password: !!document.querySelector('input[type=password]'),
               boxes: [], buttons: [], counts: {}, body: (document.body ? document.body.innerText : '').replace(/\\s+/g, ' ').slice(0, 200)};
  for (const s of selectors) { try { out.counts[s] = document.querySelectorAll(s).length; } catch (e) { out.counts[s] = -1; } }
  for (const b of document.querySelectorAll('textarea, input:not([type=password]), [contenteditable=true]'))
    out.boxes.push((b.tagName.toLowerCase() + ' ' + (b.getAttribute('placeholder') || b.getAttribute('aria-label') || '')).slice(0, 60));
  for (const b of Array.from(document.querySelectorAll('button, a, [role=button]')).slice(0, 14))
    out.buttons.push(((b.innerText || b.getAttribute('aria-label') || '').trim()).slice(0, 30));
  return JSON.stringify(out);
})(SELECTORS)""".replace("SELECTORS", json.dumps(list(SELECTORS)))


def logged_in(report):
    """A best guess: not on a sign-in address, no password box, and a message box exists."""
    address = report.get("url", "").lower()
    return not any(word in address for word in ("sign_in", "login", "sign-in", "signin")) and not report.get(
        "password") and bool(report.get("boxes"))  # fmt: skip


def look(browser=None, sleep=time.sleep):
    browser = browser or cdp.Browser()
    tab = browser.new_tab(URL)
    sleep(WAIT)
    try:
        browser.activate(tab)
    except cdp.CDPError:
        pass
    sleep(1.0)
    with browser.open(tab) as session:
        return json.loads(session.evaluate(JS))


def _main(argv):
    try:
        report = look()
    except (cdp.CDPError, OSError, ValueError) as exc:
        print(f"[error] could not look: {exc}")
        return 1
    guess = "LOGGED IN (probably)" if logged_in(report) else "NOT LOGGED IN (log in in the Teto browser yourself)"
    text = json.dumps(report, indent=1, ensure_ascii=False) + f"\n\n{guess}\n"
    print(text)
    LOGS.mkdir(exist_ok=True)
    (LOGS / "deepseek_probe.txt").write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
