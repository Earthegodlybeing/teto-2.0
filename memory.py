"""memory.py - Teto's long-term memory: things you told her to keep, in a local SQLite file.

Separate from the chat history (agents.Agent.history, the last 12 turns, gone on restart).
What you ask to keep ("/remember ...", "remember that ...") is saved as a note, fact, preference or decision.
Since 2026-10-18 (Dawid asked for it) automemory.py also files short automatic notes of kinds "chat", "job" and
"social" (an Instagram chat); they are marked as such, can be forgotten like any memory, and the oldest ones are
trimmed (config.MEMORY_AUTO_KEEP). Since 2026-10-18 every memory also has a "last used" time (set when it is saved or
corrected, and when it goes into a chat prompt: touch); expire() deletes the ones that were not used for a number of
days (automemory.sweep applies config.MEMORY_EXPIRE_DAYS_AUTO / _OWN). Secrets (passwords, keys, card numbers) are
always refused.

    store = MemoryStore()                       # data/memory.sqlite3 (git-ignored)
    store.add("Dawid prefers short answers")    # -> (id, True); the same text again -> (id, False)
    store.search("how long should answers be")  # best matches first; [] when nothing matches
    store.update(3, "new text"); store.delete(3); store.all()

Search uses SQLite's full-text index (FTS5, word matching with bm25 ranking), with a plain
LIKE search when this Python's SQLite has no FTS5. No embeddings yet: add them only when a
test set shows word matching misses things that matter.

Manual test:  python memory.py "search words"     (prints the matches from your real memory file)
"""
import re
import sqlite3
import sys
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

DEFAULT_PATH = Path(__file__).parent / "data" / "memory.sqlite3"
MAX_TEXT = 500  # one memory is a fact or a note, not a document
KINDS = ("note", "fact", "preference", "decision")  # what a person can ask to keep
AUTO_KINDS = ("chat", "job", "social")  # what Teto files by herself (automemory.py)
EPISODE_KINDS = ("episode",)  # one-line summaries of earlier chats (episodes.py): kept apart, never trimmed with the above

# Never stored, whatever the wording: it would sit in a plain file and be sent to the model.
_SECRET = re.compile(
    r"\b(?:passwords?|passwd|passcode|pin\s*(?:code|number)?|api[\s_-]?keys?|secret\s*keys?|access\s*tokens?"
    r"|auth\s*tokens?|private\s*keys?|seed\s*phrase|recovery\s*(?:code|phrase))\b"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}"
    r"|\b(?:\d[ -]?){13,19}\b"  # card-like numbers
    r"|\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}\b",  # IBAN-like account numbers
    re.IGNORECASE,
)
_STOP_WORDS = (  # words that say nothing about WHICH memory is meant
    "a an and are as at be but by can did do does for from had has have he her his how i if in is it its "
    "me my of on or our she so that the their them they this to was we were what when where which who "
    "why will with would you your teto please tell about know remember"
)
_STOP = frozenset(_STOP_WORDS.split())


class MemoryProblem(RuntimeError):
    """A memory that cannot be saved or found."""


@dataclass(frozen=True)
class Memory:
    id: int
    text: str
    kind: str
    source: str  # where it came from: "you (/remember)", "you (remember that ...)"
    created: str  # ISO date and time, UTC
    updated: str
    used: str = ""  # when it was last saved, corrected or put into a prompt ("" = never recorded: see `updated`)

    @property
    def is_auto(self):
        return self.kind in AUTO_KINDS

    def line(self, now=None):
        if self.kind == "episode":
            return f"#{self.id} Earlier chat ({when(self.created, now)}): {self.text}"
        return f"#{self.id} {self.text} ({self.kind}, saved {self.created[:10]})"


def when(created, now=None):
    """When a memory was made, the way you say it: "earlier today", "yesterday", "3 days ago", "on Mon 2 Nov".
    created is the stored ISO time (UTC); it is told in local time. now is for tests (an aware datetime)."""
    try:
        then = datetime.fromisoformat(created).astimezone()
    except (TypeError, ValueError):
        return "some time ago"
    now = (now or datetime.now(UTC)).astimezone()
    days = (now.date() - then.date()).days
    if days <= 0:
        return "earlier today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return f"{days} days ago, {then:%a} {then.day} {then:%b}"
    return f"on {then:%a} {then.day} {then:%b %Y}"


