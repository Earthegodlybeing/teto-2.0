"""setup_voice.py - one-time setup of the voice venv (.venv_voice) for "hey Teto".

    python setup_voice.py            # any Python works; it builds the venv with Python 3.12 (or 3.11 / 3.13)
    python setup_voice.py --model small   # a bigger speech model (slower, understands better)

What it does, and nothing else:
  1. finds a Python 3.12 / 3.11 / 3.13 (the speech packages have no wheels for the newest Python yet)
  2. creates .venv_voice (git-ignored) and installs faster-whisper, sounddevice and numpy from PyPI into it
  3. downloads the speech model once (base is about 150 MB; it is stored in the Hugging Face cache)
  4. lists the microphones it can see
It never touches the main .venv. Safe to run again: it only repairs what is missing.
"""
import subprocess
import sys
from pathlib import Path

import voice_core

ROOT = Path(__file__).resolve().parent
PACKAGES = ("faster-whisper", "sounddevice", "numpy")
VERSIONS = ("3.12", "3.11", "3.13")


def find_python(run=subprocess.run):
    """Path of a usable Python 3.12 / 3.11 / 3.13 (through the Windows `py` launcher), else None."""
    for version in VERSIONS:
        try:
            done = run(["py", f"-{version}", "-c", "import sys; print(sys.executable)"],
                       capture_output=True, text=True, timeout=30)  # fmt: skip
        except (OSError, subprocess.SubprocessError):
            continue
        path = (done.stdout or "").strip()
        if done.returncode == 0 and path:
            return path
    return None


def step(text, command, run=subprocess.run):
    print(f"\n== {text}", flush=True)
    return run(command, cwd=ROOT).returncode == 0


def main(argv, *, run=subprocess.run, root=ROOT):
    model = argv[argv.index("--model") + 1] if "--model" in argv else "base"
    python = voice_core.voice_python(root)
    if not python.exists():
        base = find_python(run)
        if base is None:
            print("No Python 3.12 / 3.11 / 3.13 found. Install Python 3.12 from python.org, then run this again.")
            return 1
        if not step(f"creating .venv_voice with {base}", [base, "-m", "venv", str(root / ".venv_voice")], run):
            return 1
    if not step("installing the speech packages (a few minutes)",
                [str(python), "-m", "pip", "install", "--upgrade", *PACKAGES], run):  # fmt: skip
        print("pip failed: look at the lines above (no internet? the venv is kept, run this again).")
        return 1
    code = ("from faster_whisper import WhisperModel; import sounddevice, numpy; "
            f"WhisperModel({model!r}, device='cpu', compute_type='int8'); print('model ready')")  # fmt: skip
    if not step(f"downloading the '{model}' speech model (once)", [str(python), "-c", code], run):
        print("The model download failed: check the internet and run this again.")
        return 1
    step("microphones", [str(python), str(root / "voice_worker.py"), "--list-devices"], run)
    print("\nDone. In the window press Voice on the Chat page, then say: hey Teto")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
