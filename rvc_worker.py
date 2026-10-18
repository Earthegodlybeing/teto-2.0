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


class Engine:
    """The loaded Teto voice. convert(source, target) writes a wave file."""

    def __init__(self, model, index, *, device, f0="rmvpe", pitch=0, index_rate=0.5):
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
        self.sample_rate = self.rvc.vc.tgt_sr

    def convert(self, source, target):
        import numpy as np
        from scipy.io import wavfile

        rvc = self.rvc
        result = rvc.vc.vc_single(
            sid=0, input_audio_path=str(source), f0_up_key=rvc.f0up_key, f0_file="", f0_method=rvc.f0method,
            file_index=self.index, file_index2="", index_rate=rvc.index_rate, filter_radius=rvc.filter_radius,
            resample_sr=rvc.resample_sr, rms_mix_rate=rvc.rms_mix_rate, protect=rvc.protect,
        )  # fmt: skip
        if not isinstance(result, np.ndarray):  # on failure rvc_python hands back (traceback text, ...)
            text = result[0] if isinstance(result, tuple) and result else str(result)
            raise ConvertError(str(text).strip().splitlines()[-1] if str(text).strip() else "conversion failed")
        wavfile.write(str(target), rvc.vc.tgt_sr, result)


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
    return "done", {"id": ident, "seconds": round(time.monotonic() - started, 2), "out": str(target)}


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
                        index_rate=args.index_rate)  # fmt: skip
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
