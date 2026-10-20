"""rvc_client.py - the window's side of Teto's real voice: starts rvc_worker.py in .venv_rvc and asks it to
convert wave files (the Windows voice in, the Teto voice out).

Standard library only, because it lives in the main environment (the heavy parts stay in .venv_rvc).

  RvcClient(emit, ...)       emit("rvc", event) reports loading / ready / note / error / exit (what the window shows)
    .missing()               why it cannot start (not installed, no model), else None
    .start() / .stop()       the worker takes about half a minute to load, so start it early; stop ends it
    .ready                   True when a conversion can be asked for now
    .convert(src, dst)       blocks until the file is written; raises RvcError when it cannot (callers then keep the
                             plain voice, so Teto is never silent because of this)
"""
import codecs
import json
import os
import subprocess
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREFIX = "@rvc "
MAX_RESTARTS = 2  # a worker that keeps dying is left alone; the plain voice stays


class RvcError(Exception):
    """A conversion could not be done (not ready, failed, timed out, worker gone)."""


def decode(line):
    """The event dict of an "@rvc {json}" line, None for any other line."""
    line = line.strip()
    if not line.startswith(PREFIX):
        return None
    try:
        event = json.loads(line[len(PREFIX) :])
    except ValueError:
        return None
    return event if isinstance(event, dict) and "event" in event else None


def rvc_python(root=HERE):
    return Path(root) / ".venv_rvc" / "Scripts" / "python.exe"


class RvcClient:
    def __init__(self, emit, *, popen=subprocess.Popen, root=HERE, python=None, model=None, index=None,
                 device="auto", f0="rmvpe", pitch=0, index_rate=0.5, rms_mix_rate=0.25, protect=0.33,
                 steady_pitch=True, fix_squeaks=True, pitch_ceiling=0):  # fmt: skip
        self._emit = emit
        self._popen = popen
        self._root = Path(root)
        self._python = Path(python) if python else rvc_python(root)
        self._model = Path(model) if model else self._root / "voice_models" / "teto.pth"
        self._index = Path(index) if index else self._root / "voice_models" / "teto.index"
        self._args = ["--device", str(device), "--f0", str(f0), "--pitch", str(int(pitch)),
                      "--index-rate", str(float(index_rate)), "--rms-mix-rate", str(float(rms_mix_rate)),
                      "--protect", str(float(protect)), "--model", str(self._model),
                      "--index", str(self._index)]  # fmt: skip
        if not steady_pitch:
            self._args.append("--no-steady-pitch")
        if not fix_squeaks:
            self._args.append("--no-fix-squeaks")
        if pitch_ceiling:
            self._args += ["--pitch-ceiling", str(float(pitch_ceiling))]
        self._proc = None
        self._ready = False
        self._restarts = 0
        self._next_id = 0
        self._waiting = {}  # request id -> [threading.Event, event dict or None]
        self._lock = threading.Lock()

    def missing(self):
        """Why the real voice cannot start (not installed), else None."""
        if not self._python.exists():
            return "the real voice is not installed yet: run  python setup_rvc.py  once"
        if not (self._root / "rvc_worker.py").exists():
            return "rvc_worker.py is missing"
        if not self._model.exists():
            return f"the voice model is missing: {self._model}"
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
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONUNBUFFERED="1")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            try:
                proc = self._popen(
                    [str(self._python), "-u", str(self._root / "rvc_worker.py"), *self._args],
                    cwd=str(self._root), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, creationflags=flags,
                )  # fmt: skip
            except OSError as exc:
                return f"could not start the real voice: {exc}"
            self._proc = proc
            self._ready = False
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
                event = decode(line)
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
            waiting, self._waiting = list(self._waiting.values()), {}
        for slot in waiting:  # nobody keeps waiting for a worker that is gone
            slot[1] = {"event": "error", "message": "the real voice stopped"}
            slot[0].set()
        self._emit("rvc", {"event": "exit", "code": code, "tail": tail, "current": current})

    def _handle(self, proc, event):
        kind = event.get("event")
        if kind == "ready":
            with self._lock:
                if self._proc is proc:
                    self._ready = True
        if kind in ("done", "error") and event.get("id") is not None:
            with self._lock:
                slot = self._waiting.pop(event["id"], None)
            if slot is not None:
                slot[1] = event
                slot[0].set()
                return
        self._emit("rvc", event)

    def convert(self, source, target, timeout=60):
        """Write the Teto voice version of `source` to `target`. Raises RvcError (the caller keeps the plain voice)."""
        if not self.ready:
            with self._lock:
                alive = self._proc is not None and self._proc.poll() is None
                restart = not alive and self._restarts < MAX_RESTARTS
                if restart:
                    self._restarts += 1
            if restart:
                problem = self.start()  # the next sentence may find it ready
                if problem:
                    raise RvcError(problem)
            raise RvcError("the real voice is still loading" if alive or restart else "the real voice is not running")
        slot = [threading.Event(), None]
        with self._lock:
            proc = self._proc
            self._next_id += 1
            ident = self._next_id
            self._waiting[ident] = slot
        line = json.dumps({"id": ident, "in": str(source), "out": str(target)}) + "\n"
        try:
            proc.stdin.write(line.encode("utf-8"))
            proc.stdin.flush()
        except (OSError, ValueError, AttributeError) as exc:
            with self._lock:
                self._waiting.pop(ident, None)
            raise RvcError(f"could not ask the real voice: {exc}") from exc
        if not slot[0].wait(timeout):
            with self._lock:
                self._waiting.pop(ident, None)
            raise RvcError("the real voice took too long")
        event = slot[1] or {}
        if event.get("event") != "done":
            raise RvcError(str(event.get("message", "the conversion failed")))
        return event  # the worker's "done" event (seconds, pitch_fixed)

    def stop(self):
        with self._lock:
            proc, self._proc = self._proc, None
            self._ready = False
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
