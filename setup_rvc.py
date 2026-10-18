"""setup_rvc.py - one-time setup of Teto's voice changer (RVC) in its own venv (.venv_rvc).

    python setup_rvc.py

What it does, and nothing else:
  1. finds Python 3.10 through the Windows `py` launcher. If it is missing it downloads the official installer
     (python-3.10.11-amd64.exe, about 28 MB, from python.org), checks that it is signed by the Python Software
     Foundation and runs it for your user only (no admin, no PATH change). fairseq, which RVC needs, has no
     ready-made version for 3.11 and newer on Windows
  2. if there is no C++ compiler (fairseq, which RVC needs, is built from source on Windows): downloads
     Microsoft's official Build Tools bootstrapper (vs_BuildTools.exe, about 4 MB, from aka.ms), checks that it is
     signed by Microsoft and starts it; Windows then asks YOU for the administrator OK (3-6 GB download)
  3. creates .venv_rvc (git-ignored) with it (a venv made with another Python is rebuilt) and installs, from PyPI and download.pytorch.org: an older pip,
     PyTorch 2.1.1 with CUDA 11.8 (about 2.5 GB), numpy < 2 and rvc-python
  4. checks that torch sees the graphics card and that rvc_python loads
Everything it prints is also written to logs/setup_rvc.log. It never touches .venv or .venv_voice.
Safe to run again: it only repairs what is missing. The model files (voice_models/teto.pth + teto.index)
are yours; this script does not download a voice.
"""
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = "3.10"  # fairseq has a ready-made Windows build for 3.10 only (3.11 would need a C++ compiler)
TORCH_INDEX = "https://download.pytorch.org/whl/cu118"
TORCH = ("torch==2.1.1+cu118", "torchaudio==2.1.1+cu118")
LOG = ROOT / "logs" / "setup_rvc.log"
PYTHON_URL = "https://www.python.org/ftp/python/3.10.11/python-3.10.11-amd64.exe"
MIN_INSTALLER_BYTES = 10_000_000  # the real file is about 28 MB: anything much smaller is an error page
BUILD_TOOLS_URL = "https://aka.ms/vs/17/release/vs_BuildTools.exe"
MIN_BOOTSTRAPPER_BYTES = 1_000_000  # the real bootstrapper is about 4 MB
VSWHERE = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"


def rvc_python(root=ROOT):
    """The python of the RVC venv (.venv_rvc), whether or not it exists yet."""
    scripts = Path(root) / ".venv_rvc" / "Scripts"
    return scripts / "python.exe"


def find_python(run=subprocess.run):
    """Path of Python 3.10 (through the Windows `py` launcher), else None."""
    try:
        done = run(["py", f"-{VERSION}", "-c", "import sys; print(sys.executable)"],
                   capture_output=True, text=True, timeout=30)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None
    path = (done.stdout or "").strip()
    return path if done.returncode == 0 and path else None


def install_python(run, probe, download=urllib.request.urlretrieve, root=ROOT):
    """Download the official Python 3.10 installer, check its signature, run it for this user only. True if it ran."""
    target = Path(root) / "logs" / PYTHON_URL.rsplit("/", 1)[1]
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"\n== downloading {PYTHON_URL}", flush=True)
    try:
        download(PYTHON_URL, str(target))
    except OSError as exc:
        print(f"The download failed ({exc}). Check the internet and run this again.")
        return False
    if target.stat().st_size < MIN_INSTALLER_BYTES:
        print("The downloaded file is too small to be the installer; it was not run.")
        return False
    check = ("$s = Get-AuthenticodeSignature -LiteralPath '" + str(target).replace("'", "''") + "'; "
             "$s.Status.ToString() + '|' + $s.SignerCertificate.Subject")  # fmt: skip
    done = probe(["powershell", "-NoProfile", "-Command", check], capture_output=True, text=True, timeout=120)
    answer = (done.stdout or "").strip()
    print(f"signature: {answer}")
    if not (answer.startswith("Valid|") and "Python Software Foundation" in answer):
        print("The installer is NOT signed by the Python Software Foundation; it was not run.")
        return False
    options = ["/quiet", "InstallAllUsers=0", "PrependPath=0", "Include_launcher=0", "Include_test=0",
               "Include_doc=0", "Shortcuts=0"]  # fmt: skip
    return step("installing Python 3.10 for your user only", [str(target), *options], run)


def has_compiler(probe=subprocess.run, vswhere=VSWHERE):
    """True when the Microsoft C++ compiler (MSVC) is installed (asked from vswhere, which Visual Studio ships)."""
    if not Path(vswhere).exists():
        return False
    done = probe([str(vswhere), "-products", "*", "-latest", "-property", "installationPath",
                  "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64"],
                 capture_output=True, text=True, timeout=60)  # fmt: skip
    return done.returncode == 0 and bool((done.stdout or "").strip())


