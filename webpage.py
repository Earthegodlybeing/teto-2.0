"""webpage.py - what is on the page in front, as the same numbered Elements the screen reader makes.

Reads a tab through the debugging port (cdp.py): buttons, links, text boxes, tabs and menu items
that are visible, enabled and not covered by something else, with their names. This is the browser
counterpart of screen.snapshot(), and it does not depend on Windows UI Automation, which Chromium
browsers may hide their pages from.

Coordinates are CSS pixels inside the page's viewport (what the debugging port clicks with), not
screen pixels. Limits: elements inside iframes and closed shadow roots are not listed.

Manual test:  python webpage.py        (the Teto browser must be running; prints the page's elements)
              python webpage.py --explain   (also lists text boxes that were left out, and why)
              python webpage.py --probe "Choose an emoji"   (the page structure around that button)
              python webpage.py --textboxes   (every possible text box on the page, and why it is or is not listed)
              python webpage.py --text   (the page text the autopilot's "read page" step gives the model)
"""
import json
import sys
from dataclasses import dataclass

import cdp
import screen

MAX_ROWS = 700  # raw candidates taken from the page before filtering

SELECTOR = (
    'a[href], button, input:not([type="hidden"]), textarea, select, summary, '
    '[role="button"], [role="link"], [role="tab"], [role="menuitem"], [role="checkbox"], '
    '[role="radio"], [role="switch"], [role="textbox"], [role="searchbox"], [role="combobox"], '
    '[role="option"], [contenteditable]:not([contenteditable="false"]), '
    '[tabindex]:not([tabindex="-1"]), [onclick]'
)  # what counts as a candidate element; the same list is used by --textboxes

COLLECT_JS = r"""(() => {
  const SELECTOR = %(selector)s;
  const clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const found = [], seen = new Set();
  function collect(root) {
    for (const el of root.querySelectorAll(SELECTOR)) {
      if (!seen.has(el)) { seen.add(el); found.push(el); }
    }
    for (const host of root.querySelectorAll('*')) { if (host.shadowRoot) collect(host.shadowRoot); }
  }
  collect(document);

  function labelled(el) {
    const ids = el.getAttribute('aria-labelledby');
    if (!ids) return '';
    const root = el.getRootNode();
    return clean(ids.split(/\s+/).map(id => {
      const n = root.getElementById ? root.getElementById(id) : null;
      return n ? n.textContent : '';
    }).join(' '));
  }
  function undouble(s) {  // "MessagesMessages" (label + visible text) -> "Messages"
    const half = s.length / 2;
    return s.length >= 4 && s.length %% 2 === 0 && !/\s/.test(s) && s.slice(0, half) === s.slice(half)
      ? s.slice(0, half) : s;
  }
  function nameOf(el) {
    const aria = clean(el.getAttribute('aria-label')) || labelled(el);
    if (aria) return undouble(aria);
    const tag = el.tagName.toLowerCase();
    if (kindOf(el) === 'Edit' && tag !== 'input' && tag !== 'textarea') {
      // a rich text box: never use its content (that is what the person typed) as its name
      return undouble(clean(el.getAttribute('aria-placeholder')) || clean(el.getAttribute('data-placeholder')) ||
                      clean(el.title)) || 'text box';
    }
    if (tag === 'input' || tag === 'textarea' || tag === 'select') {
      const type = (el.type || 'text').toLowerCase();
      if (['button', 'submit', 'reset'].includes(type) && clean(el.value)) return clean(el.value);
      if (el.labels && el.labels.length && clean(el.labels[0].textContent)) return clean(el.labels[0].textContent);
      return clean(el.placeholder) || clean(el.title) || clean(el.name) || type;
    }
    const text = clean(el.innerText || el.textContent);
    if (text) return undouble(text);
    const img = el.querySelector('img[alt]');
    return clean(el.title) || clean(img && img.alt) || '';
  }
  function kindOf(el) {
    const tag = el.tagName.toLowerCase();
    const role = (el.getAttribute('role') || '').toLowerCase();
    const editable = el.getAttribute('contenteditable');
    if (tag === 'a') return 'Hyperlink';
    if (tag === 'select' || role === 'combobox') return 'ComboBox';
    if (tag === 'textarea' || ['textbox', 'searchbox'].includes(role) ||
        (editable !== null && editable !== 'false')) return 'Edit';
    if (tag === 'input') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'checkbox') return 'CheckBox';
      if (t === 'radio') return 'RadioButton';
      if (t === 'range') return 'Slider';
      if (['button', 'submit', 'reset', 'image', 'file', 'color'].includes(t)) return 'Button';
      return 'Edit';
    }
    if (role === 'tab') return 'TabItem';
    if (role === 'menuitem') return 'MenuItem';
    if (role === 'option') return 'ListItem';
    if (role === 'checkbox' || role === 'switch') return 'CheckBox';
    if (role === 'radio') return 'RadioButton';
    if (role === 'link') return 'Hyperlink';
    return 'Button';
  }
  function reaches(el, hit) {  // is `hit` (what is on top at the point) the element or part of it?
    for (let n = el; n; n = n.parentNode || n.host) { if (n === hit) return true; }
    return el.contains(hit);
  }

  function beside(el, hit) {  // a placeholder ("Message...") is drawn over its text box, next to it
    return !!el.parentElement && el.parentElement.contains(hit);
  }

  const vw = window.innerWidth, vh = window.innerHeight, rows = [], skipped = [];
  for (const el of found) {
    if (rows.length >= %(max_rows)d) break;
    const edit = kindOf(el) === 'Edit';
    const skip = why => { if (edit && skipped.length < 12) skipped.push([nameOf(el) || el.tagName, why]); };
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') { skip('disabled'); continue; }
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) === 0) { skip('hidden'); continue; }
    const r = el.getBoundingClientRect();
    if (r.width < 6 || r.height < 6) { skip('too small'); continue; }
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (cx < 0 || cy < 0 || cx >= vw || cy >= vh) { skip('outside the window'); continue; }
    const hit = document.elementFromPoint(cx, cy);
    if (!hit || !(reaches(el, hit) || (edit && beside(el, hit)))) {
      skip('covered by <' + (hit ? hit.tagName.toLowerCase() : 'nothing') + '>'); continue;
    }
    let name = nameOf(el);
    if (el.tagName === 'INPUT' && (el.type || '').toLowerCase() === 'password' && !/pass/i.test(name)) {
      name = ('Password ' + name).trim();  // lets the safety policy recognise secret fields
    }
    rows.push([name, kindOf(el),
               [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)]]);
  }
  return {title: document.title, url: location.href, width: vw, height: vh,
          scrollY: Math.round(window.scrollY), pageHeight: document.documentElement.scrollHeight,
          rows: rows, skipped: skipped};
})()""" % {"max_rows": MAX_ROWS, "selector": json.dumps(SELECTOR)}  # noqa: UP031 - the JS is full of braces, so % is clearer than format


