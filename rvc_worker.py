"""rvc_worker.py - Teto's real voice: turns a wave file spoken by the Windows voice into the Teto voice (RVC).

Runs in its own environment (.venv_rvc, Python 3.10, created by setup_rvc.py), never in the main one.
It talks in lines, like voice_worker.py: the lines that start with "@rvc " carry JSON events, anything else
printed by the libraries is only a log.

  python rvc_worker.py --prepare    load everything once (the first time this downloads the helper models
                                    hubert_base.pt, rmvpe.pt, rmvpe.onnx from huggingface.co/Daswer123/RVC_Base)
  python rvc_worker.py --selftest   speak a sentence with the Windows voice, convert it, print the timings and
                                    (with --play) play the plain voice and then the Teto voice
  python rvc_worker.py              serve: one JSON request per line on stdin, {"id": 1, "in": "a.wav", "out": "b.wav"},
                                    the word "quit" ends it

Events: loading, ready {device, version, sample_rate, seconds}, done {id, seconds}, error {id, message},
selftest {...}. When the graphics card has too little memory the worker starts itself again on the processor.

Honest limits: the sound can only be judged by ears, not by this program; the checkpoint is a pickle, so only
use models you trust (this one is Dawid's own teto.pth).
"""
import argparse
import array
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MIN_FREE_GB = 1.5  # the model, the helper model and the work space need about this much on the graphics card
DEFAULT_RMS_MIX = 0.25  # the library's own defaults, kept unless config.py says otherwise
DEFAULT_PROTECT = 0.33
PITCH_MIN_RUN = 4  # pitch frames (10 ms each): a shorter voiced blip is a breath or a click, not a vowel
PITCH_WINDOW = 25  # frames on each side for the local middle pitch (a quarter of a second)
PITCH_JUMP = 1.6  # more than this factor away from the local middle = a mistake of the pitch finder
F0_MIN, F0_MAX = 50, 1100  # the library's pitch range (for the coarse pitch it feeds the model)
# Squeak repair (fix_squeaks): the Teto model was trained on sung syllables, so on breaths and "s"/"h" sounds (no note
# at all in the spoken source) it sometimes whistles a high note. Such a frame is found by comparing the converted
# voice with the spoken source at the same moment.
SQUEAK_FLOOR = 450.0  # Hz: a squeak is above this
SQUEAK_TONAL = 0.55  # ... and steady like a whistle (autocorrelation 0..1)
SQUEAK_RATIO = 1.6  # ... and, where the source has a note, this much above that note (after the pitch shift)
SOURCE_VOICED = 0.5  # a source frame this steady has a note
SQUEAK_DIM = 0.1  # a squeak over a sung note is turned down to this; over a breath/consonant the source sound is used
CEILING_SOFTNESS = 0.3  # above the ceiling a note rises only this much (in log pitch): 500 Hz -> 413 with 380 Hz
SELFTEST_TEXT = "Hi! I'm Teto. This is my real voice, running on your graphics card."


class ConvertError(Exception):
    """One conversion failed (the worker itself stays alive)."""


def emit(event, **fields):
    print("@rvc " + json.dumps({"event": event, **fields}), flush=True)


def is_out_of_memory(exc):
    return "out of memory" in str(exc).lower()


def choose_device(wanted, free_bytes):
    """"auto" takes the graphics card when it has room, otherwise the processor."""
    wanted = (wanted or "auto").lower()
    if wanted == "cpu":
        return "cpu"
    if wanted.startswith("cuda"):
        return wanted if ":" in wanted else "cuda:0"
    if free_bytes is not None and free_bytes >= MIN_FREE_GB * 2**30:
        return "cuda:0"
    return "cpu"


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


