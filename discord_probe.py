"""discord_probe.py - READ-ONLY look at the Discord page in the Teto browser (nothing is clicked or typed).

Open discord.com/channels/... in the Teto browser (the chat in front, a few messages visible), then run

    python discord_probe.py

It writes logs/discord_probe.txt: how many elements match the selectors discord_chat.py uses, what the message lines,
the user panel (bottom left), the message box and the chat's entry in the DM list look like (tags, class-name stems
without their random suffix, the first word of aria-labels, the SHAPE of every text: "hello 12" -> "aaaaa 99"), and for avatars only
whether the address holds a user id and how many digits. Use it when discord_chat.py reads nothing, stops with "I cannot tell
which Discord messages are yours", or answers the wrong messages. The file shows the structure, not what people wrote.
"""
import json
import sys
from pathlib import Path

import cdp

OUT = Path(__file__).parent / "logs" / "discord_probe.txt"
SELECTORS = (
    'li[id^="chat-messages-"]', '[id^="message-content-"]', "li h3", '[class*="username"]', '[class*="mentioned"]',
    '[class*="mention"]', '[id^="message-reply-context"]', 'img[class*="avatar"]', 'div[role="textbox"]',
    '[contenteditable="true"]', 'section[class*="panels"]', 'div[class*="panels"]', '[class*="avatarWrapper"]',
    'ol[data-list-id="chat-messages"]', 'a[aria-current="page"]', "h1", "h2", "h3",
)  # fmt: skip

JS = """((selectors) => {
  const shape = t => String(t || '').replace(/[A-Za-z\\u00C0-\\u024F\\u1E00-\\u1EFF]/g, 'a').replace(/[0-9]/g, '9').slice(0, 40);
  const labelShape = t => { const w = String(t || '').split(' '); return w.slice(0, 1).join(' ') + (w.length > 1 ? ' ' + shape(w.slice(1).join(' ')) : ''); };  // the first word only ("Message"): the rest is a name
  const stem = c => String(c).replace(/_{1,2}[A-Za-z0-9-]{5,7}$/, '');
  const classes = e => (typeof e.className === 'string' ? e.className : '').split(/\\s+/).filter(Boolean).map(stem).join(' ');
  const avatar = img => {
    const src = img.getAttribute('src') || '';
    const m = /(users|avatars)\\/(\\d{15,})\\//.exec(src);
    return {kind: m ? m[1] : (/embed\\/avatars/.test(src) ? 'default' : 'other'), idDigits: m ? m[2].length : 0, cls: classes(img)};
  };
  const out = {path: location.pathname.replace(/[0-9]+/g, '9'), title: shape(document.title), counts: {}, rows: [], panels: [], boxes: [], listEntry: null};
  out.titleTail = document.title.slice(-12);
  for (const s of selectors) { try { out.counts[s] = document.querySelectorAll(s).length; } catch (e) { out.counts[s] = -1; } }
  const rows = Array.from(document.querySelectorAll('li[id^="chat-messages-"]')).filter(r => r.getBoundingClientRect().width > 0);
  const pick = rows.length > 6 ? rows.slice(0, 2).concat(rows.slice(-4)) : rows;
  for (const li of pick) {
    const head = li.querySelector('h3');
    const body = li.querySelector('[id^="message-content-"]');
    const reply = li.querySelector('[id^="message-reply-context"]');
    const imgs = Array.from(li.querySelectorAll('img')).map(i => ({cls: classes(i), inReply: !!i.closest('[id^="message-reply-context"]'), avatar: /avatar/.test(i.className) ? avatar(i) : null}));
    out.rows.push({
      id: li.id.replace(/[0-9]+/g, '9'), cls: classes(li), children: li.children.length,
      head: head ? {cls: classes(head), text: shape(head.textContent), usernames: Array.from(head.querySelectorAll('[class*="username"]')).map(e => ({cls: classes(e), text: shape(e.textContent)}))} : null,
      body: body ? {id: body.id.replace(/[0-9]+/g, '9'), text: shape(body.textContent), mentions: Array.from(body.querySelectorAll('[class*="mention"]')).map(e => ({cls: classes(e), text: shape(e.textContent)}))} : null,
      mentionedInside: Array.from(li.querySelectorAll('[class*="mentioned"]')).map(e => classes(e)),
      reply: reply ? {id: reply.id.replace(/[0-9]+/g, '9'), text: shape(reply.textContent), usernames: Array.from(reply.querySelectorAll('[class*="username"]')).map(e => shape(e.textContent))} : null,
      images: imgs.slice(0, 4),
      left: Math.round(li.getBoundingClientRect().left), right: Math.round(li.getBoundingClientRect().right),
    });
  }
  for (const sel of ['section[class*="panels"]', 'div[class*="panels"]', 'section[aria-label*="ser"]', '[class*="avatarWrapper"]']) {
    const area = document.querySelector(sel);
    if (!area) continue;
    const b = area.getBoundingClientRect();
    out.panels.push({sel: sel, tag: area.tagName.toLowerCase(), cls: classes(area), label: labelShape(area.getAttribute('aria-label')), left: Math.round(b.left), top: Math.round(b.top), width: Math.round(b.width),
      avatars: Array.from(area.querySelectorAll('img')).slice(0, 3).map(avatar),
      leaves: Array.from(area.querySelectorAll('div, span')).filter(e => !e.querySelector('div, span') && (e.textContent || '').trim()).slice(0, 8).map(e => ({cls: classes(e), text: shape(e.textContent)}))});
  }
  for (const b of Array.from(document.querySelectorAll('div[role="textbox"], [contenteditable="true"], input, textarea')).slice(0, 6)) {
    const r = b.getBoundingClientRect();
    out.boxes.push({tag: b.tagName.toLowerCase(), role: b.getAttribute('role'), editable: b.getAttribute('contenteditable'),
      label: labelShape(b.getAttribute('aria-label')), placeholder: shape(b.getAttribute('aria-placeholder') || b.getAttribute('placeholder')),
      left: Math.round(r.left), top: Math.round(r.top), width: Math.round(r.width)});
  }
  const entry = document.querySelector('a[href="' + location.pathname + '"]');
  if (entry) out.listEntry = {cls: classes(entry), current: entry.getAttribute('aria-current'), leaves: Array.from(entry.querySelectorAll('div, span')).filter(e => !e.querySelector('div, span') && (e.textContent || '').trim()).slice(0, 6).map(e => ({cls: classes(e), text: shape(e.textContent)}))};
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
    print(f"written: {out} ({len(data.get('rows', []))} message lines, {len(data.get('panels', []))} user panel candidates, "
          f"{len(data.get('boxes', []))} message-box candidates)")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
