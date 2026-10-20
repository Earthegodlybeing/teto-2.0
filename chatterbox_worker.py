"""chatterbox_worker.py - Teto's emotional speaking voice: Chatterbox (Resemble AI, MIT, 0.5B) writes the words.

Runs in its own environment, never in the main one: the Chatterbox venv (C:/dev/voice_training/chatterbox/venv,
Python 3.10, torch 2.6.0+cu124, chatterbox-tts 0.1.7; made on 2026-10-20 by logs/chatterbox_job.py with Dawid's yes).
Like Kokoro it is only the SOURCE of her speech: it copies the voice of a short reference clip (Kokoro's Emma) and
speaks with emotion ("exaggeration"), then RVC (rvc_worker.py) turns that into the Teto voice. Everything runs on
this PC; the model files sit in its own cache (HF_HOME) and the client asks for offline mode, so no text leaves it.

It talks in lines, like kokoro_worker.py: the lines that start with "@chatterbox " carry JSON events.

  python chatterbox_worker.py --reference emma.wav --prepare   load once and exit (checks the install)
  python chatterbox_worker.py --reference emma.wav             serve: one JSON request per line on stdin,
      {"id": 1, "text": "Hello", "out": "a.wav", "exaggeration": 0.7, "cfg": 0.3} (the last two optional),
      the word "quit" ends it; after --idle-minutes without a request it ends itself (the memory goes back)

Events: loading {device}, ready {device, seconds}, done {id, seconds, out}, error {id, message[, no_room]}, idle.
Exit codes: 0 quit or idle, 1 failed, 2 install or file missing, 4 no room on the graphics card.

Honest limits: measured on Dawid's PC (RTX 4060 8 GB): about 3.7 GB of graphics memory, about 1 s of work per 1 s of
speech on the graphics card and about 4 s per 1 s on the processor (too slow to talk with, so the processor is only
used when asked for with --device cpu). Next to a loaded LM Studio model there is no room: then it does not start
(code 4) and Kokoro speaks. Every file carries Resemble AI's inaudible watermark (Perth). Ears judge the sound.
"""
import argparse
import json
import math
import queue
import sys
import threading
import time
from pathlib import Path

import kokoro_worker as shared  # split_sentences, write_wave, wav_stats, SynthError (standard library only)

ROOT = Path(__file__).resolve().parent
PREFIX = "@chatterbox "
DEFAULT_EXAGGERATION = 0.7  # 0.5 = calm, 0.7 = lively (Dawid's pick, listen3 "2_lively"), 1.0 = very emotional
DEFAULT_CFG = 0.3  # lower = slower and more expressive
EXAGGERATION_RANGE = (0.25, 1.5)
CFG_RANGE = (0.0, 1.0)
MIN_FREE_GB = 4.5  # it peaked at 3.7 GB; the rest is room for RVC's work space
IDLE_MINUTES = 10.0
MAX_PIECE = 250  # characters per call of the model (one or two sentences)
MAX_TEXT = 3000
PAUSE_SECONDS = 0.25  # between sentences
END_SILENCE_SECONDS = 0.25


class SynthError(shared.SynthError):
    """One request failed (the worker itself stays alive)."""


def emit(event, **fields):
    print(PREFIX + json.dumps({"event": event, **fields}), flush=True)


def clean_number(value, default, low, high, what):
    """A number in low..high (None: the default); anything else is refused."""
    value = default if value is None else value
    if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value):
        raise SynthError(f"not a {what}: {value!r}")
    return max(low, min(high, float(value)))


def choose_device(requested, free_gb, min_free_gb=MIN_FREE_GB):
    """ "cuda", "cpu" or None (no room: do not start). Only an explicit "cpu" uses the processor (it is too slow)."""
    if requested == "cpu":
        return "cpu"
    if free_gb is not None and free_gb >= min_free_gb:
        return "cuda"
    return None


def free_graphics_gb():
    """Free graphics memory in GB, None without a usable graphics card."""
    try:
        import torch

        if not torch.cuda.is_available():
            return None
        return torch.cuda.mem_get_info()[0] / 1e9
    except Exception:  # noqa: BLE001 - no card, no driver: the caller treats it as no room
        return None


