"""chatgpt_probe.py - READ-ONLY look at the ChatGPT page in the Teto browser (nothing is clicked or typed).

Prints how the page marks its messages: which selectors match, and for the elements whose text contains NEEDLE
(default "crossings") the chain of parents with their tag, role, aria-label and data-* attributes, plus the
data-testid / aria-label of the buttons that sound like stop/send. Text is cut to 60 characters. Use it when
chatgpt_dialog.py cannot find ChatGPT's replies (the page's markup changes now and then).

    python chatgpt_probe.py [needle]
"""
import json
import sys
from pathlib import Path

import cdp

SELECTORS = (
    '[data-message-author-role="assistant"]', '[data-message-author-role="user"]', "[data-message-id]",
    "article", '[data-testid^="conversation-turn"]', "[data-turn]", "[data-turn-id]", '[role="article"]',
    ".markdown", ".prose", "main", "#thread", '[data-markdown-text-style="assistant-message"]',
    "[data-dil-message-id]", "[data-dil-source-message-id]", "[data-chatgpt-selection-message-id]",
)  # fmt: skip

JS = """((needle, selectors) => {
  const out = {url: location.href, title: document.title, counts: {}, chains: [], buttons: []};
  for (const s of selectors) { try { out.counts[s] = document.querySelectorAll(s).length; } catch (e) { out.counts[s] = -1; } }
  const describe = (el) => {
    const attrs = [];
    for (const a of el.attributes) {
      if (a.name.startsWith("data-") || a.name === "role" || a.name === "aria-label" || a.name === "id")
        attrs.push(a.name + "=" + String(a.value).slice(0, 40));
    }
    return el.tagName.toLowerCase() + (attrs.length ? "[" + attrs.join(" ") + "]" : "") +
      (el.classList.length ? "." + Array.from(el.classList).slice(0, 3).join(".") : "");
  };
  const all = Array.from(document.querySelectorAll("body *")).filter(
    (el) => el.children.length === 0 && el.innerText && el.innerText.toLowerCase().includes(needle.toLowerCase()));
  for (const el of all.length > 1 ? [all[0], all[all.length - 1]] : all) {
    const chain = []; let cur = el; let n = 0;
    while (cur && cur !== document.body && n < 9) { chain.push(describe(cur)); cur = cur.parentElement; n++; }
    out.chains.push({text: el.innerText.slice(0, 60), chain: chain});
  }
  for (const b of document.querySelectorAll("button")) {
    const id = b.getAttribute("data-testid") || "", label = b.getAttribute("aria-label") || "";
    if (/stop|send|submit|voice|speech/i.test(id + " " + label)) out.buttons.push(id + " | " + label.slice(0, 40));
  }
  out.buttons = out.buttons.slice(0, 12);
  return JSON.stringify(out);
})(%s, %s)"""


def probe(needle="crossings", browser=None):
    browser = browser or cdp.Browser()
    with browser.open(browser.active_tab()) as session:
        return json.loads(session.evaluate(JS % (json.dumps(needle), json.dumps(list(SELECTORS)))))


def _main(argv):
    try:
        data = probe(argv[0] if argv else "crossings")
    except cdp.CDPError as exc:
        print(f"[error] {exc}")
        return 1
    lines = [f"url: {data['url']}", f"title: {data['title']!r}", f"selector counts: {data['counts']}"]
    for found in data["chains"]:
        lines.append(f"\ntext {found['text']!r}, from the inside out:")
        lines += [f"    {line}" for line in found["chain"]]
    lines.append(f"\nbuttons: {data['buttons']}")
    text = "\n".join(lines)
    print(text)
    out = Path(__file__).parent / "logs" / "chatgpt_probe.txt"
    out.parent.mkdir(exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"(also in {out})")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
