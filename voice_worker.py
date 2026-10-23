"""voice_worker.py - listens to the microphone and says what it heard when someone calls "hey Teto".

Runs in its OWN Python (the voice venv, built by setup_voice.py) because the speech packages
(faster-whisper, sounddevice) do not need to share the window's environment. The window starts it and reads
its "@voice {json}" lines (voice_core.encode); nothing here ever touches the desktop, the chat or a file.

    .venv_voice\\Scripts\\python.exe voice_worker.py                 # listen (the window does this)
    .venv_voice\\Scripts\\python.exe voice_worker.py --list-devices  # which microphones exist
    .venv_voice\\Scripts\\python.exe voice_worker.py --selftest      # 5 s: levels, and what it understood

Events printed: loading, ready, thinking, wake, listening, command, timeout, ignored, error.
Privacy: the sound stays on this PC (the model runs locally on the CPU, so the GPU stays free for the chat
models), only the recognised COMMAND goes to the window, speech that was not meant for Teto is dropped.
"""
import argparse
import array
import json
import queue
import sys
import threading
import time
from pathlib import Path

import voice_core as core

MODEL = "base"  # "tiny" is faster and worse, "small" is slower and better; the first run downloads it
LANGUAGE = "en"
DEAF = 0.9  # seconds after "hey Teto" in which the microphone is ignored (the answering chime must not be heard)
ECHO_TAIL = 0.5  # seconds the microphone stays ignored after the window says Teto stopped talking (room echo)
PROMPT = "Hey Teto. Hey Teto, open notepad. Teto, search YouTube for lo-fi. Stop."  # spells her name for the model
RATE = 16000
BLOCK = 1024  # samples per block: 64 ms


class Control:
    """What the window tells the worker over stdin (one word per line): "mute" while Teto talks (so she does not
    hear herself), "unmute" when she is done. The end of stdin means the window is gone: the worker ends too."""

    def __init__(self):
        self.muted = False
        self.closed = False

    def watch(self, stream):
        for line in stream:
            word = line.strip().lower()
            if word == "mute":
                self.muted = True
            elif word == "unmute":
                self.muted = False
        self.closed = True


def run(blocks, transcribe, emit, *, flow, segmenter, clock=time.monotonic, deaf=DEAF, muted=lambda: False):
    """The listening loop. blocks yields (time, bytes) or (time, None) when nothing arrived for a moment;
    transcribe(bytes) -> text; emit(event_dict); muted() -> True while Teto talks (nothing is listened to then,
    and half a sentence from before is thrown away). Ends when blocks ends."""
    deaf_from = deaf_until = 0.0
    was_muted = False
    for stamp, block in blocks:
        for event in flow.tick(stamp):
            emit(event)
        if muted():
            if not was_muted:
                segmenter.reset()
                was_muted = True
            continue
        if was_muted:  # she just stopped talking: a short moment of echo is not listened to either
            was_muted = False
            segmenter.reset()
            deaf_from, deaf_until = stamp, stamp + ECHO_TAIL
        if block is None or deaf_from <= stamp < deaf_until:
            continue
        sentence = segmenter.feed(block)
        if sentence is None:
            continue
        emit({"event": "thinking"})
        text = transcribe(sentence)
        for event in flow.hear(text, now=clock()):
            emit(event)
            if event["event"] == "wake":  # the window now plays its sound: do not listen to it
                deaf_from = clock()
                deaf_until = deaf_from + deaf


def microphone_blocks(sounddevice, device, stop=lambda: False):
    """Yield (time, bytes) blocks from the microphone until stop() says so."""
    pending = queue.Queue()

    def callback(indata, frames, info, status):
        pending.put((time.monotonic(), bytes(indata)))

    with sounddevice.RawInputStream(
        samplerate=RATE, blocksize=BLOCK, channels=1, dtype="int16", device=device, callback=callback
    ):
        while not stop():
            try:
                yield pending.get(timeout=0.5)
            except queue.Empty:
                yield time.monotonic(), None


GATE_LOG_LIMIT = 200_000  # bytes: the gate log starts again when it gets bigger


def write_gate_log(path, line, *, now=time.strftime):
    """One line in the gate log (never speech text of sentences that were dropped). Never raises."""
    if path is None:
        return
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > GATE_LOG_LIMIT:
            path.unlink()
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{now('%Y-%m-%d %H:%M:%S')} {line}\n")
    except OSError:
        pass


def load_transcriber(model_name, language, *, english_only=False, gate_log=None):
    """A function bytes -> text, backed by faster-whisper on the CPU (int8).

    With english_only (and language "en") a sentence that looks like a call for Teto, or that arrives while she waits
    for a command (transcribe.waiting() says so), must also pass voice_core.gate: Vietnamese talk never wakes her.
    """
    import numpy
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device="cpu", compute_type="int8")

    def decode(audio, prompt):
        segments, _ = model.transcribe(
            audio, language=None if language == "auto" else language, beam_size=1, vad_filter=False,
            condition_on_previous_text=False, initial_prompt=prompt, temperature=0.0,
        )  # fmt: skip
        return list(segments)

    def transcribe(pcm):
        audio = numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float32) / 32768.0
        parts = decode(audio, PROMPT)
        text = " ".join(part.text.strip() for part in parts).strip()
        if not (english_only and language == "en"):
            return text
        letters = sum(len(part.text) for part in parts)
        logprob = sum(part.avg_logprob * len(part.text) for part in parts) / letters if letters else None

        def plain():  # the same clip with no "Hey Teto" hint in the prompt
            return " ".join(part.text.strip() for part in decode(audio, None)).strip()

        kept, why, detail = core.gate(text, lambda: model.detect_language(audio)[2], logprob, waiting=transcribe.waiting(),
                                      seconds=len(audio) / RATE, confirm=plain)  # fmt: skip
        if why:
            write_gate_log(gate_log, f"ignored ({why}): {detail}")
        elif kept and core.find_wake(kept, needs_hey=False) is not None:
            write_gate_log(gate_log, f"call heard: {kept!r} ({detail})")
        return kept

    transcribe.waiting = lambda: False  # the loop below sets it: True while she waits for the command
    return transcribe