def install_build_tools(run, probe, download=urllib.request.urlretrieve, root=ROOT):
    """Download Microsoft's Build Tools bootstrapper, check its signature, start it with the C++ workload.
    Windows asks the person for the administrator OK (the script cannot and does not click it). True if it finished."""
    target = Path(root) / "logs" / "vs_BuildTools.exe"
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"\n== downloading {BUILD_TOOLS_URL}", flush=True)
    try:
        download(BUILD_TOOLS_URL, str(target))
    except OSError as exc:
        print(f"The download failed ({exc}). Check the internet and run this again.")
        return False
    if target.stat().st_size < MIN_BOOTSTRAPPER_BYTES:
        print("The downloaded file is too small to be the installer; it was not run.")
        return False
    check = ("$s = Get-AuthenticodeSignature -LiteralPath '" + str(target).replace("'", "''") + "'; "
             "$s.Status.ToString() + '|' + $s.SignerCertificate.Subject")  # fmt: skip
    answer = (probe(["powershell", "-NoProfile", "-Command", check], capture_output=True, text=True,
                    timeout=120).stdout or "").strip()  # fmt: skip
    print(f"signature: {answer}")
    if not (answer.startswith("Valid|") and "Microsoft Corporation" in answer):
        print("The installer is NOT signed by Microsoft; it was not run.")
        return False
    print("\nWindows will now ask you for the administrator OK: please press Yes. The installer window shows "
          "its progress (3-6 GB, about 10-20 minutes).", flush=True)
    start = ("$p = Start-Process -FilePath '" + str(target).replace("'", "''") + "' -Verb RunAs -Wait -PassThru "
             "-ArgumentList '--passive','--wait','--norestart','--add','Microsoft.VisualStudio.Workload.VCTools',"
             "'--includeRecommended'; if ($p.ExitCode -eq 3010) { exit 0 } else { exit $p.ExitCode }")  # fmt: skip
    return step("installing the C++ Build Tools", ["powershell", "-NoProfile", "-Command", start], run)


def venv_version(root=ROOT):
    """"3.10" for a venv made with Python 3.10 (read from its pyvenv.cfg), else None."""
    try:
        text = (Path(root) / ".venv_rvc" / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = re.search(r"^version\s*=\s*(\d+\.\d+)", text, re.MULTILINE)
    return found.group(1) if found else None


def tee_run(command, cwd=None):
    """Run a command, show its output as it comes and keep a copy in logs/setup_rvc.log."""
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


def step(text, command, run):
    print(f"\n== {text}", flush=True)
    return run(command, cwd=ROOT).returncode == 0


def main(argv, *, run=tee_run, probe=subprocess.run, root=ROOT, download=urllib.request.urlretrieve,
         compiler=has_compiler):  # fmt: skip
    python = rvc_python(root)
    if not python.exists() or venv_version(root) != VERSION:
        base = find_python(probe)
        if base is None and install_python(run, probe, download, root):
            base = find_python(probe)
        if base is None:
            print(f"No Python {VERSION} found. Install it from python.org (not for all users is fine), then run this again.")
            return 1
        rebuild = ["--clear"] if python.exists() else []  # --clear empties the old venv (made with another Python)
        if not step(f"creating .venv_rvc with {base}", [base, "-m", "venv", *rebuild, str(root / ".venv_rvc")], run):
            return 1
    if not compiler(probe) and not (install_build_tools(run, probe, download, root) and compiler(probe)):
        print("The C++ compiler is still missing (declined, or the installer did not finish). Run this again after it is installed.")
        return 1
    pip = [str(python), "-m", "pip", "install"]
    if not step("pip 24.0 and older setuptools (the RVC packages need them)", [*pip, "pip==24.0", "setuptools<70", "wheel"], run):
        return 1
    if not step("PyTorch with CUDA (about 2.5 GB, a few minutes)", [*pip, *TORCH, "--index-url", TORCH_INDEX], run):
        print("PyTorch failed: look at the lines above (no internet? run this again, the download resumes from the cache).")
        return 1
    if not step("rvc-python (the voice changer)", [*pip, "rvc-python", "numpy<2"], run):
        print("rvc-python failed: the log is in logs/setup_rvc.log - send it to Claude.")
        return 1
    check = ("import torch, rvc_python; print('torch', torch.__version__, 'cuda', torch.cuda.is_available(), "
             "torch.cuda.get_device_name(0) if torch.cuda.is_available() else '-'); print('rvc_python loads')")  # fmt: skip
    if not step("checking the install", [str(python), "-c", check], run):
        return 1
    print("\nDone. Next: the voice model (voice_models/teto.pth) is tried by Claude.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
