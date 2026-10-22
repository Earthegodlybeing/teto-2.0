"""notifications.py - "I'll tell Dawid": what the chat jobs leave for you, read later on the GUI's Notifications page.

When Teto (or Miku) promises a friend in WhatsApp, Instagram or Messenger to tell, pass on or ask Dawid something,
the job writes one notification here. The GUI shows them on its Notifications page and its button glows red until
you have seen them. Jobs run on their own (from the GUI or from VS Code), so the notifications live in a small
file, data/notifications.jsonl, that both sides can reach:

    store = Store()                               # data/notifications.jsonl (Store(None): kept only in memory)
    store.add("WhatsApp", "Anna", "can you ask Dawid about Friday?", "Sure, I'll ask him :)", "Anna asks about Friday")
    store.unread()                                # how many you have not seen yet
    store.all()                                   # newest first: dicts with id, time, app, chat, they, reply, note, read
    store.mark_read()                             # all of them (or mark_read([id, ...]))
    store.delete([id]) / store.delete_read()

The file is append-only (one JSON line per event: add, read, delete), so a job and the GUI never overwrite each
other; only the user's own delete rewrites it (compact). Unreadable lines are skipped.

Finding the promise: the chat prompt asks the model to end such a reply with the tag [[TELL_DAWID: what to tell him,
in English]]. The tag works in every language the friend writes in. split_relay() removes it before anything is sent.
If the model forgot the tag, promises() looks for the usual sentences ("I'll tell Dawid", "powiem Dawidowi", ...).
"""
import json
import os
import re
import secrets
import time
from pathlib import Path

PATH = Path(__file__).parent / "data" / "notifications.jsonl"
MAX_TEXT = 400  # what is kept of a chat message, a reply and a note
COMPACT_AFTER = 2000  # lines; a delete then rewrites the file with only what is left

TAG = "[[TELL_DAWID: what to tell him, in English, under 25 words]]"
_TAG = re.compile(r"\[\[\s*TELL[ _-]?DAWID\b\s*:?(.*?)(?:\]\]|$)", re.IGNORECASE | re.DOTALL)  # (also a cut-off tag)

_WHO = r"dawid\w*|him"
_NAME = r"(?:dawid|david)\w*"  # friends often write "David" (and the model copies them)
_FUTURE = r"(?:i['’]?ll|i will|i['’]m going to|i am going to|i['’]m gonna|gonna|let me|i can|i shall)"
_TELL = r"(?:tell|let|pass|ask|remind|inform|mention|relay|notify|message|text|warn|report|forward|deliver)"
_PROMISES = (  # fallback when the tag is missing: "I'll tell Dawid", "I'll relay that to David", Polish, Vietnamese
    re.compile(rf"\b{_FUTURE}\b[^.!?\n]{{0,50}}?\b{_TELL}\b[^.!?\n]{{0,40}}?\b{_NAME}\b", re.IGNORECASE),
    re.compile(rf"\b(?:i['’]?ll|i will) make sure {_NAME}\b", re.IGNORECASE),
    re.compile(rf"\b{_NAME} (?:will|shall|is going to|gets to) (?:hear|know|get|find out|see|read)\b", re.IGNORECASE),
    re.compile(r"\b(?:powiem|przeka[żz]ę|dam zna[ćc]|zapytam|poinformuj[ęe]|przypomn[ęe])\b[^.!?\n]{0,40}\b(?:dawid|david)\w*",
               re.IGNORECASE),
    re.compile(r"\b(?:s[ẽe]|để)\b[^.!?\n]{0,30}\b(?:nói|bảo|báo|nhắn|hỏi|kể)\b[^.!?\n]{0,30}\b(?:dawid|david)\b",
               re.IGNORECASE),
)
_PRONOUN = re.compile(  # "I'll let him know", "I'll pass it on": only when the friend's own messages named Dawid
    rf"\b{_FUTURE}\b[^.!?\n]{{0,50}}?\b{_TELL}\b[^.!?\n]{{0,30}}?\b(?:him|it on|that on|this on|it along|that along|"
    r"it over|that over|the message|your message|all that)\b", re.IGNORECASE)
_NAMED = re.compile(rf"\b{_NAME}\b", re.IGNORECASE)


def _ids(event):
    ids = event.get("ids")
    return [key for key in ids if isinstance(key, str)] if isinstance(ids, list) else []


def split_relay(text):
    """(the text without the tag, what the tag said or None when there is no tag). A cut-off tag is removed too."""
    found = _TAG.search(text)
    if not found:
        return text, None
    clean = " ".join(_TAG.sub(" ", text).split())
    return clean, " ".join(found.group(1).split())


