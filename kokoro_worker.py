"""kokoro_worker.py - Teto's natural speaking voice: Kokoro (82M, offline) writes the spoken sentence into a wave file.

Runs in its own environment (.venv_kokoro, created by setup_kokoro.py), never in the main one. It replaces the Windows
voice as the SOURCE of her speech: Kokoro speaks the words with natural rhythm and stress, then RVC (rvc_worker.py)
turns that into the Teto voice. Everything runs on the processor on this PC; no text leaves it.

It talks in lines, like rvc_worker.py: the lines that start with "@kokoro " carry JSON events, anything else printed by
the libraries is only a log.

  python kokoro_worker.py --prepare    load the model once and exit (checks the install and the model files)
  python kokoro_worker.py --selftest   speak a sentence, print the timings and (with --play) play it
  python kokoro_worker.py              serve: one JSON request per line on stdin,
                                       {"id": 1, "text": "Hello", "out": "a.wav", "voice": "af_heart", "speed": 1.0}
                                       (voice and speed are optional), the word "quit" ends it

Events: loading, ready {voices, seconds}, done {id, seconds, out}, error {id, message}, selftest {...}.

Honest limits: the sound can only be judged by ears, not by this program; Kokoro speaks English here (lang en-us), the
voice names come from voices-v1.0.bin; very long text is spoken piece by piece (sentences) with short pauses.
"""
import argparse
import array
import json
import math
import re
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PREFIX = "@kokoro "
DEFAULT_VOICE = "af_heart"
DEFAULT_SPEED = 1.0
MIN_SPEED, MAX_SPEED = 0.5, 2.0
LANGUAGE = "en-us"
MAX_PIECE = 220  # characters per piece: one call of the model should stay well under its phoneme limit
MAX_TEXT = 3000  # one request; the window already cuts a reply at 700 characters
PAUSE_SECONDS = 0.12  # silence between pieces
END_SILENCE_SECONDS = 0.25  # silence after the last piece, so the converter has a clean end to stop at
KEEP_TAIL_SECONDS = 0.3  # the fade after a piece's last clear vowel: the word dies away instead of being cut
MAX_FADE = 0.5
TAIL_SEARCH_SECONDS = 0.6  # how far back from the end to look for the last clear vowel
STEADY = 0.6  # a frame this steady (0..1, how well it repeats itself) is a clear vowel; a croak or breath is less
LOW_PITCH = 0.7  # ... and its pitch is at least this part of the vowels before it (a croak drops far lower)
SOFT = 0.25  # ... and its loudness at least this part of the loudest vowel near the end
SELFTEST_TEXT = "Hi! I'm Teto. This is my natural voice, speaking from your processor."
_VOICE_NAME = re.compile(r"^[a-z]{2}_[a-z0-9]{2,20}$")
_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+")
_FULL_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


class SynthError(Exception):
    """One request failed (the worker itself stays alive)."""


def emit(event, **fields):
    print(PREFIX + json.dumps({"event": event, **fields}), flush=True)


def split_text(text, limit=MAX_PIECE):
    """The text as pieces of at most `limit` characters, cut after sentence ends (else at a space, else hard)."""
    pieces, current = [], ""
    for sentence in _SENTENCE_END.split(" ".join(text.split())):
        while len(sentence) > limit:  # one endless sentence: cut at the last comma or space before the limit
            cut = max(sentence.rfind(", ", 0, limit), sentence.rfind(" ", 0, limit))
            cut = cut + 1 if cut > limit // 3 else limit
            if current:
                pieces.append(current)
                current = ""
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if not sentence:
            continue
        if current and len(current) + 1 + len(sentence) > limit:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return [piece for piece in pieces if re.search(r"\w", piece)]


def split_sentences(text, limit=MAX_PIECE):
    """One piece per sentence (a sentence longer than `limit` characters is cut like split_text does).

    Each piece is spoken, and has its soft ending cut, on its own."""
    pieces = []
    for sentence in _FULL_SENTENCE_END.split(" ".join(text.split())):
        pieces.extend(split_text(sentence, limit))
    return pieces


def clean_fade(value):
    """The end fade in seconds, 0 .. MAX_FADE (numbers only)."""
    value = KEEP_TAIL_SECONDS if value is None else value
    if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value):
        raise SynthError(f"not a fade length: {value!r}")
    return max(0.0, min(MAX_FADE, float(value)))


def clean_voice(value):
    """A voice name like "af_heart"; anything else is refused (it only ever picks a row of the voices file)."""
    value = DEFAULT_VOICE if value is None else value
    if not isinstance(value, str) or not _VOICE_NAME.match(value):
        raise SynthError(f"not a voice name: {value!r}")
    return value


