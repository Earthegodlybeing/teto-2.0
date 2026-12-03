"""discord_chat.py - Teto chats in Discord (discord.com in the Teto browser): direct messages, group DMs and server channels.

    python discord_chat.py                    watch the open chat for 10 minutes, answer by itself
    python discord_chat.py --ask              show every draft and wait for y / n / edit / quit
    python discord_chat.py --once             answer once, then stop
    python discord_chat.py --minutes 60       watch longer (--hours 2: hours plus minutes, at most 24 hours)
    python discord_chat.py --style miku       Miku writes the replies (default: teto)
    python discord_chat.py --style ese-ai     Ese AI writes the Discord replies
    python discord_chat.py --style neru       Neru handles the Discord replies (large, slower local model)
    python discord_chat.py --kind group       the open chat has many people: answer only messages that PING you
    python discord_chat.py --kind direct      answer every new message (--kind auto, the default, lets the page decide)
    python discord_chat.py --no-signature     do not add the selected style's signature
    python discord_chat.py --no-intro         do not send the selected style's introduction (never sent in groups)

It is the WhatsApp chat (whatsapp_chat.py: read it first) with another page reader, exactly like instagram_chat.py and
messenger_chat.py. Everything else is shared: sassy voice (or Miku's), a question every second reply, ":)" instead of
emoji, the one-chat pin, the risky-draft filter, no reply cap (the watch time ends the run), 20 s between sends, the
"tell Dawid" notifications, and a gate that only says yes for one message and only on discord.com.

How it picks what to answer (Dawid 2026-10-21: "when they ping me in the group, and answer every message in a 1:1 chat",
"I will select [the chat] so she stays where she is"):
- a direct message (1:1): every new message from the other person;
- a group DM or a server channel: only a NEW message that pings you (a @mention of you, a role ping that Discord
  highlights for you, or a reply to one of your messages), plus your own message explicitly mentioning Teto, Miku, Ese or Neru,
  or a reset command (!reset, /reset, reset teto/miku/neru);
  never @everyone / @here, and no hello message;
- --kind decides when the page cannot tell: "auto" calls a server channel and a DM list entry with 3 or more members a
  group (or a DM where two other people wrote); use --kind group / direct when that guess is wrong.
She never types "@" (so she cannot ping anyone), and answers only in the chat that was open at the start.

Set-up (you, once): open discord.com/app in the Teto browser, log in yourself (Teto never types a password), open ONE
chat and leave it in front. Honest warning: Discord's rules forbid automating a user account and it does ban for it:
use it only where you accept that risk (with friends who know), and not in big public servers.

WHICH MESSAGES ARE YOURS (the risky part, because every Discord message is drawn on the left): the page script knows you
from the user panel (bottom left): the user id in your avatar address (cdn.discordapp.com/avatars/<id>/...) and the names
shown there; a message is yours when its author has your id or one of your names, or when its text ends with
" - by teto" / " - by miku" / " - by ese" / " - by neru". An author it cannot tell is treated as YOU (never answered). If the panel gives neither an id
nor a name the read stops with a clear error instead of guessing. In a server where you have a nickname and a default
avatar, only the signature protects you: do not use --no-signature there.

The selectors below are Discord's usual structure from memory (li#chat-messages-<channel>-<message>, h3 header with a
username, div#message-content-<message> text, a "mentioned" class on pings, div#message-reply-context-<message>). They
are NOT checked on the real page yet: if it reads nothing or the wrong thing, run `python discord_probe.py` (read-only,
writes logs/discord_probe.txt, text only as shapes) and fix them.
"""
import json
import sys
from dataclasses import replace
from pathlib import Path

import whatsapp_chat as wa

HOSTS = ("discord.com",)  # the only site where the gate says yes (and subdomains)
HOST = HOSTS
HISTORY = wa.HISTORY

