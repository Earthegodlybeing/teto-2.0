"""voice_worker.py - listens to the microphone and says what it heard when someone calls "hey Teto".

Runs in its OWN Python (the voice venv, built by setup_voice.py) because the speech packages
(faster-whisper, sounddevice) do not need to share the window's environment. The window starts it and reads
its "@voice {json}" lines (voice_core.encode); nothing here ever touches the desktop, the chat or a file.

    .venv_voice\\Scripts\\python.exe voice_worker.py                 # listen (the window does this)
    .venv_voice\\Scripts\\python.exe voice_worker.py --list-devices  # which microphones exist
    .venv_voice\\Scripts\\python.exe voice_worker.py --selftest      # 5 s: levels, and what it understood
    ... voice_worker.py --enroll data/voice_id.json --speaker-model M  # learn Dawid's voice (setup_voice_id.py does it)
    ... voice_worker.py --voice-id data/voice_id.json --speaker-model M  # only his voice wakes her (the window does it)

Events printed: loading, ready, thinking, wake, listening, command, timeout, ignored, answer, not_me, error.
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
    hear herself), "unmute" when she is done; "ask" while her "Allow Teto to ...?" box is open (a bare yes or no is
    listened for), "unask" when it closes; "notme" when Dawid pressed "Not my voice" (on_not_me() is called).
    The end of stdin means the window is gone: the worker ends too."""

    def __init__(self, on_not_me=None):
        self.muted = False
        self.closed = False
        self.asking = False
        self.on_not_me = on_not_me

    def watch(self, stream):
        for line in stream:
            word = line.strip().lower()
            if word == "mute":
                self.muted = True
            elif word == "unmute":
                self.muted = False
            elif word == "ask":
                self.asking = True
            elif word == "unask":
                self.asking = False
            elif word == "notme" and self.on_not_me is not None:
                self.on_not_me()
        self.closed = True


class Speaker:
    """Voice ID: his voice print, the voices marked "not me" (voice_core.needed_match) and the clips that just got
    through, so "Not my voice" can store the right ones. Thread-safe: the stdin thread calls not_me()."""

    RECENT_SECONDS = 120.0  # "Not my voice" covers the calls and commands accepted in the last two minutes
    RECENT_MAX = 4

    def __init__(self, embed, vector, minimum, others=(), path=None, clock=time.monotonic):
        self.embed, self.vector, self.minimum, self.path, self.clock = embed, vector, minimum, path, clock
        self.others = list(others)
        self._clip = None  # the voice description of the clip being checked now
        self._recent = []  # (time, description) of clips that got through
        self._lock = threading.Lock()

    def begin(self):
        """A new clip: nothing measured yet."""
        with self._lock:
            self._clip = None

    def match(self, pcm):
        """(how much the clip matches him, the match it needs)."""
        clip = self.embed(pcm)
        with self._lock:
            self._clip = clip
            needed, _closest = core.needed_match(clip, self.minimum, self.others)
        return core.cosine(clip, self.vector), needed

    def accepted(self):
        """The clip just measured got through (a call, a command or an answer)."""
        with self._lock:
            if self._clip is not None:
                self._recent = [*self._recent, (self.clock(), self._clip)][-self.RECENT_MAX:]
                self._clip = None

    def not_me(self):
        """Store the clips that got through lately as "not me". (stored now, kept in all). OSError/ValueError."""
        with self._lock:
            now = self.clock()
            clips = [clip for at, clip in self._recent if now - at <= self.RECENT_SECONDS]
            self._recent = []
        if not clips:
            return 0, len(self.others)
        if self.path is None:
            raise ValueError("no voice print file to store it in")
        profile = core.add_not_me(self.path, clips)
        with self._lock:
            self.others = profile["others"]
        return len(clips), len(self.others)


def run(blocks, transcribe, emit, *, flow, segmenter, clock=time.monotonic, deaf=DEAF, muted=lambda: False,
        asking=lambda: False, answer=None):
    """The listening loop. blocks yields (time, bytes) or (time, None) when nothing arrived for a moment;
    transcribe(bytes) -> text; emit(event_dict); muted() -> True while Teto talks (nothing is listened to then,
    and half a sentence from before is thrown away). asking() -> True while her question box is open: then the next
    sentence is only an answer, answer(bytes) -> True / False / None (voice ID checked); "hey Teto" is not listened for
    meanwhile. Ends when blocks ends."""
    deaf_from = deaf_until = 0.0
    was_muted = was_asking = False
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
        if answer is not None and asking() != was_asking:
            was_asking = not was_asking
            segmenter.reset()  # a "yes" said before the box opened (to someone else) is not the answer
            continue
        sentence = segmenter.feed(block)
        if sentence is None:
            continue
        if answer is not None and was_asking:
            emit({"event": "thinking"})
            said = answer(sentence)
            if said is not None:
                emit({"event": "answer", "yes": bool(said)})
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