def clean_speed(value):
    """A speed between MIN_SPEED and MAX_SPEED (numbers only)."""
    value = DEFAULT_SPEED if value is None else value
    if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value):
        raise SynthError(f"not a speed: {value!r}")
    return max(MIN_SPEED, min(MAX_SPEED, float(value)))


def to_pcm16(samples):
    """Float samples (-1..1; a list or a numpy array) as little-endian 16 bit wave data."""
    try:
        import numpy as np
    except ImportError:  # the main environment's tests may run without numpy
        np = None
    if np is not None:
        clipped = np.clip(np.asarray(samples, dtype="float32"), -1.0, 1.0)
        return (clipped * 32767).astype("<i2").tobytes()
    data = array.array("h", (int(max(-1.0, min(1.0, float(s))) * 32767) for s in samples))
    if sys.byteorder == "big":
        data.byteswap()
    return data.tobytes()


def frame_pitch(frame, rate):
    """(pitch in Hz, steadiness 0..1, loudness) of a short frame; the pitch is 0 when the frame is too quiet."""
    count = len(frame)
    energy = sum(v * v for v in frame)
    loudness = (energy / max(count, 1)) ** 0.5
    if loudness < 0.008 or count < 8:
        return 0.0, 0.0, loudness
    best, best_lag = 0.0, 0
    for lag in range(max(int(rate / 500), 2), min(int(rate / 60), count - 1) + 1):
        value = sum(frame[i] * frame[i + lag] for i in range(count - lag))
        if value > best:
            best, best_lag = value, lag
    return (rate / best_lag if best_lag else 0.0), best / energy, loudness


