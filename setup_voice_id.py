"""setup_voice_id.py - teach Teto Dawid's voice, so only HIS voice wakes her (Dawid 2026-10-24: "only my voice wakes her";
the English-only guess could not tell his accented English from his family's Vietnamese).

    python setup_voice_id.py              # install what is missing, then 8 short phrases into the microphone
    python setup_voice_id.py --count 12   # more phrases: a steadier voice print
    python setup_voice_id.py --install    # only install the package and the model, no recording

Also on the Jobs page: Voice > "Teach Teto your voice". What it does, and nothing else:
  1. installs sherpa-onnx (SHERPA, about 2 MB) into the voice venv (.venv_voice), only if it is missing
  2. downloads the speaker model once (MODEL_URL, about 26 MB) to voice_models/speaker/ (git-ignored)
  3. runs voice_worker.py --enroll: you say each phrase it shows, it keeps only NUMBERS that describe your voice in
     data/voice_id.json (git-ignored, never sound). Delete that file and she forgets your voice.
Run it again any time (another room, another microphone): the new voice print replaces the old one.
"""
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import config
import settings
import voice_core

ROOT = Path(__file__).resolve().parent
SHERPA = "sherpa-onnx==2.0.0"  # checked on Dawid's PC 2026-10-24: a cp312 win_amd64 wheel exists
MODEL_NAME = "wespeaker_en_voxceleb_resnet34.onnx"
MODEL_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/" + MODEL_NAME
MODEL_BYTES = 26_534_365  # what GitHub said on 2026-10-24
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def say(text):
    print(text, flush=True)


def model_path(root=ROOT):
    return Path(root) / config.VOICE_ID_MODEL


def has_sherpa(python, run=subprocess.run):
    done = run([str(python), "-c", "import sherpa_onnx"], capture_output=True, text=True, creationflags=NO_WINDOW)
    return done.returncode == 0


def install_sherpa(python, run=subprocess.run):
    say(f"Installing {SHERPA} into the voice venv (once)...")
    done = run([str(python), "-m", "pip", "install", SHERPA], capture_output=True, text=True, creationflags=NO_WINDOW)
    if done.returncode != 0:
        say("[error] pip failed:\n" + "\n".join((done.stdout + done.stderr).strip().splitlines()[-6:]))
        return False
    return True


def download(url, target, *, opener=urllib.request.urlopen, expected=None, chunk=1 << 20):
    """Fetch the model to a .part file, check its size, then put it in place. True when it is there."""
    expected = expected or MODEL_BYTES
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    say(f"Downloading the speaker model (about {expected / 1e6:.0f} MB, once) from {url}")
    got, shown = 0, -1
    with opener(url, timeout=60) as answer, part.open("wb") as handle:
        while True:
            data = answer.read(chunk)
            if not data:
                break
            handle.write(data)
            got += len(data)
            tenth = got * 10 // max(1, expected)
            if tenth != shown and tenth <= 10:
                shown = tenth
                say(f"   {got / 1e6:.0f} MB")
    if got < expected * 0.9:
        part.unlink(missing_ok=True)
        say(f"[error] the download stopped early ({got} of about {expected} bytes): run this again")
        return False
    part.replace(target)
    return True


def main(argv, *, run=subprocess.run, root=ROOT, opener=urllib.request.urlopen):
    root = Path(root)
    python = voice_core.voice_python(root)
    if not python.exists():
        say("[error] the voice add-on is not installed yet: run  python setup_voice.py  first")
        return 1
    if not has_sherpa(python, run) and not install_sherpa(python, run):
        return 1
    model = model_path(root)
    if not model.is_file():
        try:
            if not download(MODEL_URL, model, opener=opener):
                return 1
        except OSError as exc:
            say(f"[error] could not download the speaker model: {exc}")
            return 1
    say(f"Speaker model: {model}")
    if "--install" in argv:
        say("Installed. Run this again without --install to teach her your voice.")
        return 0
    count = int(argv[argv.index("--count") + 1]) if "--count" in argv else 8
    command = [str(python), "-u", str(root / "voice_worker.py"), "--enroll", str(root / config.VOICE_ID_PROFILE),
               "--speaker-model", str(model), "--count", str(max(3, min(15, count)))]  # fmt: skip
    if config.VOICE_DEVICE is not None:
        command += ["--device", str(config.VOICE_DEVICE)]
    say("\nGet ready: the first phrase comes in 3 seconds. Speak each one when it shows up, then wait.")
    time.sleep(3)
    process = subprocess.Popen(command, cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace", creationflags=NO_WINDOW)  # fmt: skip
    for line in process.stdout:
        say(line.rstrip())
    return process.wait()


if __name__ == "__main__":
    for note in settings.Store().use_saved():  # the window's Settings page: the microphone you chose
        print(f"(settings: {note})")
    sys.exit(main(sys.argv[1:]))
