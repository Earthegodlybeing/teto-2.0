"""messenger_chat.py - Teto chats in Facebook Messenger (messenger.com or facebook.com/messages, in the Teto browser).

    python messenger_chat.py                  watch the open chat for 10 minutes, answer NEW messages by itself
    python messenger_chat.py --ask            show every draft and wait for y / n / edit / quit
    python messenger_chat.py --once           answer the newest message once, then stop
    python messenger_chat.py --minutes 60     watch longer
    python messenger_chat.py --style miku     Miku writes the replies (default: teto)
    python messenger_chat.py --no-signature   do not end messages with " - by teto"
    python messenger_chat.py --no-intro       do not start with "Hi! I'm Teto, nice to meet you :)"

It is the WhatsApp chat (whatsapp_chat.py: read it first) with another page reader, exactly like instagram_chat.py.
Everything else is shared, so Teto behaves the same: sassy voice, hello once, a question every second reply, ":)"
instead of emoji, the one-chat pin, the risky-draft filter, no reply cap (the watch time ends the run), 20 s between
sends, and a gate that only says yes for one message and only on messenger.com / facebook.com.

Set-up (you, once): log in to messenger.com (or facebook.com/messages) in the Teto browser, open ONE conversation and
leave it in front. Teto reads only that chat and never opens or changes chats itself. Facebook may not like automated
accounts: use it with a friend who knows (the same rule as in WhatsApp and Instagram).

LIVE FACTS (probe of Dawid's messenger.com, 2026-10-20, a Vietnamese interface, an end-to-end encrypted chat
www.messenger.com/e2ee/t/<id>): the page is NOT facebook.com/messages; there are NO role="row" lines in the thread (the
only role="grid" is the chat LIST, "Đoạn chat", whose rows must never be read); every message is a
div[data-message-id][aria-roledescription] ("tin nhắn") with aria-label "Lúc 17:15, Bạn" (= "At 17:15, You") inside a
div[role=article]; dates are separate lines without a message id; texts are div/span[dir=auto]; the conversation name is
an h3 near the top of main ("LeNa Do"; a hidden h2 comes first); the message box is div[role=textbox][contenteditable]
labelled "Viết cho <name>" (so no selector may depend on English labels). Old messages that cannot be decrypted show
"Không khôi phục được tin nhắn" ("restore messages" button, the PIN is Dawid's to enter): those lines are never read as
messages. facebook.com/messages (not encrypted) was NOT seen: its rows are read by the older role="row" selectors, unverified.
If it reads nothing, run `python messenger_probe.py` (read-only, writes logs/messenger_probe.txt) and fix the selectors.
"""
import json
import sys

import whatsapp_chat as wa

HOSTS = ("messenger.com", "facebook.com")  # the sites where the gate says yes (and subdomains: www.messenger.com)
HOST = HOSTS
HISTORY = wa.HISTORY

SYSTEM = wa.SYSTEM.replace("WhatsApp", "Messenger")

# Where Messenger lives on facebook.com: the page reader and the message box do nothing anywhere else (a comment box on
# the news feed must never be mistaken for the message box).
PATH_PATTERN = r"^/(messages|t/|e2ee/)"