def trim_tail(samples, rate, keep=KEEP_TAIL_SECONDS, search=TAIL_SEARCH_SECONDS):
    """The samples without the soft end of a sentence: the breath and the croak after the last clear vowel.

    The converter (RVC) turns a breath into a squeak and a croak (Kokoro's low, rough voice on the last syllable)
    into a gurgle, so neither must reach it. Looks back from the end for the last frame that is steady, not much
    lower than the vowels before it and not much quieter; cuts `keep` seconds after it with a fade. If no clear
    vowel is found within `search` seconds, nothing is cut."""
    data = [float(v) for v in samples]
    step = max(1, round(rate / 8000))  # a cheap 8 kHz view is enough to see a pitch
    small, small_rate = data[::step], rate / step
    size = max(int(0.02 * small_rate), 8)
    frames = []  # (end in small samples, pitch, steadiness, loudness), from the end backwards
    for end in range(len(small), max(len(small) - int(search * small_rate), size - 1), -size):
        frames.append((end, *frame_pitch(small[end - size : end], small_rate)))
    steady = [f for f in frames if f[1] > 0 and f[2] > STEADY]
    if not steady:
        return data
    pitches = sorted(f[1] for f in steady)
    middle, loudest = pitches[len(pitches) // 2], max(f[3] for f in steady)
    last_clear = next((f[0] for f in frames
                       if f[1] >= middle * LOW_PITCH and f[2] > STEADY and f[3] >= loudest * SOFT), None)  # fmt: skip
    if last_clear is None or last_clear * step >= len(data) - step * 2:
        return data  # it ends on a clear vowel already
    data = data[: min(len(data), last_clear * step + int(keep * rate))]
    ramp = min(len(data), max(int(keep * rate), int(0.01 * rate)))
    for number in range(ramp):  # a soft (cosine) fade to silence over the last `ramp` samples
        data[len(data) - ramp + number] *= 0.5 * (1 + math.cos(math.pi * (number + 1) / ramp))
    return data


def write_wave(path, pieces, sample_rate, pause=PAUSE_SECONDS, end_silence=END_SILENCE_SECONDS):
    """Write the pieces (each a sequence of float samples) one after the other, with a short silence between."""
    silence = b"\x00\x00" * int(sample_rate * pause)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        for number, samples in enumerate(pieces):
            if number:
                handle.writeframes(silence)
            handle.writeframes(to_pcm16(samples))
        handle.writeframes(b"\x00\x00" * int(sample_rate * end_silence))


def wav_stats(path):
    """Length, loudest sample and average loudness (0..1) of a 16 bit wave file."""
    with wave.open(str(path), "rb") as handle:
        rate, frames, width = handle.getframerate(), handle.getnframes(), handle.getsampwidth()
        raw = handle.readframes(frames)
    if width != 2:
        return {"seconds": round(frames / rate, 2), "sample_rate": rate, "peak": None, "rms": None}
    samples = array.array("h")
    samples.frombytes(raw)
    if sys.byteorder == "big":
        samples.byteswap()
    peak = max((abs(s) for s in samples), default=0) / 32768
    rms = (sum(s * s for s in samples) / max(len(samples), 1)) ** 0.5 / 32768
    return {"seconds": round(frames / rate, 2), "sample_rate": rate, "peak": round(peak, 3), "rms": round(rms, 4)}


class Engine:
    """The loaded Kokoro model. speak(text, target, voice, speed) writes a wave file."""

    def __init__(self, kokoro):
        self.kokoro = kokoro  # a kokoro_onnx.Kokoro (or a stand-in with create() and get_voices())

    @classmethod
    def load(cls, model, voices):
        from kokoro_onnx import Kokoro

        return cls(Kokoro(str(model), str(voices)))

    def voices(self):
        getter = getattr(self.kokoro, "get_voices", None)
        try:
            return sorted(getter()) if getter else []
        except Exception:  # noqa: BLE001 - the list is only a help for error messages
            return []

    def synth(self, text, voice=DEFAULT_VOICE, speed=DEFAULT_SPEED, fade=KEEP_TAIL_SECONDS):
        """[(samples, sample_rate), ...], one per piece of the text."""
        known = self.voices()
        if known and voice not in known:
            shown = ", ".join(known[:12]) + (" ..." if len(known) > 12 else "")
            raise SynthError(f"no voice called {voice} in the voices file (some that exist: {shown})")
        pieces = []
        for piece in split_sentences(text):
            samples, rate = self.kokoro.create(piece, voice=voice, speed=speed, lang=LANGUAGE)
            pieces.append((trim_tail(samples, rate, keep=fade), rate))
        if not pieces:
            raise SynthError("nothing to say")
        return pieces

    def speak(self, text, target, voice=DEFAULT_VOICE, speed=DEFAULT_SPEED, fade=KEEP_TAIL_SECONDS):
        pieces = self.synth(text, voice, speed, fade)
        rate = pieces[0][1]
        write_wave(target, [samples for samples, _ in pieces], rate)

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
        voice, speed = clean_voice(request.get("voice")), clean_speed(request.get("speed"))
        engine.speak(text, target, voice, speed, clean_fade(request.get("fade")))
    except SynthError as exc:
        return "error", {"id": ident, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - whatever the model or the file system does, the worker stays alive
        return "error", {"id": ident, "message": f"{type(exc).__name__}: {exc}"}
    return "done", {"id": ident, "seconds": round(time.monotonic() - started, 2), "out": str(target)}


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


def play(path):
    import subprocess

    import speech

    subprocess.run(speech.play_command(path), capture_output=True, timeout=120, check=False)


def selftest(engine, *, play_sound, voice=DEFAULT_VOICE, speed=DEFAULT_SPEED, send=emit):
    work = Path(tempfile.mkdtemp(prefix="teto_kokoro_"))
    target = work / "kokoro.wav"
    timings = []
    for _ in range(2):  # the first run also warms the processor caches up
        started = time.monotonic()
        engine.speak(SELFTEST_TEXT, target, voice, speed)
        timings.append(round(time.monotonic() - started, 2))
    send("selftest", voice=voice, speed=speed, stats=wav_stats(target), first_seconds=timings[0],
         second_seconds=timings[1], folder=str(work))  # fmt: skip
    if play_sound:
        play(target)
    return 0


def parse(argv):
    parser = argparse.ArgumentParser(description="Teto's natural voice (Kokoro)")
    parser.add_argument("--model", default=str(ROOT / "voice_models" / "kokoro-v1.0.onnx"))
    parser.add_argument("--voices", default=str(ROOT / "voice_models" / "voices-v1.0.bin"))
    parser.add_argument("--voice", default=DEFAULT_VOICE, help="for --selftest: the voice name, like af_heart")
    parser.add_argument("--speed", type=float, default=DEFAULT_SPEED, help="for --selftest: 0.5 .. 2.0")
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--play", action="store_true", help="with --selftest: play the sentence")
    return parser.parse_args(argv)


def main(argv=None, *, load=Engine.load):
    args = parse(list(sys.argv[1:] if argv is None else argv))
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    for path in (args.model, args.voices):
        if not Path(path).is_file():
            emit("error", id=None, message=f"a model file is missing: {path} (run  python setup_kokoro.py  once)")
            return 2
    emit("loading")
    started = time.monotonic()
    try:
        engine = load(args.model, args.voices)
        engine.warm_up()
    except Exception as exc:  # noqa: BLE001 - reported, not a traceback wall
        emit("error", id=None, message=f"{type(exc).__name__}: {exc}")
        return 1
    voices = engine.voices()
    emit("ready", voices=len(voices), names=voices[:60], seconds=round(time.monotonic() - started, 2))
    if args.prepare:
        return 0
    try:
        if args.selftest:
            return selftest(engine, play_sound=args.play, voice=clean_voice(args.voice), speed=clean_speed(args.speed))
        return serve(engine, sys.stdin)
    except Exception as exc:  # noqa: BLE001
        emit("error", id=None, message=f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
