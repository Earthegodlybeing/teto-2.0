"""kokoro_client.py - the window's side of Teto's natural speaking voice: starts kokoro_worker.py in .venv_kokoro and
asks it to write the spoken sentence into a wave file (Kokoro speaks, RVC then makes it Teto's voice).

Standard library only, because it lives in the main environment (the heavy parts stay in .venv_kokoro).

  KokoroClient(emit, ...)    emit("kokoro", event) reports loading / ready / note / error / exit (what the window shows)
    .missing()               why it cannot start (not installed, no model files), else None
    .start() / .stop()       loading takes a few seconds, so start it early; stop ends it
    .ready                   True when a sentence can be asked for now
    .voice / .speed          sent with every request, so changing them needs no restart
    .fade                    seconds the end of each sentence fades out (sent with every request)
    .say_as                  {"Dawid": "Dahvid"}: words Kokoro must say differently (it reads names the English way)
    .synthesize(text, dst)   blocks until the file is written; raises KokoroError when it cannot (callers then keep
                             the Windows voice, so Teto is never silent because of this)
"""
import codecs
import json
import os
import re
import subprocess
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREFIX = "@kokoro "
MAX_RESTARTS = 2  # a worker that keeps dying is left alone; the Windows voice stays
LOAD_WAIT = 8.0  # seconds a sentence waits for a worker that is still loading (a few seconds at the start)


def respell(text, say_as):
    """`text` with every whole word of `say_as` (any case) replaced by how Kokoro should say it."""
    for word, spoken in (say_as or {}).items():
        if isinstance(word, str) and isinstance(spoken, str) and word.strip():
            text = re.sub(rf"(?<!\w){re.escape(word.strip())}(?!\w)", lambda _, s=spoken: s, text, flags=re.IGNORECASE)
    return text


class KokoroError(Exception):
    """A sentence could not be spoken (not ready, failed, timed out, worker gone)."""


def decode(line, prefix=PREFIX):
    """The event dict of an "@kokoro {json}" line (or another worker's `prefix`), None for any other line."""
    line = line.strip()
    if not line.startswith(prefix):
        return None
    try:
        event = json.loads(line[len(prefix) :])
    except ValueError:
        return None
    return event if isinstance(event, dict) and "event" in event else None


def kokoro_python(root=HERE):
    return Path(root) / ".venv_kokoro" / "Scripts" / "python.exe"