class Engine:
    """The loaded Chatterbox model with the reference voice prepared. speak(text, target, ...) writes a wave file."""

    def __init__(self, model):
        self.model = model  # a chatterbox.tts.ChatterboxTTS (or a stand-in with generate() and sr)

    @classmethod
    def load(cls, device, reference):
        from chatterbox.tts import ChatterboxTTS

        model = ChatterboxTTS.from_pretrained(device=device)
        model.prepare_conditionals(str(reference), exaggeration=DEFAULT_EXAGGERATION)  # the voice to copy, once
        return cls(model)

    def synth(self, text, exaggeration=DEFAULT_EXAGGERATION, cfg=DEFAULT_CFG):
        """[float samples, ...] (one per piece of the text), sample rate."""
        pieces = []
        for piece in shared.split_text(text, MAX_PIECE):
            wav = self.model.generate(piece, exaggeration=exaggeration, cfg_weight=cfg)
            samples = wav.squeeze().detach().cpu().numpy() if hasattr(wav, "detach") else wav
            pieces.append(samples)
        if not pieces:
            raise SynthError("nothing to say")
        return pieces, self.model.sr

    def speak(self, text, target, exaggeration=DEFAULT_EXAGGERATION, cfg=DEFAULT_CFG):
        pieces, rate = self.synth(text, exaggeration, cfg)
        shared.write_wave(target, pieces, rate, pause=PAUSE_SECONDS, end_silence=END_SILENCE_SECONDS)

    def warm_up(self):
        """One short sentence, so the first real one is not slow."""
        self.synth("Hi.")


def handle(engine, line):
    """One request line -> (reply event, fields). Raises nothing: one bad request must not end the worker."""
    try:
        request = json.loads(line)
        ident, text, target = request.get("id"), request["text"], request["out"]
    except (ValueError, KeyError, AttributeError, TypeError):
        return "error", {"id": None, "message": "a request is {\"id\": 1, \"text\": \"Hello\", \"out\": \"a.wav\"}"}
    started = time.monotonic()
    try:
        if not isinstance(text, str) or not text.strip():
            raise SynthError("there is no text to speak")
        if len(text) > MAX_TEXT:
            raise SynthError(f"the text is too long ({len(text)} characters, the most is {MAX_TEXT})")
        if not isinstance(target, str) or not Path(target).parent.is_dir():
            raise SynthError(f"cannot write there: {target}")
        exaggeration = clean_number(request.get("exaggeration"), DEFAULT_EXAGGERATION, *EXAGGERATION_RANGE, "emotion")
        cfg = clean_number(request.get("cfg"), DEFAULT_CFG, *CFG_RANGE, "pace value")
        engine.speak(text, target, exaggeration, cfg)
    except shared.SynthError as exc:
        return "error", {"id": ident, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - whatever the model or the file system does, the worker stays alive
        return "error", {"id": ident, "message": f"{type(exc).__name__}: {exc}"}
    return "done", {"id": ident, "seconds": round(time.monotonic() - started, 2), "out": str(target)}


def timed_lines(stream, idle_seconds):
    """The lines of `stream`; stops (after an "idle" event) when none came for `idle_seconds` (0: never)."""
    lines = queue.Queue()

    def pump():
        for line in stream:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()
    while True:
        try:
            line = lines.get(timeout=idle_seconds or None)
        except queue.Empty:
            emit("idle", minutes=round(idle_seconds / 60, 1))
            return
        if line is None:
            return
        yield line


def serve(engine, lines, send=emit):
    """Answer request lines until "quit" or the end of input. Returns 0."""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.lower() == "quit":
            break
        event, fields = handle(engine, line)
        send(event, **fields)
    return 0


def parse(argv):
    parser = argparse.ArgumentParser(description="Teto's emotional voice (Chatterbox)")
    parser.add_argument("--reference", default=str(ROOT / "voice_models" / "emma_reference.wav"),
                        help="a short clip (5-10 s) of the voice to copy")  # fmt: skip
    parser.add_argument("--device", default="auto", help="auto (graphics card if it has room, else nothing) or cpu")
    parser.add_argument("--min-free-gb", type=float, default=MIN_FREE_GB)
    parser.add_argument("--idle-minutes", type=float, default=IDLE_MINUTES, help="0: never end by itself")
    parser.add_argument("--prepare", action="store_true")
    return parser.parse_args(argv)


def main(argv=None, *, load=Engine.load, free=free_graphics_gb, stdin=None):
    args = parse(list(sys.argv[1:] if argv is None else argv))
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if not Path(args.reference).is_file():
        emit("error", id=None, message=f"the reference voice clip is missing: {args.reference}")
        return 2
    free_gb = free()
    device = choose_device(args.device, free_gb, args.min_free_gb)
    if device is None:
        have = "no usable graphics card" if free_gb is None else f"only {free_gb:.1f} GB free on the graphics card"
        emit("error", id=None, no_room=True, message=f"{have} (it needs {args.min_free_gb:g} GB)")
        return 4
    emit("loading", device=device)
    started = time.monotonic()
    try:
        engine = load(device, args.reference)
        engine.warm_up()
    except Exception as exc:  # noqa: BLE001 - reported, not a traceback wall
        emit("error", id=None, message=f"{type(exc).__name__}: {exc}")
        return 1
    emit("ready", device=device, seconds=round(time.monotonic() - started, 2))
    if args.prepare:
        return 0
    try:
        return serve(engine, timed_lines(stdin or sys.stdin, args.idle_minutes * 60))
    except Exception as exc:  # noqa: BLE001
        emit("error", id=None, message=f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
