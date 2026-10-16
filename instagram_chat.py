"""instagram_chat.py - Teto chats in Instagram DMs (instagram.com/direct, in the Teto browser) like in WhatsApp.

    python instagram_chat.py                  watch the open chat for 10 minutes, answer NEW messages by itself
    python instagram_chat.py --ask            show every draft and wait for y / n / edit / quit
    python instagram_chat.py --once           answer the newest message once, then stop
    python instagram_chat.py --minutes 30     watch longer
    python instagram_chat.py --no-signature   do not end messages with " - by teto"
    python instagram_chat.py --no-intro       do not start with "Hi! I'm Teto, nice to meet you :)"

It is the WhatsApp chat (whatsapp_chat.py: read it first) with another page reader. Everything else is shared, so
Teto behaves the same: sassy voice, hello once, a question every second reply, ":)" instead of emoji, the one-chat
pin, the risky-draft filter, the reply limit and the gap between sends, and a gate that only says yes for one message
and only on instagram.com.

Set-up (you, once): log in to instagram.com in the Teto browser, open ONE chat (instagram.com/direct/t/...) and leave
it in front. Teto reads only that chat and never opens or changes chats itself. Instagram may not like automated
accounts: use it with a friend who knows (that is the same rule as in WhatsApp).
"""
import json
import sys

import whatsapp_chat as wa

HOST = "instagram.com"
HISTORY = wa.HISTORY

SYSTEM = wa.SYSTEM.replace("WhatsApp", "Instagram")

# Seen live 2026-10-16 (structure and layout only, logs/instagram_probe.txt): every message is a div[role=article]
# with aria-roledescription="message" and NO id of its own (aria-labelledby is a React id that changes), our bubbles
# end at the right edge of the thread and theirs start at the left edge, the title is the h2 of the thread header
# (right of the chat list), and the box is div[role=textbox][contenteditable] with the placeholder "Message...".
MESSAGE_SELECTORS = (
    '[role="article"][aria-roledescription="message"]',
    '[role="article"][aria-roledescription]',
)
COMPOSER_SELECTORS = (
    'div[role="textbox"][contenteditable="true"]',
    'div[contenteditable="true"][aria-placeholder]',
)

_READ_JS = """(() => {
  let rows = [];
  for (const s of SELECTORS) {
    rows = Array.from(document.querySelectorAll(s));
    if (rows.length) break;
  }
  const hash = t => { let h = 5381; for (let i = 0; i < t.length; i++) h = ((h * 33) ^ t.charCodeAt(i)) >>> 0; return h.toString(16); };
  let pane = null;
  if (rows.length) {
    pane = rows[0].parentElement;
    while (pane && !pane.contains(rows[rows.length - 1])) pane = pane.parentElement;
    while (pane && pane.parentElement && pane.getBoundingClientRect().width < 600) pane = pane.parentElement;
  }
  const box = pane ? pane.getBoundingClientRect() : null;
  const labels = /^(you )?(replied|replying|forwarded)\\b/i;
  const items = rows.map(r => {
    const rect = r.getBoundingClientRect();
    // what you SEE decides: our bubbles end at the right edge of the thread, theirs start at the left edge
    const outgoing = !!box && (box.right - rect.right) < (rect.left - box.left);
    const leaves = Array.from(r.querySelectorAll('div[dir="auto"], span[dir="auto"]'))
      .filter(e => !e.querySelector('div[dir="auto"], span[dir="auto"]') && !labels.test((e.innerText || '').trim()));
    const text = leaves.map(e => e.innerText).join(' ').replace(/\\s+/g, ' ').trim() || '(a picture, sticker, GIF, voice message or post)';
    return {dir: outgoing ? 'out' : 'in', text: text};
  });
  // no id in the page: the id is the message plus the two before it (so a repeated "lol" is not the same message)
  items.forEach((m, i) => {
    const before = (i > 1 ? items[i - 2].dir + items[i - 2].text : '') + '#' + (i > 0 ? items[i - 1].dir + items[i - 1].text : '');
    m.id = 'h' + hash(before + '#' + m.dir + m.text);
    m.who = '';
  });
  const head = Array.from(document.querySelectorAll('h2')).find(h => { const r = h.getBoundingClientRect(); return r.width > 0 && r.left > 400 && r.top < 120; });
  return JSON.stringify({title: head ? head.innerText.trim() : '', count: rows.length, messages: items.slice(-HISTORY)});
})()""".replace("SELECTORS", json.dumps(list(MESSAGE_SELECTORS))).replace("HISTORY", str(HISTORY))

_FOCUS_JS = """(() => {
  for (const s of SELECTORS) {
    const c = document.querySelector(s);
    if (c) { c.focus(); return 'ok'; }
  }
  return 'none';
})()""".replace("SELECTORS", json.dumps(list(COMPOSER_SELECTORS)))


class InstagramPage(wa.WhatsAppPage):
    """Reads the open Instagram chat and types into its message box (same safe controller as in WhatsApp)."""

    APP = "Instagram"
    READ_JS = _READ_JS
    FOCUS_JS = _FOCUS_JS


def _main(argv):
    return wa.run(argv, host=HOST, page_class=InstagramPage, app="Instagram", log_name="instagram", system=SYSTEM)


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