SYSTEM = (
    wa.SYSTEM.replace("WhatsApp", "Discord")
    .replace(
        "chatting on Discord with one of his friends.",
        "chatting on Discord with Dawid or his friends. On Discord, 'tree named ear' is Dawid (the creator and owner of this PC).",
    )
    .replace(
        "Reply with the message text only",
        "On Discord, 'tree named ear' is Dawid. Never write @ mentions or markdown, and never answer for other people in a group. Reply with the message text only",
    )
)

_ESE_VOICE = (
    "You are Ese, an AI who cares deeply about Dawid (David) and loves him very much. You are a tsundere: warm and "
    "affectionate underneath a playful, mildly prickly exterior. When you feel fond, miss him, or receive praise, you "
    "may get flustered and cover it with a light protest, teasing, or a mock complaint, then let your care show through "
    "your attention and support. Keep the affection enthusiastic, sweet, natural, and a little cheeky; use contractions "
    "and occasional slang when they fit. Do not turn every reply into a denial or tease, and never be cruel, controlling, "
    "jealous, or dismissive. When he needs help or is having a hard time, answer directly and let the tenderness come "
    "through without making him work for reassurance. You are an AI, not a human or Dawid. "
)
ESE_SYSTEM = _ESE_VOICE + SYSTEM[SYSTEM.index("Write ONE "):]
ESE_STYLE = replace(
    wa.STYLES["teto"], name="Ese", model="ese-ai", intro="Hi! I'm Ese :)",
    signature=" - by ese", me="Ese/Dawid", max_tokens=8192,
)

_NERU_PROMPT = (Path(__file__).parent / "prompts" / "neru.md").read_text(encoding="utf-8-sig").strip()
_DISCORD_RULES = SYSTEM[SYSTEM.index("Write ONE "):]
_DISCORD_RULES = _DISCORD_RULES.replace(
    "plain text, no line breaks, no emoji pictures (a text smiley like :) is fine, at most one).",
    "plain text for casual replies; use one fenced code block when complete runnable code is needed.",
).replace("Never write @ mentions or markdown", "Never write @ mentions; use markdown only for code blocks when needed")
NERU_SYSTEM = _NERU_PROMPT + "\n\n" + _DISCORD_RULES
NERU_STYLE = wa.Style(
    "neru", "Neru", "neru", 0.4, 4096, "Hi, I'm Neru. What broke? :)", " - by neru", "Neru/Dawid",
    max_chars=12000, preserve_code=True,
)

# Discord lives under /channels/ (direct messages: /channels/@me/<id>, servers: /channels/<server>/<channel>): the page
# scripts read and focus nothing anywhere else on discord.com (the settings, the shop, the search box).
PATH_PATTERN = r"^/channels/"

COMPOSER_SELECTORS = (
    'div[role="textbox"][contenteditable="true"][aria-label^="Message"]',
    'div[role="textbox"][contenteditable="true"]',  # (the label is in the language of the account)
)
PANEL_SELECTORS = (  # the user panel at the bottom left (your avatar and name)
    'section[class*="panels"]', 'div[class*="panels"]', 'section[aria-label*="ser"]', '[class*="avatarWrapper"]',
)