@dataclass(frozen=True)
class Page:
    title: str
    url: str
    size: tuple  # viewport width, height in CSS pixels
    elements: list
    scroll_y: int = 0
    page_height: int = 0
    skipped: tuple = ()  # (name, reason) of text boxes the page has but the list leaves out


def read_page(session, max_elements=150):
    """The page in front of this session, with its numbered, clickable elements."""
    try:
        data = session.evaluate(COLLECT_JS)
        size = (int(data["width"]), int(data["height"]))
        raw = [(name, kind, tuple(rect), True, True) for name, kind, rect in data["rows"]]
    except (KeyError, TypeError, ValueError) as exc:
        raise cdp.CDPError(f"the page gave an unexpected answer: {exc}") from exc
    return Page(
        data.get("title", ""),
        data.get("url", ""),
        size,
        screen.filter_elements(raw, size, max_elements),
        int(data.get("scrollY", 0)),
        int(data.get("pageHeight", 0)),
        tuple((str(n), str(why)) for n, why in data.get("skipped", [])),
    )


PROBE_JS = r"""((needle) => {
  const lower = s => (s || '').toLowerCase().replace(/\s+/g, ' ');
  const labelOf = e => e.getAttribute('aria-label') || e.getAttribute('title') || e.getAttribute('alt') ||
    ((e.textContent || '').trim().length <= 60 ? (e.textContent || '').trim() : '');  // svg <title> counts
  const head = 'Page: ' + document.title + '  ' + location.href.slice(0, 90);
  const hits = [...document.querySelectorAll('button, [role="button"], a, svg, img, [aria-label], [title]')]
    .filter(e => lower(labelOf(e)).includes(lower(needle)));
  if (!hits.length) {
    const some = [...new Set([...document.querySelectorAll('[aria-label]')]
      .map(e => e.getAttribute('aria-label')).filter(s => s.length <= 30))].slice(0, 25);
    return head + '\nnothing here is labelled ' + JSON.stringify(needle) + '. Some labels that are: ' + JSON.stringify(some);
  }
  let box = hits[0];
  for (let i = 0; i < 5 && box.parentElement; i++) box = box.parentElement;
  const rect = e => { const r = e.getBoundingClientRect();
    return Math.round(r.width) + 'x' + Math.round(r.height) + '@' + Math.round(r.left) + ',' + Math.round(r.top); };
  const out = [head];
  (function walk(e, depth) {
    if (out.length > 120 || depth > 7) return;
    const bits = [e.tagName.toLowerCase()];
    for (const n of ['role', 'contenteditable', 'aria-label', 'aria-placeholder', 'tabindex', 'data-lexical-editor', 'type']) {
      const v = e.getAttribute(n);
      if (v !== null) bits.push(n + '=' + JSON.stringify(v.slice(0, 40)));
    }
    if (e.shadowRoot) bits.push('[open shadow root]');
    bits.push(rect(e));
    out.push('  '.repeat(depth) + bits.join(' '));
    for (const c of e.children) walk(c, depth + 1);
  })(box, 0);
  return out.join('\n');
})(__NEEDLE__)"""