def clean_pitch(values, *, min_run=PITCH_MIN_RUN, window=PITCH_WINDOW, jump=PITCH_JUMP):
    """The pitch track (Hz per frame, 0 = no pitch) without the pitch finder's mistakes -> (list, frames changed).

    Two kinds of mistakes make the squeaks and the gurgle: a breath or a croak at the end of a sentence gets a short
    blip of pitch (it loses the pitch: the converter then treats it as a breath), and a croaky or noisy frame jumps
    far up or down (it gets the local middle pitch instead)."""
    f0 = [float(v) if v > 0 else 0.0 for v in values]
    changed = 0
    start = None
    for number in range(len(f0) + 1):
        voiced = number < len(f0) and f0[number] > 0
        if voiced and start is None:
            start = number
        elif not voiced and start is not None:
            if number - start < min_run:
                f0[start:number] = [0.0] * (number - start)
                changed += number - start
            start = None
    result = list(f0)
    for number, value in enumerate(f0):
        if value <= 0:
            continue
        near = sorted(v for v in f0[max(0, number - window) : number + window + 1] if v > 0)
        middle = near[len(near) // 2]
        if value > middle * jump or value < middle / jump:
            result[number] = middle
            changed += 1
    return result, changed


def soft_ceiling(values, knee, softness=CEILING_SOFTNESS):
    """The pitch track (Hz, 0 = none) with notes above `knee` held softly below it -> (list, frames changed).

    Her model was trained on sung syllables in a limited range, so very high notes (an excited or loud line, after the
    pitch shift) glitch or sound out of breath. A note above the knee keeps rising, but only knee * (f / knee) ** softness
    (380 Hz knee: 500 -> 413, 700 -> 455), so the melody stays and the extremes go. 0 = off."""
    if not knee or knee <= 0:
        return [float(v) for v in values], 0
    out, changed = [], 0
    for value in values:
        value = float(value)
        if value > knee:
            value = knee * (value / knee) ** softness
            changed += 1
        out.append(value)
    return out, changed


def coarse_pitch(f0):
    """The library's coarse pitch (1..255 per frame, 1 = none) for a pitch track in Hz (same formula)."""
    low, high = (1127 * math.log(1 + f / 700) for f in (F0_MIN, F0_MAX))
    out = []
    for value in f0:
        mel = 1127 * math.log(1 + max(float(value), 0.0) / 700)
        if mel > 0:
            mel = (mel - low) * 254 / (high - low) + 1
        out.append(round(min(255.0, max(1.0, mel))))
    return out


def frame_pitches(samples, rate, hop=0.01, window=0.03):
    """(pitch in Hz, steadiness 0..1) per `hop` seconds of a mono float numpy array; pitch 0 = too quiet.

    Autocorrelation on an 8 kHz view (enough to see a pitch), frames of `window` seconds, 60..1000 Hz."""
    import numpy as np

    step = max(1, round(rate / 8000))
    small = np.asarray(samples, dtype=np.float64)[::step]
    small_rate = rate / step
    size, jump = int(window * small_rate), max(1, int(hop * small_rate))
    low, high = max(2, int(small_rate / 1000)), int(small_rate / 60)
    count = max(0, (len(small) - size) // jump + 1)
    pitch, steady = np.zeros(count), np.zeros(count)
    for number in range(count):
        frame = small[number * jump : number * jump + size]
        frame = frame - frame.mean()
        energy = float(frame @ frame)
        if energy <= 0 or (energy / size) ** 0.5 < 0.008:
            continue
        corr = np.correlate(frame, frame, "full")[size - 1 :]
        top = min(high, size - 1)
        if top <= low:
            continue
        lag = int(np.argmax(corr[low:top])) + low
        pitch[number], steady[number] = small_rate / lag, corr[lag] / energy
    return pitch, steady


def fix_squeaks(converted, rate, source, source_rate, shift, hop=0.01):
    """(samples, frames fixed): the converted voice without the model's whistles. Float numpy arrays, mono.

    A frame is a squeak when the converted voice has a steady pitch above SQUEAK_FLOOR there while the spoken source
    has no note at that moment (a breath, "s", "h") or one far lower (more than SQUEAK_RATIO above it after `shift`
    half tones). Over a breath or consonant the source sound itself is put back (loudness matched; nobody hears whose
    breath it is); over a note the squeak is turned down to SQUEAK_DIM. 10 ms soft edges, so nothing clicks."""
    import numpy as np

    out = np.asarray(converted, dtype=np.float64)
    src = np.asarray(source, dtype=np.float64)
    pitch, steady = frame_pitches(out, rate, hop)
    src_pitch, src_steady = frame_pitches(src, source_rate, hop)
    count = min(len(pitch), len(src_pitch))
    if count == 0:
        return out.astype(np.float32), 0
    pitch, steady, src_pitch, src_steady = pitch[:count], steady[:count], src_pitch[:count], src_steady[:count]
    has_note = (src_pitch > 0) & (src_steady > SOURCE_VOICED)
    expected = src_pitch * 2 ** (shift / 12)
    squeak = (pitch > SQUEAK_FLOOR) & (steady > SQUEAK_TONAL) & (~has_note | (pitch > SQUEAK_RATIO * expected))
    found = int(squeak.sum())
    if not found:
        return out.astype(np.float32), 0
    replace, dim = np.zeros(count), np.zeros(count)
    for number in np.flatnonzero(squeak):
        target = dim if has_note[number] else replace
        target[max(0, number - 1) : number + 2] = 1.0  # one frame of margin on each side
    size = max(1, int(hop * rate))
    ramp = max(1, int(0.01 * rate))

    def spread(mask):
        full = np.repeat(mask, size)
        full = np.concatenate([full, np.zeros(max(0, len(out) - len(full)))])[: len(out)]
        return np.clip(np.convolve(full, np.ones(ramp) / ramp, mode="same"), 0.0, 1.0)

    replace, dim = spread(replace), spread(dim)
    times = np.arange(len(out)) / rate
    back = np.interp(times, np.arange(len(src)) / source_rate, src)
    level = float(np.sqrt(np.mean(out**2))) / max(float(np.sqrt(np.mean(back**2))), 1e-6)
    out = out * (1 - replace) + back * level * replace
    out = out * (1 - dim * (1 - SQUEAK_DIM))
    return out.astype(np.float32), found


class Engine:
    """The loaded Teto voice. convert(source, target) writes a wave file."""

    def __init__(self, model, index, *, device, f0="rmvpe", pitch=0, index_rate=0.5, rms_mix_rate=DEFAULT_RMS_MIX,
                 protect=DEFAULT_PROTECT, steady_pitch=True, fix_squeaks=True, pitch_ceiling=0):  # fmt: skip
        import torch
        from rvc_python.infer import RVCInference

        self.device = device
        self.index = str(index) if index and Path(index).is_file() else ""
        checkpoint = torch.load(str(model), map_location="cpu")
        self.version = checkpoint.get("version", "v1")  # rvc_python trusts what it is told, not the file
        del checkpoint
        self.rvc = RVCInference(models_dir=str(ROOT / "voice_models"), device=device)
        self.rvc.load_model(str(model), version=self.version, index_path=self.index)
        self.rvc.set_params(f0method=f0, f0up_key=int(pitch), index_rate=float(index_rate))
        # convert() reads these two from the object: 0 = keep the loudness of the input (quiet tails stay quiet),
        # 1 = the converter's own loudness; protect < 0.5 keeps more of the spoken sound on breaths and consonants
        # (the library only blends below 0.5: 0.5 = OFF, 0.33 its default, lower = more)
        self.rvc.rms_mix_rate = float(rms_mix_rate)
        self.rvc.protect = float(protect)
        self.sample_rate = self.rvc.vc.tgt_sr
        self.pitch_fixed = 0  # frames clean_pitch changed in the last conversion
        self.repair_squeaks = fix_squeaks
        self.squeaks_fixed = 0  # frames fix_squeaks repaired in the last conversion
        self.pitch_ceiling = float(pitch_ceiling or 0)
        self.notes_held = 0  # frames soft_ceiling held down in the last conversion
        if steady_pitch or self.pitch_ceiling:
            self._steady_pitch(steady_pitch)

    def _steady_pitch(self, steady=True):
        """Run clean_pitch (when `steady`) and soft_ceiling (when a ceiling is set) on every pitch track the library
        finds (already shifted by the pitch setting), before the voice model uses it."""
        import numpy as np

        pipeline = self.rvc.vc.pipeline
        find = pipeline.get_f0

        def get_f0(*args, **kwargs):
            _, f0 = find(*args, **kwargs)
            cleaned, changed = clean_pitch(f0.tolist()) if steady else (f0.tolist(), 0)
            self.pitch_fixed += changed
            cleaned, held = soft_ceiling(cleaned, self.pitch_ceiling)
            self.notes_held += held
            return np.asarray(coarse_pitch(cleaned), dtype=np.int32), np.asarray(cleaned, dtype=f0.dtype)

        pipeline.get_f0 = get_f0

    def convert(self, source, target):
        import numpy as np
        from scipy.io import wavfile

        rvc = self.rvc
        self.pitch_fixed = 0
        self.notes_held = 0
        result = rvc.vc.vc_single(
            sid=0, input_audio_path=str(source), f0_up_key=rvc.f0up_key, f0_file="", f0_method=rvc.f0method,
            file_index=self.index, file_index2="", index_rate=rvc.index_rate, filter_radius=rvc.filter_radius,
            resample_sr=rvc.resample_sr, rms_mix_rate=rvc.rms_mix_rate, protect=rvc.protect,
        )  # fmt: skip
        if not isinstance(result, np.ndarray):  # on failure rvc_python hands back (traceback text, ...)
            text = result[0] if isinstance(result, tuple) and result else str(result)
            raise ConvertError(str(text).strip().splitlines()[-1] if str(text).strip() else "conversion failed")
        self.squeaks_fixed = 0
        if self.repair_squeaks:
            result = self._repair(source, result, rvc.vc.tgt_sr)
        wavfile.write(str(target), rvc.vc.tgt_sr, result)

    def _repair(self, source, result, rate):
        """`result` (16-bit samples) after fix_squeaks against the spoken `source` file."""
        import numpy as np
        from scipy.io import wavfile

        source_rate, raw = wavfile.read(str(source))
        spoken = np.asarray(raw, dtype=np.float64)
        if np.issubdtype(raw.dtype, np.integer):
            spoken = spoken / float(np.iinfo(raw.dtype).max + 1)
        if spoken.ndim > 1:
            spoken = spoken.mean(axis=1)
        fixed, self.squeaks_fixed = fix_squeaks(np.asarray(result, dtype=np.float64) / 32768.0, rate, spoken,
                                                source_rate, self.rvc.f0up_key)  # fmt: skip
        return (np.clip(fixed, -1.0, 1.0) * 32767).astype(np.int16)


def warm_up(engine):
    """Convert one second of a tone, so the first real sentence is not slow (the helper models load on first use)."""
    work = Path(tempfile.mkdtemp(prefix="teto_rvc_warm_"))
    tone = work / "tone.wav"
    samples = array.array("h", (int(8000 * math.sin(2 * math.pi * 220 * i / 16000)) for i in range(16000)))
    if sys.byteorder == "big":
        samples.byteswap()
    with wave.open(str(tone), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(samples.tobytes())
    try:
        engine.convert(tone, work / "out.wav")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def handle(engine, line):
    """One request line -> (reply event, fields). Raises nothing but the out-of-memory error."""
    try:
        request = json.loads(line)
        ident, source, target = request.get("id"), request["in"], request["out"]
    except (ValueError, KeyError, AttributeError, TypeError):
        return "error", {"id": None, "message": "a request is {\"id\": 1, \"in\": \"a.wav\", \"out\": \"b.wav\"}"}
    if not Path(source).is_file():
        return "error", {"id": ident, "message": f"no such file: {source}"}
    started = time.monotonic()
    try:
        engine.convert(source, target)
    except ConvertError as exc:
        return "error", {"id": ident, "message": str(exc)}
    except Exception as exc:  # one bad file must not end the worker
        if is_out_of_memory(exc):
            raise
        return "error", {"id": ident, "message": f"{type(exc).__name__}: {exc}"}
    return "done", {"id": ident, "seconds": round(time.monotonic() - started, 2), "out": str(target),
                    "pitch_fixed": getattr(engine, "pitch_fixed", 0),
                    "squeaks_fixed": getattr(engine, "squeaks_fixed", 0),
                    "notes_held": getattr(engine, "notes_held", 0)}  # fmt: skip


def serve(engine, lines, send=emit):
    """Answer request lines until "quit" or the end of input. Returns 0, or 3 when the memory ran out."""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.lower() == "quit":
            break
        try:
            event, fields = handle(engine, line)
        except Exception as exc:  # noqa: BLE001 - only the out-of-memory error gets here
            send("error", id=None, message=f"out of memory: {exc}")
            return 3
        send(event, **fields)
    return 0


def speak_to_file(text, path):
    import speech

    result = subprocess.run(speech.command(text, voice="Zira", wav=str(path)), capture_output=True, timeout=120, check=False)
    if result.returncode or not Path(path).is_file():
        tail = (result.stderr or result.stdout or b"").decode("utf-8", "replace").strip()
        raise ConvertError(f"the Windows voice could not write {path}: {tail or result.returncode}")


def play(path):
    import speech

    subprocess.run(speech.play_command(path), capture_output=True, timeout=120, check=False)


def selftest(engine, *, play_sound, send=emit):
    work = Path(tempfile.mkdtemp(prefix="teto_rvc_"))
    plain, teto = work / "plain.wav", work / "teto.wav"
    speak_to_file(SELFTEST_TEXT, plain)
    timings = []
    for _ in range(2):  # the first run also warms the graphics card up
        started = time.monotonic()
        engine.convert(plain, teto)
        timings.append(round(time.monotonic() - started, 2))
    send("selftest", device=engine.device, version=engine.version, plain=wav_stats(plain), teto=wav_stats(teto),
         first_seconds=timings[0], second_seconds=timings[1], folder=str(work))  # fmt: skip
    if play_sound:
        play(plain)
        time.sleep(0.5)
        play(teto)
    return 0


def parse(argv):
    parser = argparse.ArgumentParser(description="Teto's real voice (RVC)")
    parser.add_argument("--model", default=str(ROOT / "voice_models" / "teto.pth"))
    parser.add_argument("--index", default=str(ROOT / "voice_models" / "teto.index"))
    parser.add_argument("--device", default="auto", help="auto, cpu or cuda:0")
    parser.add_argument("--f0", default="rmvpe", help="pitch finder: rmvpe, harvest, crepe, pm")
    parser.add_argument("--pitch", type=int, default=0, help="half tones up (+) or down (-)")
    parser.add_argument("--index-rate", type=float, default=0.5)
    parser.add_argument("--rms-mix-rate", type=float, default=DEFAULT_RMS_MIX,
                        help="0 follows the loudness of the input, 1 the converter's own")
    parser.add_argument("--protect", type=float, default=DEFAULT_PROTECT,
                        help="0 .. 0.5: below 0.5 keeps more of the spoken breaths and consonants (0.5 = off)")
    parser.add_argument("--pitch-ceiling", type=float, default=0.0,
                        help="Hz: notes above it are softly held down (very high emotional notes glitch); 0 = off")
    parser.add_argument("--no-fix-squeaks", dest="fix_squeaks", action="store_false",
                        help="keep the model's whistles on breaths and consonants (see fix_squeaks)")
    parser.add_argument("--no-steady-pitch", dest="steady_pitch", action="store_false",
                        help="keep the pitch finder's raw track (octave jumps and blips at sentence ends included)")
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--play", action="store_true", help="with --selftest: play both voices")
    return parser.parse_args(argv)


def free_graphics_memory():
    import torch

    return torch.cuda.mem_get_info()[0] if torch.cuda.is_available() else None


def again_on_cpu(argv):
    rest = list(argv)
    if "--device" in rest:
        at = rest.index("--device")
        rest[at : at + 2] = ["--device", "cpu"]
    else:
        rest += ["--device", "cpu"]
    emit("note", message="the graphics card has no room, starting again on the processor")
    return subprocess.call([sys.executable, str(Path(__file__).resolve()), *rest])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parse(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if not Path(args.model).is_file():
        emit("error", id=None, message=f"the voice model is missing: {args.model}")
        return 2
    device = choose_device(args.device, free_graphics_memory())
    emit("loading", device=device)
    started = time.monotonic()
    try:
        engine = Engine(args.model, args.index, device=device, f0=args.f0, pitch=args.pitch,
                        index_rate=args.index_rate, rms_mix_rate=args.rms_mix_rate, protect=args.protect,
                        steady_pitch=args.steady_pitch, fix_squeaks=args.fix_squeaks,
                        pitch_ceiling=args.pitch_ceiling)  # fmt: skip
        warm_up(engine)
    except Exception as exc:  # noqa: BLE001 - reported, not a traceback wall
        if is_out_of_memory(exc) and device != "cpu":
            return again_on_cpu(argv)
        emit("error", id=None, message=f"{type(exc).__name__}: {exc}")
        return 1
    emit("ready", device=device, version=engine.version, sample_rate=engine.sample_rate,
         seconds=round(time.monotonic() - started, 2))  # fmt: skip
    if args.prepare:
        return 0
    try:
        if args.selftest:
            return selftest(engine, play_sound=args.play)
        code = serve(engine, sys.stdin)
    except Exception as exc:  # noqa: BLE001
        if is_out_of_memory(exc) and device != "cpu":
            return again_on_cpu(argv)
        emit("error", id=None, message=f"{type(exc).__name__}: {exc}")
        return 1
    return again_on_cpu(argv) if code == 3 and device != "cpu" else code


if __name__ == "__main__":
    sys.exit(main())
