"""messenger_chat.py - Teto chats in Facebook Messenger (facebook.com/messages, in the Teto browser) like in WhatsApp.

    python messenger_chat.py                  watch the open chat for 10 minutes, answer NEW messages by itself
    python messenger_chat.py --ask            show every draft and wait for y / n / edit / quit
    python messenger_chat.py --once           answer the newest message once, then stop
    python messenger_chat.py --minutes 60     watch longer
    python messenger_chat.py --no-signature   do not end messages with " - by teto"
    python messenger_chat.py --no-intro       do not start with "Hi! I'm Teto, nice to meet you :)"

It is the WhatsApp chat (whatsapp_chat.py: read it first) with another page reader, exactly like instagram_chat.py.
Everything else is shared, so Teto behaves the same: sassy voice, hello once, a question every second reply, ":)"
instead of emoji, the one-chat pin, the risky-draft filter, no reply cap (the watch time ends the run), 20 s between
sends, and a gate that only says yes for one message and only on facebook.com.

Set-up (you, once): log in to facebook.com in the Teto browser, open ONE conversation (facebook.com/messages/t/...) and
leave it in front. Teto reads only that chat and never opens or changes chats itself. messenger.com is only a
redirect to facebook.com/messages since 2026. Facebook may not like automated accounts: use it with a friend who knows
(the same rule as in WhatsApp and Instagram).

HONEST STATE: the page reader below was written from what is known about Messenger's markup (role="row" message rows,
role="textbox" message box, a grid labelled "Messages in conversation ...") and has NOT been tried on a real
conversation. If it reads nothing, run `python messenger_probe.py` (read-only, writes logs/messenger_probe.txt) with the
chat open and fix the selectors from that (what WhatsApp and Instagram needed too).
"""
import json
import sys

import whatsapp_chat as wa

HOST = "facebook.com"
HISTORY = wa.HISTORY

SYSTEM = wa.SYSTEM.replace("WhatsApp", "Messenger")

# Where Messenger lives on facebook.com: the page reader and the message box do nothing anywhere else (a comment box on
# the news feed must never be mistaken for the message box).
PATH_PATTERN = r"^/(messages|t/)"

MESSAGE_SELECTORS = (
    '[role="grid"][aria-label*="onversation"] [role="row"]',  # "Messages in conversation with ..."
    '[role="main"] [role="row"]',
    '[role="row"]',
)
COMPOSER_SELECTORS = (
    'div[role="textbox"][contenteditable="true"][aria-label^="Message"]',
    'div[role="textbox"][contenteditable="true"][aria-placeholder]',
    'div[role="textbox"][contenteditable="true"]',
)

_READ_JS = """(() => {
  const empty = JSON.stringify({title: '', count: 0, messages: []});
  if (!new RegExp(PATH).test(location.pathname)) return empty;
  let rows = [];
  for (const s of SELECTORS) {
    rows = Array.from(document.querySelectorAll(s)).filter(r => r.getBoundingClientRect().width > 0);
    if (rows.length) break;
  }
  const hash = t => { let h = 5381; for (let i = 0; i < t.length; i++) h = ((h * 33) ^ t.charCodeAt(i)) >>> 0; return h.toString(16); };
  const grid = document.querySelector('[role="grid"][aria-label*="onversation"]');
  const main = document.querySelector('[role="main"]');
  const paneEl = (grid && grid.getBoundingClientRect().width > 300) ? grid : main;
  const pane = paneEl ? paneEl.getBoundingClientRect() : null;
  const skip = /^(you )?(replied|replying|forwarded)\\b|^(seen|delivered|sent|active (now|\\d)|you sent)\\b/i;
  const items = [];
  for (const r of rows) {
    const leaves = Array.from(r.querySelectorAll('div[dir="auto"], span[dir="auto"]'))
      .filter(e => !e.querySelector('div[dir="auto"], span[dir="auto"]') && !skip.test((e.innerText || '').trim()) && e.getBoundingClientRect().width > 0);
    const text = leaves.map(e => e.innerText).join(' ').replace(/\\s+/g, ' ').trim();
    if (!leaves.length || !text || !pane) continue;
    let left = Infinity, right = -Infinity;
    for (const e of leaves) { const b = e.getBoundingClientRect(); left = Math.min(left, b.left); right = Math.max(right, b.right); }
    // what you SEE decides: our bubbles end at the right edge of the thread, theirs start at the left edge, and a
    // line in the middle (a date such as "Today 21:12", "You named the group ...") is not a message at all
    const middle = (left + right) / 2, centre = (pane.left + pane.right) / 2;
    if (Math.abs(middle - centre) < pane.width * 0.12) continue;
    items.push({dir: (pane.right - right) < (left - pane.left) ? 'out' : 'in', text: text, who: ''});
  }
  // no id in the page: the id is the message plus the two before it (so a repeated "lol" is not the same message)
  items.forEach((m, i) => {
    const before = (i > 1 ? items[i - 2].dir + items[i - 2].text : '') + '#' + (i > 0 ? items[i - 1].dir + items[i - 1].text : '');
    m.id = 'h' + hash(before + '#' + m.dir + m.text);
  });
  let title = '';
  const label = (grid && grid.getAttribute('aria-label')) || (main && main.getAttribute('aria-label')) || '';
  const named = label.match(/(?:conversation|chat)\\s+(?:with|titled|named)\\s+(.+)$/i);
  if (named) title = named[1].trim();
  if (!title && main) {
    const head = Array.from(main.querySelectorAll('h1, h2, h3, [role="heading"]')).find(h => {
      const b = h.getBoundingClientRect(); return b.width > 0 && b.top < 200 && (h.innerText || '').trim();
    });
    if (head) title = head.innerText.trim();
  }
  return JSON.stringify({title: title, count: rows.length, messages: items.slice(-HISTORY)});
})()""".replace("SELECTORS", json.dumps(list(MESSAGE_SELECTORS))).replace("PATH", json.dumps(PATH_PATTERN)).replace(
    "HISTORY", str(HISTORY))

_FOCUS_JS = """(() => {
  if (!new RegExp(PATH).test(location.pathname)) return 'none';
  for (const s of SELECTORS) {
    const c = document.querySelector(s);
    if (c) { c.focus(); return 'ok'; }
  }
  return 'none';
})()""".replace("SELECTORS", json.dumps(list(COMPOSER_SELECTORS))).replace("PATH", json.dumps(PATH_PATTERN))


class MessengerPage(wa.WhatsAppPage):
    """Reads the open Messenger chat and types into its message box (same safe controller as in WhatsApp)."""

    APP = "Messenger"
    READ_JS = _READ_JS
    FOCUS_JS = _FOCUS_JS


def _main(argv):
    return wa.run(argv, host=HOST, page_class=MessengerPage, app="Messenger", log_name="messenger", system=SYSTEM)


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