MESSAGE_SELECTORS = (
    "[data-message-id]",  # messenger.com (seen live): one element per message, with a real id
    '[role="grid"][aria-label*="onversation"] [role="row"]',  # facebook.com/messages: "Messages in conversation with ..."
    '[role="main"] [role="row"]',
)  # (never a bare [role="row"]: on messenger.com that is the chat LIST)
COMPOSER_SELECTORS = (
    'div[role="textbox"][contenteditable="true"][aria-label^="Message"]',
    'div[role="textbox"][contenteditable="true"][aria-placeholder]',
    'div[role="textbox"][contenteditable="true"]',  # (the label is in the language of the account: "Viết cho ...")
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
  let ref = null;  // what our side of the chat is measured against: the message box, else the thread
  for (const s of COMPOSERS) {
    const c = document.querySelector(s);
    if (c && c.getBoundingClientRect().width > 200) { ref = c.getBoundingClientRect(); break; }
  }
  if (!ref) {
    const paneEl = (grid && grid.getBoundingClientRect().width > 300) ? grid : main;
    ref = paneEl ? paneEl.getBoundingClientRect() : null;
  }
  // lines that are not messages: reply/forward/seen labels, and the undecryptable placeholder of an encrypted chat
  const skip = /^(you )?(replied|replying|forwarded)\\b|^(seen|delivered|sent|active (now|\\d)|you sent)\\b|đã (trả lời|chuyển tiếp)|không khôi phục|(couldn.t|can.t|unable to) (be )?restor/i;
  const items = [];
  for (const r of rows) {
    const leaves = Array.from(r.querySelectorAll('div[dir="auto"], span[dir="auto"]'))
      .filter(e => !e.querySelector('div[dir="auto"], span[dir="auto"]') && !skip.test((e.innerText || '').trim()) && e.getBoundingClientRect().width > 0);
    const text = leaves.map(e => e.innerText).join(' ').replace(/\\s+/g, ' ').trim();
    if (!leaves.length || !text || !ref) continue;
    let left = Infinity, right = -Infinity;
    for (const e of leaves) { const b = e.getBoundingClientRect(); left = Math.min(left, b.left); right = Math.max(right, b.right); }
    const id = r.getAttribute('data-message-id');
    // what you SEE decides: our bubbles end at the right edge of the message box, theirs start at its left edge. In the
    // older row layout a line in the middle (a date such as "Today 21:12", "You named the group ...") is not a message
    const middle = (left + right) / 2, centre = (ref.left + ref.right) / 2;
    if (!id && Math.abs(middle - centre) < ref.width * 0.12) continue;
    items.push({dir: (ref.right - right) < (left - ref.left) ? 'out' : 'in', text: text, who: '', id: id ? 'm' + id : ''});
  }
  // no id in the page (older layout): the id is the message plus the two before it (so a repeated "lol" is not the same)
  items.forEach((m, i) => {
    if (m.id) return;
    const before = (i > 1 ? items[i - 2].dir + items[i - 2].text : '') + '#' + (i > 0 ? items[i - 1].dir + items[i - 1].text : '');
    m.id = 'h' + hash(before + '#' + m.dir + m.text);
  });
  let title = '';
  const label = (grid && grid.getAttribute('aria-label')) || (main && main.getAttribute('aria-label')) || '';
  const named = label.match(/(?:conversation|chat)\\s+(?:with|titled|named)\\s+(.+)$/i);
  if (named) title = named[1].trim();
  if (!title) {  // the name at the top of the thread (an h3 on messenger.com; a hidden h2 comes before it)
    const rank = h => ({H3: 0, H2: 1, H1: 2}[h.tagName] ?? 3);
    const heads = Array.from((main || document).querySelectorAll('h3, h2, h1, [role="heading"]')).filter(h => {
      const b = h.getBoundingClientRect(); return b.width > 0 && b.top >= 0 && b.top < 220 && (h.innerText || '').trim();
    }).sort((a, b) => rank(a) - rank(b));
    if (heads.length) title = heads[0].innerText.trim();
  }
  return JSON.stringify({title: title, count: rows.length, messages: items.slice(-HISTORY)});
})()""".replace("SELECTORS", json.dumps(list(MESSAGE_SELECTORS))).replace("COMPOSERS", json.dumps(list(COMPOSER_SELECTORS))).replace(
    "PATH", json.dumps(PATH_PATTERN)).replace("HISTORY", str(HISTORY))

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
    return wa.run(argv, host=HOSTS, page_class=MessengerPage, app="Messenger", log_name="messenger", system=SYSTEM)


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