def is_secret(text):
    return _SECRET.search(text) is not None


def _canonical(text):
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class MemoryStore:
    def __init__(self, path=DEFAULT_PATH):
        self.path = Path(path) if str(path) != ":memory:" else path
        if isinstance(self.path, Path):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()  # the window, a job's reader thread and the chat all write
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)  # the GUI calls from a worker thread
        self._db.row_factory = sqlite3.Row
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY, text TEXT NOT NULL, canonical TEXT NOT NULL "
            "UNIQUE, kind TEXT NOT NULL, source TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL)"
        )
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(memories)")}
        if "used" not in columns:  # a memory file made before 2026-10-18: old rows count from `updated`
            self._db.execute("ALTER TABLE memories ADD COLUMN used TEXT")
        self.fts = self._make_index()
        self._db.commit()

    def _make_index(self):
        try:
            self._db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(text, content='memories', content_rowid='id')"
            )
        except sqlite3.OperationalError:  # this SQLite was built without FTS5
            return False
        self._db.executescript(
            """
            CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
              INSERT INTO memories_fts(rowid, text) VALUES (new.id, new.text); END;
            CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
              INSERT INTO memories_fts(memories_fts, rowid, text) VALUES ('delete', old.id, old.text); END;
            CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
              INSERT INTO memories_fts(memories_fts, rowid, text) VALUES ('delete', old.id, old.text);
              INSERT INTO memories_fts(rowid, text) VALUES (new.id, new.text); END;
            """
        )
        return True

    def close(self):
        self._db.close()

    # -- writing ---------------------------------------------------------------------------------

    def _check(self, text, kind):
        text = " ".join(str(text).split())
        if not text:
            raise MemoryProblem("there is nothing to remember")
        if len(text) > MAX_TEXT:
            raise MemoryProblem(f"that is too long for one memory ({len(text)} characters, max {MAX_TEXT})")
        if kind not in KINDS and kind not in AUTO_KINDS and kind not in EPISODE_KINDS:
            raise MemoryProblem(f"kind must be one of {', '.join(KINDS)}")
        if is_secret(text):
            raise MemoryProblem(
                "that looks like a password, key or account/card number; I don't keep those in memory "
                "(the memory file is plain text and goes to the model)"
            )
        return text

    def add(self, text, kind="note", source="you"):
        """(id, True) for a new memory, (id of the old one, False) if the same text is already kept."""
        with self._lock:
            text = self._check(text, kind)
            canonical = _canonical(text)
            old = self._db.execute("SELECT id FROM memories WHERE canonical = ?", (canonical,)).fetchone()
            if old is not None:
                return old["id"], False
            now = _now()
            cursor = self._db.execute(
                "INSERT INTO memories (text, canonical, kind, source, created, updated, used) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (text, canonical, kind, source, now, now, now),
            )
            self._db.commit()
            return cursor.lastrowid, True

    def update(self, memory_id, text):
        with self._lock:
            old = self.get(memory_id)
            text = self._check(text, old.kind)
            try:
                self._db.execute(
                    "UPDATE memories SET text = ?, canonical = ?, updated = ?, used = ? WHERE id = ?",
                    (text, _canonical(text), _now(), _now(), memory_id),
                )
            except sqlite3.IntegrityError as exc:
                raise MemoryProblem("another memory already says exactly that") from exc
            self._db.commit()
            return self.get(memory_id)

    def delete(self, memory_id):
        with self._lock:
            memory = self.get(memory_id)
            self._db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._db.commit()
            return memory

    def delete_many(self, memory_ids):
        ids = [int(i) for i in memory_ids]
        if not ids:
            return 0
        with self._lock:
            marks = ", ".join("?" * len(ids))
            cursor = self._db.execute(f"DELETE FROM memories WHERE id IN ({marks})", ids)
            self._db.commit()
            return cursor.rowcount

    # -- reading ---------------------------------------------------------------------------------

    @staticmethod
    def _memory(row):
        return Memory(row["id"], row["text"], row["kind"], row["source"], row["created"], row["updated"],
                      row["used"] or "")  # fmt: skip

    def get(self, memory_id):
        with self._lock:
            row = self._db.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
            if row is None:
                raise MemoryProblem(f"there is no memory #{memory_id}")
            return self._memory(row)

    def all(self):
        with self._lock:
            return [self._memory(r) for r in self._db.execute("SELECT * FROM memories ORDER BY id")]

    def count(self):
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]

    def search(self, query, limit=3, kinds=None):
        """The memories that share words with the query, best first. [] when none do: never a guess.
        kinds = only these kinds (e.g. KINDS for what a person asked to keep, AUTO_KINDS for the automatic notes)."""
        words = [w for w in re.findall(r"\w+", query.casefold()) if len(w) > 2 and w not in _STOP]
        if not words:
            return []
        kinds = tuple(kinds) if kinds is not None else None
        with self._lock:
            if self.fts:
                match = " OR ".join(f'"{w}"*' for w in dict.fromkeys(words))  # quoted: user text is never FTS syntax
                where = "memories_fts MATCH ?"
                args = [match]
                if kinds is not None:
                    where += f" AND m.kind IN ({', '.join('?' * len(kinds))})"
                    args += kinds
                rows = self._db.execute(
                    "SELECT m.* FROM memories_fts f JOIN memories m ON m.id = f.rowid "
                    f"WHERE {where} ORDER BY bm25(memories_fts) LIMIT ?",
                    (*args, limit),
                ).fetchall()
                return [self._memory(r) for r in rows]
            scored = []
            for memory in self.all():
                if kinds is not None and memory.kind not in kinds:
                    continue
                text = memory.text.casefold()
                hits = sum(w in text for w in dict.fromkeys(words))
                if hits:
                    scored.append((-hits, memory.id, memory))
            return [m for _, _, m in sorted(scored)[:limit]]

    def touch(self, memory_ids, now=None):
        """Mark these memories as used just now (the clock that expire() reads). Returns how many were marked."""
        ids = [int(i) for i in memory_ids]
        if not ids:
            return 0
        with self._lock:
            cursor = self._db.execute(
                f"UPDATE memories SET used = ? WHERE id IN ({', '.join('?' * len(ids))})", (now or _now(), *ids)
            )
            self._db.commit()
            return cursor.rowcount

    def expire(self, kinds, days, now=None):
        """Delete the memories of these kinds that were not used for `days` days. Returns them (so the caller can say
        what went). days <= 0 or no kinds = nothing expires. `now` is for tests (a datetime)."""
        kinds = tuple(kinds)
        if not kinds or days is None or days <= 0:
            return []
        cutoff = ((now or datetime.now(UTC)) - timedelta(days=days)).isoformat(timespec="seconds")
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM memories WHERE kind IN ({', '.join('?' * len(kinds))}) "
                "AND COALESCE(used, updated) < ? ORDER BY id",  # old files: no `used` yet, `updated` counts
                (*kinds, cutoff),
            ).fetchall()
            for row in rows:
                self._db.execute("DELETE FROM memories WHERE id = ?", (row["id"],))
            self._db.commit()
            return [self._memory(row) for row in rows]

    def prune(self, kinds, keep):
        """Delete the oldest memories of these kinds beyond the newest `keep`. Returns how many went."""
        kinds = tuple(kinds)
        with self._lock:
            marks = ", ".join("?" * len(kinds))
            rows = self._db.execute(
                f"SELECT id FROM memories WHERE kind IN ({marks}) ORDER BY id DESC LIMIT -1 OFFSET ?",
                (*kinds, max(0, int(keep))),
            ).fetchall()
            for row in rows:
                self._db.execute("DELETE FROM memories WHERE id = ?", (row["id"],))
            self._db.commit()
            return len(rows)


def _main(argv):
    store = MemoryStore()
    found = store.search(" ".join(argv)) if argv else store.all()
    print(f"{store.count()} memories in {store.path}" + (" (no full-text index)" if not store.fts else ""))
    for memory in found:
        print(memory.line())
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