def load_speaker(model_path, *, threads=1):
    """A function pcm bytes (16 kHz, 16-bit mono) -> the list of numbers that describe the voice (sherpa-onnx, CPU).
    Raises ImportError / ValueError when the package or the model is missing."""
    import numpy
    import sherpa_onnx

    model_path = Path(model_path)
    if not model_path.is_file():
        raise ValueError(f"the speaker model is missing ({model_path.name}): run setup_voice_id.py")
    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model_path), num_threads=threads, debug=False,
                                                         provider="cpu")  # fmt: skip
    if hasattr(config, "validate") and not config.validate():
        raise ValueError(f"the speaker model {model_path.name} was not accepted")
    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)

    def embed(pcm):
        audio = numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float32) / 32768.0
        stream = extractor.create_stream()
        stream.accept_waveform(sample_rate=RATE, waveform=audio)
        stream.input_finished()
        if not extractor.is_ready(stream):
            raise ValueError("the clip is too short to tell the voice")
        return [float(value) for value in extractor.compute(stream)]

    return embed


def enroll(blocks, embed, path, *, count=8, model="", say=None, segmenter=None, clock=time.monotonic, timeout=12.0,
           tries=3):  # fmt: skip
    """Learn Dawid's voice: ask for `count` short phrases, describe each one (embed) and save the voice print.
    blocks yields (time, bytes) or (time, None) like microphone_blocks. Returns the profile, None when it gave up."""
    say = say or (lambda text: print(text, flush=True))
    segmenter = segmenter or core.Segmenter(RATE)
    phrases = [core.ENROLL_PHRASES[i % len(core.ENROLL_PHRASES)] for i in range(count)]
    vectors = []
    say("Learning your voice. Speak like you usually talk to Teto, from where you usually sit.")
    say("Nothing is recorded to disk: only numbers that describe your voice are kept (data/voice_id.json).")
    stream = iter(blocks)
    for number, phrase in enumerate(phrases, 1):
        got = None
        for attempt in range(tries):
            say(f"\n[{number}/{count}] Say: \"{phrase}\"" + ("  (again, a little louder)" if attempt else ""))
            started = clock()
            got = None
            for stamp, block in stream:
                if block is not None:
                    got = segmenter.feed(block)
                if got is not None or stamp - started > timeout:
                    break
            if got is None:
                say("   I heard nothing.")
                continue
            seconds = len(got) / 2 / RATE
            try:
                vectors.append(embed(got))
            except ValueError as exc:
                say(f"   too short ({seconds:.1f} s): {exc}")
                got = None
                continue
            say(f"   got it ({seconds:.1f} s)")
            break
        if got is None:
            say(f"\nI could not hear phrase {number}. Is the right microphone chosen (Chat page)? Nothing was saved.")
            return None
    profile = core.save_profile(path, vectors, model=model)
    scores = ", ".join(f"{s:.2f}" for s in profile["self_scores"])
    say(f"\nSaved your voice print: {path}")
    say(f"How alike your samples are (1 = identical): {scores}")
    say(f"From now on a call needs a voice match of at least {profile['minimum']:.2f}.")
    say("Switch Voice on and say \"hey Teto\". logs/voice_gate.log shows the match of every call.")
    return profile