def pick_device(sounddevice, wanted):
    """None (the default microphone), an index, or the first input device whose name contains `wanted`."""
    if wanted is None:
        return None
    if wanted.isdigit():
        return int(wanted)
    for index, info in enumerate(sounddevice.query_devices()):
        if info["max_input_channels"] > 0 and wanted.lower() in info["name"].lower():
            return index
    raise ValueError(f"no microphone with '{wanted}' in its name (is it plugged in? --list-devices shows them)")


def selftest(sounddevice, device, transcribe, seconds=5.0):
    """Record a few seconds, print the loudness and what the speech model understood."""
    print(f"Say something for {seconds:.0f} seconds (for example: Hey Teto, open notepad)...", flush=True)
    segmenter = core.Segmenter()
    chunks, peak, started = [], 0.0, time.monotonic()
    for stamp, block in microphone_blocks(sounddevice, device, stop=lambda: time.monotonic() - started > seconds):
        if block is None:
            continue
        chunks.append(block)
        samples = array.array("h")
        samples.frombytes(block)
        peak = max(peak, core.rms(samples))
        segmenter.feed(block)
    print(f"loudest block: {peak:.0f} (silence is usually below 100, speech 1000 or more)", flush=True)
    print(f"room level learned: {segmenter.noise:.0f}, a sentence starts above {segmenter.threshold:.0f}", flush=True)
    text = transcribe(b"".join(chunks)) if chunks else ""
    print(f"the model understood: {text!r}", flush=True)
    print(f"as a call for Teto: {core.find_wake(text)}", flush=True)


def _main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--language", default=LANGUAGE, help='"en", "pl", ... or "auto"')
    parser.add_argument("--device", default=None, help="microphone: index or part of its name")
    parser.add_argument("--wait", type=float, default=core.WAIT, help="seconds a lone 'hey Teto' waits for the command")
    parser.add_argument("--level", type=float, default=350.0, help="quietest sound that can start a sentence")
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--list-microphones", action="store_true",
                        help="one JSON line per microphone: index, name, sound system (the window's picker)")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--no-hey", action="store_true", help='accept just "Teto, ..." without "hey"')
    parser.add_argument("--english-only", action="store_true",
                        help="a sentence that sounds like Vietnamese can never wake her or become a command")
    parser.add_argument("--gate-log", default=None, help="file for one line per call that was heard or dropped (no speech text of dropped ones)")
    parser.add_argument("--control", action="store_true", help="read mute/unmute lines from stdin (the window does)")
    args = parser.parse_args(argv)

    def emit(event):
        print(core.encode(event), flush=True)

    try:
        import sounddevice
    except ImportError:
        emit({"event": "error", "message": "sounddevice is not installed in the voice venv: run setup_voice.py"})
        return 1
    if args.list_microphones:
        apis = sounddevice.query_hostapis()
        for index, info in enumerate(sounddevice.query_devices()):
            if info["max_input_channels"] > 0:
                api = apis[info["hostapi"]]["name"] if 0 <= info["hostapi"] < len(apis) else ""
                print(json.dumps({"index": index, "name": info["name"], "api": api}), flush=True)
        return 0
    if args.list_devices:
        for index, info in enumerate(sounddevice.query_devices()):
            if info["max_input_channels"] > 0:
                print(f"{index}: {info['name']}")
        return 0
    try:
        device = pick_device(sounddevice, args.device)
        emit({"event": "loading", "model": args.model})
        transcribe = load_transcriber(args.model, args.language, english_only=args.english_only, gate_log=args.gate_log)
    except ImportError as exc:
        emit({"event": "error", "message": f"a speech package is missing in the voice venv ({exc}): run setup_voice.py"})
        return 1
    except ValueError as exc:
        emit({"event": "error", "message": str(exc)})
        return 1
    except Exception as exc:  # noqa: BLE001 - say what failed, the window shows it
        emit({"event": "error", "message": f"could not load the speech model: {exc}"})
        return 1
    if args.selftest:
        selftest(sounddevice, device, transcribe)
        return 0
    flow = core.WakeFlow(wait=args.wait, needs_hey=not args.no_hey)
    if hasattr(transcribe, "waiting"):
        transcribe.waiting = lambda: flow.waiting
    segmenter = core.Segmenter(RATE, min_level=args.level)
    control = Control()
    if args.control:
        threading.Thread(target=control.watch, args=(sys.stdin,), daemon=True).start()
    try:
        name = sounddevice.query_devices(device, "input")["name"]
        emit({"event": "ready", "model": args.model, "device": name})
        blocks = microphone_blocks(sounddevice, device, stop=lambda: control.closed)
        run(blocks, transcribe, emit, flow=flow, segmenter=segmenter, muted=lambda: control.muted)
    except Exception as exc:  # noqa: BLE001 - e.g. no microphone, or Windows blocks it for desktop apps
        emit({"event": "error", "message": f"microphone problem: {exc}"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