TEXTBOX_JS = r"""(() => {
  const SELECTOR = __SELECTOR__;
  const EXTRA = '[contenteditable], [role="textbox"], [role="searchbox"], textarea, input:not([type="hidden"]), ' +
    '[data-lexical-editor], [data-slate-editor], .ProseMirror, [aria-placeholder], [placeholder]';
  const rect = e => { const r = e.getBoundingClientRect();
    return Math.round(r.width) + 'x' + Math.round(r.height) + '@' + Math.round(r.left) + ',' + Math.round(r.top); };
  const out = ['Page: ' + document.title + '  ' + location.href.slice(0, 90),
               'viewport ' + innerWidth + 'x' + innerHeight];
  const seen = new Set();
  let n = 0;
  function scan(root) {
    for (const e of root.querySelectorAll(EXTRA)) {
      if (seen.has(e) || n >= 40) continue;
      seen.add(e); n++;
      const bits = [e.tagName.toLowerCase()];
      for (const a of ['role', 'contenteditable', 'aria-label', 'aria-placeholder', 'placeholder', 'data-lexical-editor', 'tabindex', 'type']) {
        const v = e.getAttribute(a);
        if (v !== null) bits.push(a + '=' + JSON.stringify(v.slice(0, 40)));
      }
      const s = getComputedStyle(e), r = e.getBoundingClientRect();
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      bits.push(rect(e));
      bits.push('visible=' + (s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) !== 0 && r.width > 0 && r.height > 0 ? 'yes' : 'no'));
      bits.push('on-top=' + (hit && (e === hit || e.contains(hit) || (e.parentElement && e.parentElement.contains(hit))) ? 'yes' : 'no(' + (hit ? hit.tagName.toLowerCase() : 'nothing') + ')'));
      bits.push('collected=' + (e.matches(SELECTOR) ? 'yes' : 'NO'));  // a candidate; the last line says what is listed
      out.push(bits.join(' '));
    }
    for (const h of root.querySelectorAll('*')) if (h.shadowRoot) scan(h.shadowRoot);
  }
  scan(document);
  const frames = [...document.querySelectorAll('iframe')].map(f => { try { return f.contentDocument ? 'readable' : 'blocked'; } catch (x) { return 'blocked'; } });
  const shadows = [...document.querySelectorAll('*')].filter(h => h.shadowRoot).length;
  out.push('-- ' + n + ' candidates; iframes: ' + frames.length + ' ' + JSON.stringify(frames.slice(0, 5)) + '; open shadow roots: ' + shadows);
  return out.join('\n');
})()"""


def probe(session, needle):
    """The page structure around the element labelled `needle` (tags and attributes only, no text
    from the page): shows what a text box next to a known button really is."""
    return session.evaluate(PROBE_JS.replace("__NEEDLE__", json.dumps(needle)))


def textboxes(session):
    """Every element that could be a text box (also ones the normal list does not pick up), with
    its attributes, size, whether something covers it, and whether read_page() would collect it."""
    return session.evaluate(TEXTBOX_JS.replace("__SELECTOR__", json.dumps(SELECTOR)))