def load_transcriber(model_name, language, *, english_only=False, gate_log=None, speaker=None):
    """A function bytes -> text, backed by faster-whisper on the CPU (int8).

    A sentence that looks like a call for Teto, or that arrives while she waits for a command (transcribe.waiting()
    says so), must pass voice_core.gate. speaker = a Speaker (or the tuple (embed, his voice print, the match needed)):
    only his voice passes (voice ID). Without it, english_only (and language "en"): Vietnamese talk never wakes her.
    """
    if isinstance(speaker, tuple):
        speaker = Speaker(*speaker)
    import numpy
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device="cpu", compute_type="int8")

    def decode(audio, prompt):
        segments, _ = model.transcribe(
            audio, language=None if language == "auto" else language, beam_size=1, vad_filter=False,
            condition_on_previous_text=False, initial_prompt=prompt, temperature=0.0,
        )  # fmt: skip
        return list(segments)

    check_language = english_only and language == "en"

    def transcribe(pcm):
        if speaker is not None:
            speaker.begin()
        audio = numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float32) / 32768.0
        parts = decode(audio, PROMPT)
        text = " ".join(part.text.strip() for part in parts).strip()
        made_up = core.invented(text, len(audio) / RATE)
        if made_up:  # noise turned into words: never a call or a command (Dawid 2026-11-09)
            write_gate_log(gate_log, f"ignored (made up by the speech model): {made_up}")
            return ""
        if not check_language and speaker is None:
            return text
        letters = sum(len(part.text) for part in parts)
        logprob = sum(part.avg_logprob * len(part.text) for part in parts) / letters if letters else None

        def plain():  # the same clip with no "Hey Teto" hint in the prompt
            return " ".join(part.text.strip() for part in decode(audio, None)).strip()

        voice = None
        if speaker is not None:

            def voice():
                return speaker.match(pcm)

        kept, why, detail = core.gate(text, lambda: model.detect_language(audio)[2], logprob, waiting=transcribe.waiting(),
                                      seconds=len(audio) / RATE, confirm=plain, english_only=check_language,
                                      speaker=voice)  # fmt: skip
        if why:
            write_gate_log(gate_log, f"ignored ({why}): {detail}")
        elif kept and speaker is not None:
            speaker.accepted()
        if not why and kept and core.find_wake(kept, needs_hey=False) is not None:
            write_gate_log(gate_log, f"call heard: {kept!r} ({detail})")
        return kept

    def answer(pcm):
        """True / False when the clip is his voice saying a bare yes / no, else None. Needs voice ID."""
        if speaker is None:
            return None
        audio = numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float32) / 32768.0
        text = " ".join(part.text.strip() for part in decode(audio, None)).strip()
        if core.parse_answer(text) is None:
            return None  # not a yes or a no: nothing worth a line in the log
        speaker.begin()
        said, why, detail = core.answer_gate(text, lambda: speaker.match(pcm), seconds=len(audio) / RATE)
        if why:
            write_gate_log(gate_log, f"answer ignored ({why}): {detail}")
        else:
            speaker.accepted()
            write_gate_log(gate_log, f"answer {'yes' if said else 'no'} ({detail})")
        return said

    transcribe.waiting = lambda: False  # the loop below sets it: True while she waits for the command
    transcribe.answer = answer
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
    parser.add_argument("--speaker-model", default=None, help="the speaker model (.onnx) for voice ID")
    parser.add_argument("--voice-id", default=None, help="Dawid's voice print (data/voice_id.json): only his voice wakes her")
    parser.add_argument("--voice-min", type=float, default=0.0, help="the voice match a call needs (0: the voice print's own)")
    parser.add_argument("--answers", action="store_true",
                        help="while her question box is open, a bare yes / no in his voice answers it (needs voice ID)")
    parser.add_argument("--enroll", default=None, help="learn Dawid's voice and save the voice print to this file")
    parser.add_argument("--count", type=int, default=8, help="how many phrases --enroll asks for")
    args = parser.parse_args(argv)

    printing = threading.Lock()  # the stdin thread emits too ("Not my voice")

    def emit(event):
        with printing:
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
    if args.enroll:
        try:
            device = pick_device(sounddevice, args.device)
            embed = load_speaker(args.speaker_model or "")
        except (ImportError, ValueError) as exc:
            print(f"[error] {exc}", flush=True)
            return 1
        name = sounddevice.query_devices(device, "input")["name"]
        print(f"Microphone: {name}", flush=True)
        done = {"stop": False}
        blocks = microphone_blocks(sounddevice, device, stop=lambda: done["stop"])
        try:
            profile = enroll(blocks, embed, args.enroll, count=max(3, args.count), model=Path(args.speaker_model).name)
        finally:
            done["stop"] = True
        return 0 if profile else 1
    speaker = None
    if args.voice_id and args.speaker_model:
        profile = core.load_profile(args.voice_id)
        try:
            if profile is None:
                raise ValueError("no voice print yet (Jobs > Teach Teto your voice)")
            minimum = args.voice_min if args.voice_min > 0 else profile["minimum"]
            speaker = Speaker(load_speaker(args.speaker_model), profile["vector"], minimum, profile["others"],
                              args.voice_id)  # fmt: skip
            others = f"; {len(profile['others'])} voices marked \"not me\"" if profile["others"] else ""
            write_gate_log(args.gate_log, f"voice ID on: a call needs a voice match of {minimum:.2f}{others}")
        except (ImportError, ValueError, OSError, RuntimeError) as exc:
            write_gate_log(args.gate_log, f"voice ID off: {exc}")
    try:
        device = pick_device(sounddevice, args.device)
        emit({"event": "loading", "model": args.model})
        transcribe = load_transcriber(args.model, args.language, english_only=args.english_only, gate_log=args.gate_log,
                                      speaker=speaker)  # fmt: skip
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
    def not_me():
        if speaker is None:
            emit({"event": "not_me", "stored": 0, "kept": 0, "error": "voice ID is off"})
            return
        try:
            stored, kept = speaker.not_me()
        except (OSError, ValueError) as exc:
            emit({"event": "not_me", "stored": 0, "kept": 0, "error": str(exc)})
            return
        write_gate_log(args.gate_log, f"not me: {stored} clip(s) stored, {kept} voices marked \"not me\" in all")
        emit({"event": "not_me", "stored": stored, "kept": kept})

    control = Control(on_not_me=not_me)
    if args.control:
        threading.Thread(target=control.watch, args=(sys.stdin,), daemon=True).start()
    try:
        name = sounddevice.query_devices(device, "input")["name"]
        emit({"event": "ready", "model": args.model, "device": name, "voice_id": speaker is not None,
              "answers": bool(args.answers and speaker is not None)})
        blocks = microphone_blocks(sounddevice, device, stop=lambda: control.closed)
        answers = getattr(transcribe, "answer", None) if args.answers and speaker is not None else None
        run(blocks, transcribe, emit, flow=flow, segmenter=segmenter, muted=lambda: control.muted,
            asking=lambda: control.asking, answer=answers)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - e.g. no microphone, or Windows blocks it for desktop apps
        emit({"event": "error", "message": f"microphone problem: {exc}"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
