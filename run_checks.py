"""run_checks.py - the whole check for VS Code's Run button: unit tests, then ruff. Writes logs/checks.txt too.

Exit code 0 only when both are clean. Nothing here changes any file except that log.
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def commands(python=sys.executable):
    return [[python, "-m", "unittest"], [python, "-m", "ruff", "check"]]


def run(say=print, runner=subprocess.run):
    """Run each command in the project folder, show and collect the output; returns (ok, text)."""
    parts, ok = [], True
    for cmd in commands():
        say("$ " + " ".join(Path(c).name if i == 0 else c for i, c in enumerate(cmd)))
        done = runner(cmd, cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = (done.stdout or "") + (done.stderr or "")
        say(out.rstrip()[-3000:])
        parts.append(f"$ {' '.join(cmd[1:])}\n{out}")
        ok = ok and done.returncode == 0
    say("ALL CLEAN" if ok else "SOMETHING FAILED (see above)")
    return ok, "\n".join(parts)


def _main():
    ok, text = run()
    log = HERE / "logs"
    log.mkdir(exist_ok=True)
    (log / "checks.txt").write_text(text, encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main())
