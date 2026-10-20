"""messenger_probe.py - READ-ONLY look at the Messenger page in the Teto browser (nothing is clicked or typed).

Open facebook.com/messages/t/... in the Teto browser (the conversation in front), then run

    python messenger_probe.py

It writes logs/messenger_probe.txt: how many elements match the selectors messenger_chat.py uses, what the message
rows, the message box and the headings look like (tag, role, aria-label of the box, left/right edge of each line
of text), with every word of the chat replaced by letters-only SHAPES ("hello 12" -> "aaaaa 99") and names cut from the
labels, so the file shows the STRUCTURE and not what people wrote. Use it when messenger_chat.py reads nothing.
"""
import json
import sys
from pathlib import Path

import cdp

OUT = Path(__file__).parent / "logs" / "messenger_probe.txt"
SELECTORS = (
    '[role="main"] [role="row"]', '[role="grid"] [role="row"]', '[role="row"]', '[role="grid"]', '[role="main"]',
    '[role="article"]', '[data-scope="messages_table"]', 'div[role="textbox"]', 'div[contenteditable="true"]',
    "h1", "h2", "h3", '[role="heading"]', '[aria-roledescription]',
)  # fmt: skip

JS = """((selectors) => {
  const shape = t => String(t || '').replace(/[A-Za-z\\u00C0-\\u024F\\u1E00-\\u1EFF]/g, 'a').replace(/[0-9]/g, '9').slice(0, 40);
  const labelShape = t => { const w = String(t || '').split(' '); return w.slice(0, 3).join(' ') + (w.length > 3 ? ' ' + shape(w.slice(3).join(' ')) : ''); };
  const out = {path: location.pathname.replace(/[0-9]+/g, '9'), counts: {}, rows: [], boxes: [], headings: [], grids: []};
  for (const s of selectors) { try { out.counts[s] = document.querySelectorAll(s).length; } catch (e) { out.counts[s] = -1; } }
  const main = document.querySelector('[role="main"]');
  const mb = main ? main.getBoundingClientRect() : null;
  out.main = mb ? {left: Math.round(mb.left), right: Math.round(mb.right), width: Math.round(mb.width)} : null;
  for (const g of Array.from(document.querySelectorAll('[role="grid"]')).slice(0, 4)) {
    const b = g.getBoundingClientRect();
    out.grids.push({label: labelShape(g.getAttribute('aria-label')), left: Math.round(b.left), right: Math.round(b.right), rows: g.querySelectorAll('[role="row"]').length});
  }
  const rows = Array.from(document.querySelectorAll('[role="row"]')).filter(r => r.getBoundingClientRect().width > 0);
  const pick = rows.length > 8 ? rows.slice(0, 4).concat(rows.slice(-4)) : rows;
  for (const r of pick) {
    const rb = r.getBoundingClientRect();
    const leaves = Array.from(r.querySelectorAll('div[dir="auto"], span[dir="auto"]'))
      .filter(e => !e.querySelector('div[dir="auto"], span[dir="auto"]') && e.getBoundingClientRect().width > 0);
    const chain = []; let cur = r; for (let i = 0; i < 4 && cur && cur !== document.body; i++) {
      chain.push(cur.tagName.toLowerCase() + (cur.getAttribute('role') ? '[role=' + cur.getAttribute('role') + ']' : '') +
        (cur.getAttribute('aria-label') ? '[label=' + labelShape(cur.getAttribute('aria-label')) + ']' : ''));
      cur = cur.parentElement;
    }
    out.rows.push({left: Math.round(rb.left), right: Math.round(rb.right), chain: chain,
      leaves: leaves.slice(0, 4).map(e => { const b = e.getBoundingClientRect(); return {tag: e.tagName.toLowerCase(), left: Math.round(b.left), right: Math.round(b.right), text: shape(e.innerText)}; })});
  }
  for (const b of Array.from(document.querySelectorAll('div[role="textbox"], div[contenteditable="true"], input, textarea')).slice(0, 8)) {
    const r = b.getBoundingClientRect();
    out.boxes.push({tag: b.tagName.toLowerCase(), role: b.getAttribute('role'), editable: b.getAttribute('contenteditable'),
      label: b.getAttribute('aria-label'), placeholder: b.getAttribute('aria-placeholder') || b.getAttribute('placeholder'),
      left: Math.round(r.left), top: Math.round(r.top), width: Math.round(r.width)});
  }
  for (const h of Array.from(document.querySelectorAll('h1, h2, h3, [role="heading"]')).slice(0, 8)) {
    const r = h.getBoundingClientRect();
    out.headings.push({tag: h.tagName.toLowerCase(), left: Math.round(r.left), top: Math.round(r.top), text: shape(h.innerText)});
  }
  return JSON.stringify(out);
})(%s)"""


def probe(browser=None):
    browser = browser or cdp.Browser()
    with browser.open(browser.active_tab()) as session:
        return json.loads(session.evaluate(JS % json.dumps(list(SELECTORS))))


def _main(argv, out=OUT):
    try:
        data = probe()
    except (cdp.CDPError, OSError, ValueError) as exc:
        print(f"[error] could not look at the page: {exc}")
        return 1
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"written: {out} ({len(data.get('rows', []))} rows, {len(data.get('boxes', []))} message-box candidates)")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