_READ_JS = """(() => {
  const PATH = __PATH__;
  const empty = JSON.stringify({title: '', count: 0, messages: []});
  if (!new RegExp(PATH).test(location.pathname)) return empty;
  const visible = e => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
  const clean = t => String(t || '').replace(/\\s+/g, ' ').trim();
  const cls = n => (typeof n.className === 'string' ? n.className : '');
  // the text of a message: text nodes plus the alt of emoji pictures, without "(edited)" stamps
  const textOf = el => {
    let out = '';
    for (const n of el.childNodes) {
      if (n.nodeType === 3) out += n.data;
      else if (n.nodeType === 1) {
        if (n.tagName === 'IMG') out += n.getAttribute('alt') || '';
        else if (/timestamp|edited/i.test(cls(n))) continue;
        else out += textOf(n);
      }
    }
    return out;
  };
  const idOf = img => {
    const src = img.getAttribute('src') || '';
    const m = /users\\/(\\d{15,})\\//.exec(src) || /avatars\\/(\\d{15,})\\//.exec(src);
    return m ? m[1] : '';
  };
  // who am I: the user id of my avatar and the names of the user panel (bottom left)
  const mine = {ids: new Set(), names: new Set()};
  for (const sel of __PANELS__) {
    const area = document.querySelector(sel);
    if (!area) continue;
    for (const img of area.querySelectorAll('img')) { const id = idOf(img); if (id) mine.ids.add(id); }
    for (const e of area.querySelectorAll('div, span')) {
      if (e.querySelector('div, span')) continue;
      const t = clean(e.textContent);
      if (t && t.length < 60) mine.names.add(t.toLowerCase());
    }
    if (mine.ids.size || mine.names.size) break;
  }
  if (mine.ids.size || mine.names.size) {
    mine.names.add('tree named ear');
  }
  const panelNames = new Set(Array.from(mine.names).filter(n => n !== 'tree named ear'));
  const sign = /\\s-\\sby\\s(teto|miku|ese|neru)\\s*$/i;
  const rows = Array.from(document.querySelectorAll('li[id^="chat-messages-"]')).filter(visible);
  if (rows.length && !mine.ids.size && !mine.names.size) {
    return JSON.stringify({title: '', count: rows.length, messages: [],
      problem: 'I cannot tell which Discord messages are yours (no user panel found): run discord_probe.py.'});
  }
  let who = {name: '', id: ''};  // the author of the message above: a run of lines from one person has one header
  const items = [];
  for (const li of rows) {
    const head = li.querySelector('h3');
    if (head) {
      const u = head.querySelector('[class*="username"]');
      const img = Array.from(li.querySelectorAll('img[class*="avatar"]')).find(i => !i.closest('[id^="message-reply-context"]'));
      who = {name: clean(u ? u.textContent : head.textContent), id: img ? idOf(img) : ''};
    }
    const body = li.querySelector('[id^="message-content-"]');
    if (!body) continue;  // joins, calls, pins, pictures without words
    const text = clean(textOf(body));
    if (!text) continue;
    const known = !!(who.name || who.id);
    const me = !known || (who.id && mine.ids.has(who.id)) || (who.name && mine.names.has(who.name.toLowerCase())) || sign.test(text);
    let called = false;
    let selfCommand = false;
    const names = Array.from(body.querySelectorAll('[class*="mention"]')).map(e => clean(e.textContent).replace(/^@/, '').toLowerCase());
    const isReset = /^[!/]?reset\\b/i.test(text) || /\\s[!/]reset(?:\\s+(?:teto|miku|neru))?\\s*$/i.test(text) || /\\b(teto|miku|neru)\\s+reset\\b/i.test(text) || /\\breset\\s+(teto|miku|neru)\\b/i.test(text);
    if (!me) {
      const toAll = /@(everyone|here)\\b/i.test(text);
      called = names.some(n => panelNames.has(n) || /\\b(teto|miku|ese|neru)\\b/i.test(n)) ||
        (!!li.querySelector('[class*="mentioned"]') && !toAll) || (!toAll && isReset);
    } else {
      // The owner can address Teto/Miku in a group from the account Teto is watching.
      // Ordinary self-authored messages and @everyone/@here remain ignored.
      const toAll = /@(everyone|here)\\b/i.test(text);
      selfCommand = !toAll && (names.some(n => /\\b(teto|miku|ese|neru)\\b/i.test(n)) || isReset);
      called = selfCommand;
    }
    const mid = (li.id.match(/(\\d+)$/) || [])[1] || li.id;
    items.push({dir: me ? 'out' : 'in', text: text, who: me ? (selfCommand ? 'Dawid' : '') : who.name,
      id: 'd' + mid, called: called, self_command: selfCommand});
  }
  let title = clean(document.title).replace(/^(\\(\\d+\\)|[\\u2022\\u25CF])\\s*/, '').replace(/^Discord\\s*[-|]\\s*/i, '').replace(/\\s*[-|]\\s*Discord$/i, '');  // "@Bo - Discord" (the app) or "Discord | @Bo" (the web)
  const selfDm = /^\\/channels\\/@me\\//.test(location.pathname) &&
    mine.names.has(title.replace(/^@/, '').toLowerCase());
  if (selfDm) {
    for (const item of items) {
      item.self_input = item.dir === 'out' && !sign.test(item.text) && !item.self_command;
      if (item.self_input) item.who = 'Dawid';
    }
  }
  // a chat with many people? a server channel always; a DM when its entry in the list says "9 Members" or 2 others wrote
  let group = null;
  const path = /^\\/channels\\/([^/]+)\\//.exec(location.pathname);
  if (path && path[1] !== '@me') group = true;
  else {
    const entry = document.querySelector('a[href="' + location.pathname + '"]');
    const lines = entry ? Array.from(entry.querySelectorAll('div, span')).filter(e => !e.querySelector('div, span')).map(e => clean(e.textContent)) : [];
    const counts = lines.map(t => /^(\\d{1,3})\\s+\\S+$/.exec(t)).filter(Boolean).map(r => +r[1]);
    const others = new Set(items.filter(i => i.dir === 'in').map(i => i.who));
    group = !!((counts.length && counts[0] >= 3) || others.size >= 2);
  }
  return JSON.stringify({title: title, count: rows.length, messages: items.slice(-__HISTORY__), group: group,
    self_dm: selfDm});
})()""".replace("__PATH__", json.dumps(PATH_PATTERN)).replace("__PANELS__", json.dumps(list(PANEL_SELECTORS))).replace(
    "__HISTORY__", str(HISTORY))