class KokoroClient:
    # What differs for another voice worker built the same way (chatterbox_client.ChatterboxClient):
    KIND = "kokoro"  # the emit() kind of its events
    NAME = "natural voice"  # how messages call it
    LABEL = "natural"  # the "voice" of the Speaker's fallback event
    WORKER = "kokoro_worker.py"
    PREFIX = PREFIX
    ERROR = KokoroError

    def __init__(self, emit, *, popen=subprocess.Popen, root=HERE, python=None, model=None, voices=None,
                 voice="af_heart", speed=1.0, fade=0.3, say_as=None, load_wait=LOAD_WAIT):  # fmt: skip
        self._emit = emit
        self._popen = popen
        self._root = Path(root)
        self._python = Path(python) if python else kokoro_python(root)
        self._model = Path(model) if model else self._root / "voice_models" / "kokoro-v1.0.onnx"
        self._voices = Path(voices) if voices else self._root / "voice_models" / "voices-v1.0.bin"
        self.voice = voice
        self.speed = speed
        self.fade = fade
        self.say_as = dict(say_as or {})
        self._load_wait = load_wait
        self._args = ["--model", str(self._model), "--voices", str(self._voices)]
        self._proc = None
        self._ready = False
        self._ready_flag = threading.Event()
        self._restarts = 0
        self._next_id = 0
        self._waiting = {}  # request id -> [threading.Event, event dict or None]
        self._lock = threading.Lock()

    def _env(self):
        """The worker's environment."""
        return dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONUNBUFFERED="1")

    def _request(self, ident, text, target):
        """The JSON request for one sentence."""
        return {"id": ident, "text": respell(text, self.say_as), "out": str(target), "voice": self.voice,
                "speed": self.speed, "fade": self.fade}  # fmt: skip

    def _restart_allowed(self):
        """Whether a worker that is gone may be started again for this sentence (counted)."""
        if self._restarts < MAX_RESTARTS:
            self._restarts += 1
            return True
        return False

    def missing(self):
        """Why the natural voice cannot start (not installed), else None."""
        if not self._python.exists():
            return "the natural voice is not installed yet: run  python setup_kokoro.py  once"
        if not (self._root / "kokoro_worker.py").exists():
            return "kokoro_worker.py is missing"
        for path in (self._model, self._voices):
            if not path.exists():
                return f"a natural voice file is missing: {path}"
        return None

    @property
    def ready(self):
        with self._lock:
            return self._ready and self._proc is not None and self._proc.poll() is None

    def running(self):
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start(self):
        """None when started (or already running), else the reason it could not start."""
        problem = self.missing()
        if problem:
            return problem
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return None
            env = self._env()
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            try:
                proc = self._popen(
                    [str(self._python), "-u", str(self._root / self.WORKER), *self._args],
                    cwd=str(self._root), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, creationflags=flags,
                )  # fmt: skip
            except OSError as exc:
                return f"could not start the {self.NAME}: {exc}"
            self._proc = proc
            self._ready = False
            self._ready_flag.clear()
        threading.Thread(target=self._read, args=(proc,), daemon=True).start()
        return None

    def _read(self, proc):
        tail = []
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        buffer = ""
        stream = proc.stdout
        while True:
            chunk = stream.read1(4096) if hasattr(stream, "read1") else stream.read(4096)
            if not chunk:
                break
            buffer += decoder.decode(chunk)
            *lines, buffer = buffer.split("\n")
            for line in lines:
                event = decode(line, self.PREFIX)
                if event is not None:
                    self._handle(proc, event)
                elif line.strip():
                    tail = [*tail, line.strip()][-8:]
        code = proc.wait()
        for pipe in (stream, getattr(proc, "stdin", None)):
            try:
                if pipe is not None:
                    pipe.close()
            except (OSError, ValueError):
                pass
        with self._lock:
            current = self._proc is proc
            if current:
                self._proc = None
                self._ready = False
                self._ready_flag.set()  # whoever waits for the loading stops waiting: it will not come
            waiting, self._waiting = list(self._waiting.values()), {}
        for slot in waiting:  # nobody keeps waiting for a worker that is gone
            slot[1] = {"event": "error", "message": f"the {self.NAME} stopped"}
            slot[0].set()
        self._emit(self.KIND, {"event": "exit", "code": code, "tail": tail, "current": current})

    def _handle(self, proc, event):
        kind = event.get("event")
        if kind == "ready":
            with self._lock:
                if self._proc is proc:
                    self._ready = True
                    self._ready_flag.set()
        if kind in ("done", "error") and event.get("id") is not None:
            with self._lock:
                slot = self._waiting.pop(event["id"], None)
            if slot is not None:
                slot[1] = event
                slot[0].set()
                return
        self._emit(self.KIND, event)

    def synthesize(self, text, target, timeout=60):
        """Write `text` spoken by Kokoro to the wave file `target`. Raises KokoroError (the caller keeps the Windows
        voice)."""
        if not self.ready:
            with self._lock:
                alive = self._proc is not None and self._proc.poll() is None
            restart = not alive and self._restart_allowed()
            if restart:
                problem = self.start()
                if problem:
                    raise self.ERROR(problem)
                alive = True
            if not alive:
                raise self.ERROR(f"the {self.NAME} is not running")
            if not (self._ready_flag.wait(self._load_wait) and self.ready):  # still loading, or it died while loading
                raise self.ERROR(f"the {self.NAME} is still loading")
        slot = [threading.Event(), None]
        with self._lock:
            proc = self._proc
            self._next_id += 1
            ident = self._next_id
            self._waiting[ident] = slot
        request = self._request(ident, text, target)
        try:
            proc.stdin.write((json.dumps(request) + "\n").encode("utf-8"))
            proc.stdin.flush()
        except (OSError, ValueError, AttributeError) as exc:
            with self._lock:
                self._waiting.pop(ident, None)
            raise self.ERROR(f"could not ask the {self.NAME}: {exc}") from exc
        if not slot[0].wait(timeout):
            with self._lock:
                self._waiting.pop(ident, None)
            raise self.ERROR(f"the {self.NAME} took too long")
        event = slot[1] or {}
        if event.get("event") != "done":
            raise self.ERROR(str(event.get("message", f"the {self.NAME} failed")))

    def stop(self):
        with self._lock:
            proc, self._proc = self._proc, None
            self._ready = False
            self._ready_flag.set()
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.write(b"quit\n")
                proc.stdin.flush()
                proc.wait(timeout=3)
            except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
                pass
            if proc.poll() is None:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            return True
        return False