def promises(text, context=""):
    """True when the text says (in the usual words) that the writer will tell or ask Dawid something. `context` = what
    the friend wrote lately: when it names Dawid/David, "I'll let him know" counts too."""
    if any(pattern.search(text) for pattern in _PROMISES):
        return True
    return bool(context and _NAMED.search(context) and _PRONOUN.search(text))


def relayed(text, note, context=""):
    """Is a reply that carries the tag a REAL promise to tell Dawid? Small models (Miku) put the tag on almost every reply
    and use it as a notes field ("ask if she wants a game"), so the tag alone is not trusted: the reply or the note must
    name Dawid/David, or the reply must promise to pass something on ("I'll let him know"), or the usual promise
    sentences must match (promises). `note` is the tag's text (None = no tag)."""
    if note is None:
        return promises(text, context)
    if promises(text, context) or _NAMED.search(f"{text} {note}") or _PRONOUN.search(text):
        return True
    return bool(context and _NAMED.search(context))


def _short(text, limit=MAX_TEXT):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class Store:
    """The notifications of the chat jobs. path=None keeps them in memory only (tests, a GUI without a data folder)."""

    def __init__(self, path=PATH):
        self.path = Path(path) if path is not None else None
        self._memory = []  # the lines of a store without a file
        self._changes = 0

    # -- the log ---------------------------------------------------------------------------------------
    def _lines(self):
        if self.path is None:
            return list(self._memory)
        try:
            return self.path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []

    def _append(self, event):
        line = json.dumps(event, ensure_ascii=False)
        if self.path is None:
            self._memory.append(line)
            self._changes += 1
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")  # one write per line: two writers do not mix their lines

    def _fold(self):
        """The notifications now (oldest first), made by replaying the events in order."""
        entries = {}
        for line in self._lines():
            try:
                event = json.loads(line)
                op = event["op"]
            except (ValueError, KeyError, TypeError):
                continue
            if op == "add" and isinstance(event.get("id"), str):
                entries[event["id"]] = {**{k: event.get(k, "") for k in ("id", "time", "app", "chat", "they", "reply", "note")},
                                        "read": False}  # fmt: skip
            elif op == "read":
                for key in list(entries) if event.get("all") else _ids(event):
                    if key in entries:
                        entries[key]["read"] = True
            elif op == "delete":
                for key in _ids(event):
                    entries.pop(key, None)
        return list(entries.values())

    def signature(self):
        """Changes whenever the notifications change: the GUI looks at it before it reads anything."""
        if self.path is None:
            return self._changes
        try:
            stat = self.path.stat()
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    # -- use -------------------------------------------------------------------------------------------
    def add(self, app, chat, they, reply, note=""):
        """Keep one notification (unread). Returns it."""
        entry = {"id": f"{time.time_ns()}-{secrets.token_hex(2)}", "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "app": _short(app, 40), "chat": _short(chat, 80), "they": _short(they), "reply": _short(reply),
                 "note": _short(note)}  # fmt: skip
        self._append({"op": "add", **entry})
        return {**entry, "read": False}

    def all(self):
        """Every notification, newest first."""
        return list(reversed(self._fold()))

    def unread(self):
        return sum(1 for entry in self._fold() if not entry["read"])

    def mark_read(self, ids=None):
        """Mark some (or, with no ids, all) notifications as seen."""
        if ids is None:
            if self.unread():
                self._append({"op": "read", "all": True})
        elif ids:
            self._append({"op": "read", "ids": list(ids)})

    def delete(self, ids):
        if ids:
            self._append({"op": "delete", "ids": list(ids)})
            self._compact()

    def delete_read(self):
        self.delete([entry["id"] for entry in self._fold() if entry["read"]])

    def _compact(self):
        """After a delete: when the log has grown long, write only what is left (the user's own action, so rare)."""
        lines = self._lines()
        if len(lines) < COMPACT_AFTER:
            return
        kept = [json.dumps({"op": "add", **{k: v for k, v in entry.items() if k != "read"}}, ensure_ascii=False)
                + ("\n" + json.dumps({"op": "read", "ids": [entry["id"]]}) if entry["read"] else "")
                for entry in self._fold()]  # fmt: skip
        if self.path is None:
            self._memory = "\n".join(kept).splitlines()
            return
        temp = self.path.with_suffix(".tmp")
        temp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
        os.replace(temp, self.path)
