"""setup_kokoro.py - one-time setup of Teto's natural speaking voice (Kokoro) in its own venv (.venv_kokoro).

    python setup_kokoro.py

What it does, and nothing else:
  1. finds a Python between 3.10 and 3.13 through the Windows `py` launcher (kokoro-onnx does not support 3.14; the
     per-user Python 3.10 that setup_rvc.py installed is fine). It installs no Python itself
  2. creates .venv_kokoro (git-ignored) and installs from PyPI: kokoro-onnx (it brings onnxruntime, numpy, the espeak-ng
     loader and phonemizer; about 150 MB, no graphics card, no compiler, no administrator rights)
  3. downloads the two model files into voice_models/ (git-ignored) from the project's GitHub release, over https:
        kokoro-v1.0.onnx   about 310 MB   https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/
        voices-v1.0.bin    about  27 MB   (the same folder)
     each goes to a .part file first and is renamed only when it has the plausible size, so a cut download is never used
  4. loads the model once (kokoro_worker.py --prepare) to prove that everything works
Everything it prints is also written to logs/setup_kokoro.log. It never touches .venv, .venv_voice or .venv_rvc.
Safe to run again: it only repairs what is missing.
"""
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ".venv_kokoro"
VERSIONS = ("3.10", "3.11", "3.12", "3.13")  # what kokoro-onnx supports (not 3.14), the known-good one first
LOG = ROOT / "logs" / "setup_kokoro.log"
BASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
# (file name, smallest size that can be the real file, about this big when the download is complete)
MODEL_FILES = (
    ("kokoro-v1.0.onnx", 300_000_000, 325_532_387),
    ("voices-v1.0.bin", 20_000_000, 28_214_398),
)
PACKAGES = ("kokoro-onnx",)


def kokoro_python(root=ROOT):
    """The python of the Kokoro venv (.venv_kokoro), whether or not it exists yet."""
    return Path(root) / VENV / "Scripts" / "python.exe"


def find_python(run=subprocess.run):
    """Path of a supported Python (through the Windows `py` launcher), else None."""
    for version in VERSIONS:
        try:
            done = run(["py", f"-{version}", "-c", "import sys; print(sys.executable)"],
                       capture_output=True, text=True, timeout=30)  # fmt: skip
        except (OSError, subprocess.SubprocessError):
            return None  # no launcher at all
        path = (done.stdout or "").strip()
        if done.returncode == 0 and path:
            return path
    return None


def tee_run(command, cwd=None):
    """Run a command, show its output as it comes and keep a copy in logs/setup_kokoro.log."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8", errors="replace") as log:
        log.write(f"\n$ {' '.join(map(str, command))}\n")
        proc = subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")  # fmt: skip
        for line in proc.stdout:
            print(line, end="", flush=True)
            log.write(line)
        proc.wait()
        log.write(f"[exit code {proc.returncode}]\n")
    return subprocess.CompletedProcess(command, proc.returncode)


def step(text, command, run, cwd=ROOT):
    print(f"\n== {text}", flush=True)
    return run(command, cwd=cwd).returncode == 0


def have_file(path, smallest):
    path = Path(path)
    return path.is_file() and path.stat().st_size >= smallest


def download(url, target, smallest, opener=urllib.request.urlopen):
    """Download `url` (https only) to `target` through a .part file. True when the finished file has a plausible size."""
    if not url.startswith("https://"):
        print(f"Refusing a download that is not https: {url}")
        return False
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    print(f"\n== downloading {url}", flush=True)
    try:
        with opener(url, timeout=60) as response, open(part, "wb") as handle:
            total = int(response.headers.get("Content-Length") or 0)
            done, shown = 0, -1
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                percent = done * 100 // total if total else -1
                if percent // 10 != shown // 10:
                    shown = percent
                    print(f"   {done / 1e6:.0f} MB" + (f" ({percent} %)" if total else ""), flush=True)
    except OSError as exc:
        print(f"The download failed ({exc}). Check the internet and run this again.")
        part.unlink(missing_ok=True)
        return False
    if part.stat().st_size < smallest:
        print(f"The downloaded file is only {part.stat().st_size} bytes, too small to be the model; it was not kept.")
        part.unlink(missing_ok=True)
        return False
    os.replace(part, target)
    return True


def main(argv, *, run=tee_run, probe=subprocess.run, root=ROOT, fetch=download):
    root = Path(root)
    python = kokoro_python(root)
    if not python.exists():
        base = find_python(probe)
        if base is None:
            print("No Python 3.10 - 3.13 found. Run  python setup_rvc.py  first (it installs Python 3.10 for your "
                  "user), or install Python 3.12 from python.org, then run this again.")
            return 1
        if not step(f"creating {VENV} with {base}", [base, "-m", "venv", str(root / VENV)], run, cwd=root):
            return 1
    if not step("kokoro-onnx (the natural voice, about 150 MB)",
                [str(python), "-m", "pip", "install", "--upgrade", *PACKAGES], run, cwd=root):
        print("kokoro-onnx failed: the log is in logs/setup_kokoro.log - send it to Claude.")
        return 1
    for name, smallest, _ in MODEL_FILES:
        target = root / "voice_models" / name
        if have_file(target, smallest):
            print(f"\n== {name} is already there")
        elif not fetch(BASE_URL + name, target, smallest):
            return 1
    check = [str(python), "-u", str(root / "kokoro_worker.py"), "--prepare"]
    if not step("loading the model once (checks the install and the files)", check, run, cwd=root):
        print("The model did not load: look at the lines above and logs/setup_kokoro.log.")
        return 1
    print("\nDone. Next: Claude plays one sentence plain and converted (kokoro_worker.py --selftest --play).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
