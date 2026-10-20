"""chatterbox_client.py - the window's side of Teto's emotional speaking voice: starts chatterbox_worker.py in the
Chatterbox venv and asks it to write the spoken words into a wave file (Chatterbox speaks with emotion, RVC then makes
it Teto's voice). Built like kokoro_client.KokoroClient (same protocol), standard library only.

The graphics card decides: Chatterbox needs about 4 GB of it, and on Dawid's 8 GB card a loaded LM Studio model leaves
no room. So it only starts when that much is free (asked with nvidia-smi, a fraction of a second), never takes memory
from her brain (the window stops it before LM Studio loads a model, models.ModelManager.before_swap), gives its
memory back after some idle minutes, and starts again later when there is room. Whenever it cannot speak, the next
voice in speech.Speaker's list (Kokoro) does, so she is never silent because of this.

  ChatterboxClient(emit, ...)    emit("chatterbox", event): loading / ready / idle / error / exit
    .room_problem()              why it should not start now (not installed, no room), else None
    .start_if_room()             start it in the background when there is room, else the reason it did not
    .synthesize(text, dst)       like KokoroClient.synthesize; when it is not running it starts it (if there is
                                 room) and raises ChatterboxError at once, so this sentence is spoken by Kokoro
    .exaggeration / .cfg         sent with every request (emotion, pace), so changing them needs no restart
"""
import os
import subprocess
import threading
import time
from pathlib import Path

import kokoro_client
from kokoro_client import KokoroError, respell

HERE = Path(__file__).resolve().parent
PREFIX = "@chatterbox "
MIN_FREE_GB = 4.5
MAX_CRASHES = 2  # a worker that keeps failing (not: no room, idle) is left alone for this session
LOAD_WAIT = 1.0  # a sentence does not wait for loading: Kokoro speaks it, the next one gets the emotional voice


class ChatterboxError(KokoroError):
    """A sentence could not be spoken by the emotional voice (Kokoro speaks it)."""


def graphics_free_gb(run=subprocess.run):
    """Free memory of the first graphics card in GB (nvidia-smi), None when it cannot be asked."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        done = run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], capture_output=True,
                   text=True, timeout=5, creationflags=flags)  # fmt: skip
        return float(done.stdout.strip().splitlines()[0]) / 1024 if done.returncode == 0 else None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


class ChatterboxClient(kokoro_client.KokoroClient):
    KIND = "chatterbox"
    NAME = "emotional voice"
    LABEL = "emotional"
    WORKER = "chatterbox_worker.py"
    PREFIX = PREFIX
    ERROR = ChatterboxError

    def __init__(self, emit, *, popen=subprocess.Popen, root=HERE, python=None, reference=None, hf_home=None,
                 exaggeration=0.7, cfg=0.3, min_free_gb=MIN_FREE_GB, idle_minutes=10.0, device="auto",
                 say_as=None, free_memory=graphics_free_gb, load_wait=LOAD_WAIT):  # fmt: skip
        super().__init__(self._watch(emit), popen=popen, root=root, python=python, say_as=say_as,
                         load_wait=load_wait)  # fmt: skip
        self._python = Path(python) if python else Path(root) / ".venv_chatterbox" / "Scripts" / "python.exe"
        self._reference = Path(reference) if reference else self._root / "voice_models" / "emma_reference.wav"
        self._hf_home = Path(hf_home) if hf_home else None
        self.exaggeration = exaggeration
        self.cfg = cfg
        self.min_free_gb = min_free_gb
        self._free_memory = free_memory
        self._crashes = 0
        self._args = ["--reference", str(self._reference), "--device", str(device), "--min-free-gb",
                      str(float(min_free_gb)), "--idle-minutes", str(float(idle_minutes))]  # fmt: skip

    def _watch(self, emit):
        """emit, counting the worker's real failures (not: quit or idle = 0, no room = 4)."""

        def watched(kind, event):
            if event.get("event") == "exit" and event.get("current") and event.get("code") not in (0, 4):
                self._crashes += 1
            emit(kind, event)

        return watched

    def _env(self):
        env = super()._env()
        if self._hf_home is not None:
            env["HF_HOME"] = str(self._hf_home)
        env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")  # the model is on disk: nothing goes online
        return env

    def _request(self, ident, text, target):
        return {"id": ident, "text": respell(text, self.say_as), "out": str(target),
                "exaggeration": self.exaggeration, "cfg": self.cfg}  # fmt: skip

    def missing(self):
        """Why the emotional voice cannot start (not installed), else None."""
        if not self._python.exists():
            return f"the emotional voice is not installed (no {self._python})"
        if not (self._root / self.WORKER).exists():
            return f"{self.WORKER} is missing"
        if not self._reference.exists():
            return f"the reference voice clip is missing: {self._reference}"
        return None

    def room_problem(self):
        """Why it should not start now, else None."""
        problem = self.missing()
        if problem:
            return problem
        if self._crashes >= MAX_CRASHES:
            return f"it failed {self._crashes} times, so it stays off until the window restarts"
        free = self._free_memory()
        if free is None:
            return "the graphics card cannot be asked how much memory is free"
        if free < self.min_free_gb:
            return f"only {free:.1f} GB free on the graphics card (it needs {self.min_free_gb:g} GB)"
        return None

    def start_if_room(self):
        """Start it in the background when there is room; None when started (or running), else the reason."""
        if self.running():
            return None
        problem = self.room_problem()
        return problem or self.start()

    def _restart_allowed(self):
        return False  # synthesize() below starts it itself, and only when there is room

    def synthesize(self, text, target, timeout=180):
        if not self.running():
            problem = self.start_if_room()
            raise ChatterboxError(problem or "the emotional voice is loading (Kokoro speaks this one)")
        return super().synthesize(text, target, timeout)


def wait_until_ready(client, seconds):
    """True when the client is ready within `seconds` (used by tools, not by the window)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if client.ready:
            return True
        if not client.running():
            return False
        threading.Event().wait(0.25)
    return client.ready