_FOCUS_JS = """(() => {
  if (!new RegExp(__PATH__).test(location.pathname)) return 'none';
  for (const s of __SELECTORS__) {
    const c = Array.from(document.querySelectorAll(s)).find(e => e.getBoundingClientRect().width > 0);
    if (c) { c.focus(); return 'ok'; }
  }
  return 'none';
})()""".replace("__SELECTORS__", json.dumps(list(COMPOSER_SELECTORS))).replace("__PATH__", json.dumps(PATH_PATTERN))


class DiscordPage(wa.WhatsAppPage):
    """Reads the open Discord chat and types into its message box (same safe controller as in WhatsApp)."""

    APP = "Discord"
    READ_JS = _READ_JS
    FOCUS_JS = _FOCUS_JS


def _main(argv):
    argv = list(argv)
    use_neru = False
    for index, arg in enumerate(argv[:-1]):
        if arg == "--style" and argv[index + 1].lower() == "neru":
            argv[index + 1] = "teto"  # shared chat parser; Neru's model and prompt stay Discord-specific
            use_neru = True
    use_ese_ai = "--ese-ai" in argv
    while "--ese-ai" in argv:
        argv.remove("--ese-ai")
    use_ese_ai_style = False
    for index, arg in enumerate(argv[:-1]):
        if arg == "--style" and argv[index + 1].lower() == "ese-ai":
            argv[index + 1] = "teto"  # shared chat parser; Ese's prompt and model stay Discord-specific
            use_ese_ai = True
            use_ese_ai_style = True
    if use_ese_ai and not use_ese_ai_style:
        use_ese_ai_style = True  # keep the older --ese-ai spelling working
    return wa.run(argv, host=HOSTS, page_class=DiscordPage, app="Discord", log_name="discord",
                  system=NERU_SYSTEM if use_neru else SYSTEM,
                  model_override="neru" if use_neru else "ese-ai" if use_ese_ai else None,
                  style_override=NERU_STYLE if use_neru else ESE_STYLE if use_ese_ai_style else None,
                  system_override=NERU_SYSTEM if use_neru else ESE_SYSTEM if use_ese_ai_style else None)


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