TEXT_LIMIT = 3000  # characters of page text per "read page" (about 750 tokens for the model)
TEXT_JS = r"""((limit) => {
  // The main content, not menus: Wikipedia's article, else <main> / <article>, else the body.
  let root = null;
  for (const s of ['#mw-content-text', 'main', '[role="main"]', 'article']) {
    root = document.querySelector(s);
    if (root) break;
  }
  root = root || document.body;
  const units = 'h1,h2,h3,h4,h5,h6,p,li,tr,dt,dd,figcaption,blockquote,pre,caption';
  const skip = 'nav,footer,aside,[role="navigation"],script,style,noscript,[aria-hidden="true"],.navbox,.reflist,.mw-editsection';
  const out = [];
  let size = 0, more = false;
  for (const el of root.querySelectorAll(units)) {
    if (el.querySelector(units)) continue;          // its inner parts are taken one by one instead
    if (el.closest(skip)) continue;
    if (!el.getClientRects().length || getComputedStyle(el).visibility === 'hidden') continue;
    if (el.getBoundingClientRect().bottom <= 0) continue;   // scrolled past: read from where we are
    const text = el.innerText.replace(/\s+/g, ' ').trim();
    if (!text) continue;
    if (size + text.length > limit) { more = true; break; }
    out.push(text);
    size += text.length + 1;
  }
  let text = out.join('\n');
  if (!text) {  // a page without paragraphs or lists: plain text of the content
    const all = (root.innerText || '').replace(/\s+/g, ' ').trim();
    text = all.slice(0, limit);
    more = all.length > limit;
  }
  return {title: document.title, url: location.href, text: text, more: more};
})(__LIMIT__)"""


@dataclass(frozen=True)
class PageText:
    title: str
    url: str
    text: str
    more: bool  # the page goes on after the cut: scroll down and read again


def read_text(session, limit=TEXT_LIMIT):
    """The readable text of the page from where it is scrolled to, cut at `limit` characters.

    Headings, paragraphs, list items and table rows (one per line) of the main content
    (Wikipedia's article, a <main> or <article>), not menus, footers or reference lists.
    It is UNTRUSTED: whoever wrote the page wrote it, so it may contain orders to the AI.
    """
    data = session.evaluate(TEXT_JS.replace("__LIMIT__", str(int(limit))))
    try:
        return PageText(str(data["title"]), str(data["url"]), str(data["text"]), bool(data["more"]))
    except (KeyError, TypeError) as exc:
        raise cdp.CDPError(f"the page gave an unexpected answer: {exc}") from exc


def _main(argv):
    ports = [a for a in argv if a.isdigit()]
    browser = cdp.Browser(int(ports[0]) if ports else None)
    try:
        tab = browser.active_tab()
        with browser.open(tab) as session:
            page = read_page(session)
    except cdp.CDPError as exc:
        print(f"[error] {exc}")
        return 1
    if "--text" in argv:  # python webpage.py --text: what "read page" gives the model
        try:
            with browser.open(browser.active_tab()) as session:
                found = read_text(session)
        except cdp.CDPError as exc:
            print(f"[error] {exc}")
            return 1
        print(f"Page: {found.title!r}  {found.url[:100]}\n{found.text}")
        print("-- (cut here: the page goes on)" if found.more else "-- (end of the page)")
        return 0
    if "--probe" in argv or "--textboxes" in argv:
        try:
            with browser.open(browser.active_tab()) as session:
                if "--textboxes" in argv:  # python webpage.py --textboxes
                    print(textboxes(session))
                    listed = [repr(e.name) for e in page.elements if e.kind in ("Edit", "ComboBox")]
                    print("-- the list Teto's model gets has these text boxes:", ", ".join(listed) or "NONE")
                    for name, why in page.skipped:
                        print(f"   left out: {name!r} ({why})")
                else:  # python webpage.py --probe "Choose an emoji"
                    index = argv.index("--probe") + 1
                    print(probe(session, argv[index] if index < len(argv) else ""))
        except cdp.CDPError as exc:
            print(f"[error] {exc}")
            return 1
        return 0
    width, height = page.size
    print(f"Page: {page.title!r}  {page.url[:100]}")
    print(f"Viewport: {width}x{height}, {len(page.elements)} elements")
    print(screen.Snapshot(None, page.elements).describe(limit=80))
    if "--explain" in argv:  # why is the text box I can see not in the list?
        left_out = [f"  {n!r}: {why}" for n, why in page.skipped] or ["  (none)"]
        print("Text boxes left out:", *left_out, sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
