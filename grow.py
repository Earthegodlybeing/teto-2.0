"""grow.py - the gate of the "grow" loop (plan: project doc claude/plan-grow-loop-2026-10-27.md, approved 2026-10-27).

    python grow.py check logs/change.diff --idea logs/idea.txt [--slug unit-convert] [--not-tested "voice"] [--no-baseline]

Stage 1: NO models yet. A diff written by hand (later: by a model) goes through plain-code checks, in this order, and
the run stops at the first failure:
  1. paths     only ALLOWED_FILES and NEW test_grow_*.py files; never a protected file, an existing test, a rename, a
               delete, a mode change or a binary patch (claude_dialog.is_protected is checked too)
  2. branch    a separate git worktree (TETO2-grow next to this folder) on a new local branch grow/<time>-<slug> made
               from main: your own working copy, its open files and the running Teto are never touched
  3. baseline  the whole suite in that clean worktree BEFORE the diff: if it already fails there, the problem is the
               worktree (a git-ignored local file it lacks), not the diff, and the report says so
  4. apply     `git apply --check`, then `git apply`
  5. checks    the whole suite + ruff, inside the worktree
  6. commit    one local commit on that branch only, and logs/review_packet.md for Claude (you paste it by hand)
Never: push, merge, switch or touch main, run the diff's code anywhere but inside the tests. Report: logs/grow-<time>.md.
A failed run leaves its worktree for you to look at and lists it in _to_delete/WHAT_IS_THIS.txt.
HONEST: step 5 runs the diff's code (that is what tests do). Only a diff whose files passed step 1 gets there.
"""
import argparse
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import claude_dialog

HERE = Path(__file__).resolve().parent
BASE = "main"
ALLOWED_FILES = ("toolbox.py", "commands.py")  # stage 1: a new no-model tool + the /command that reaches it
#                                                 (top-level names only; a tool with no command is never used)
NEW_TEST = re.compile(r"^test_grow_[a-z0-9_]+\.py$")  # a new test file may come with it
FORBIDDEN = re.compile(r"^(?:deleted file mode|new file mode 12|rename from|rename to|copy from|copy to|old mode|new mode"
                       r"|similarity index|GIT binary patch|Binary files )", re.MULTILINE)  # fmt: skip
TIMEOUT = 1500  # seconds for one suite run
TAIL = 2500  # characters of command output kept in the report


@dataclass
class Result:
    ok: bool = False
    stage: str = ""  # the step that stopped the run ("" when it passed)
    why: str = ""
    branch: str = ""
    worktree: Path | None = None
    commit: str = ""
    packet: Path | None = None
    lines: list = field(default_factory=list)  # the report


def tail(text, limit=TAIL):
    text = str(text).strip()
    return text if len(text) <= limit else "(start cut) ..." + text[-limit:]


def diff_problems(diff, tracked):
    """What is wrong with a diff for stage 1 (empty list = its paths may go on). `tracked` = files git knows."""
    if not str(diff).strip():
        return ["the diff is empty"]
    problems = [f"not allowed in a grown change: '{m.group(0).strip()}'" for m in FORBIDDEN.finditer(diff)]
    paths = claude_dialog._paths_in(diff)
    if not paths:
        problems.append("no file paths found: is it a unified diff (git diff)?")
    created = set(re.findall(r"^--- /dev/null\s*\n\+\+\+ b/(\S+)", diff, re.MULTILINE))
    for path in paths:
        if path in ALLOWED_FILES:
            if path not in tracked:
                problems.append(f"{path}: not in git")
        elif NEW_TEST.match(path):
            if path in tracked:
                problems.append(f"{path}: an EXISTING test file; tests are never edited by a grown change")
            elif path not in created:
                problems.append(f"{path}: a new test file must be created (--- /dev/null)")
        elif claude_dialog.is_protected(path):
            problems.append(f"{path}: protected (propose-only: write it down as a note, no diff)")
        else:
            problems.append(f"{path}: not allowed in stage 1 (allowed: {', '.join(ALLOWED_FILES)}, new test_grow_*.py)")
    return problems


def slugify(text):
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:30].strip("-")
    return slug or "change"


def run_command(command, cwd, timeout=TIMEOUT):
    """(exit code, output) of one command; a missing program or a timeout is a failure, never a crash."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        done = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env, check=False)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, f"{type(exc).__name__}: {exc}"
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _suite(python):
    return [python, "-m", "unittest"]


def _ruff(python):
    return [python, "-m", "ruff", "check", "."]


def check(diff, idea, *, slug="change", not_tested="", baseline=True, root=HERE, worktrees=None, run=run_command,
          python=sys.executable, now=None, say=print):  # fmt: skip
    """Run the gate on one diff. Returns a Result; never raises for a refused or failing change."""
    result = Result()
    worktrees = Path(worktrees) if worktrees else root.parent / f"{root.name}-grow"
    stamp = (now or datetime.now().astimezone()).strftime("%Y%m%d-%H%M%S")

    def note(text):
        result.lines.append(text)
        say(text)

    def stop(stage, why, output=""):
        result.stage, result.why = stage, why
        note(f"STOPPED at {stage}: {why}")
        if output:
            note("```\n" + tail(output) + "\n```")
        return result

    def git(*args, cwd=root):
        return run(["git", *args], cwd)

    if not str(idea).strip():
        return stop("idea", "the original idea is missing (write it in logs/idea.txt)")

    # 1. paths
    code, listing = git("ls-files")
    if code:
        return stop("paths", "git ls-files failed (is this a git repository?)", listing)
    problems = diff_problems(diff, set(listing.split()))
    if problems:
        return stop("paths", "; ".join(problems))
    paths = claude_dialog._paths_in(diff)
    note(f"1. paths OK: {', '.join(paths)}")

    # 2. branch + worktree
    result.branch = f"grow/{stamp}-{slugify(slug)}"
    result.worktree = worktrees / result.branch.replace("/", "-")
    code, out = git("rev-parse", "--verify", "--quiet", BASE)
    if code:
        return stop("branch", f"there is no '{BASE}' branch", out)
    if result.worktree.exists():
        taken, result.worktree = result.worktree, None  # not this run's folder: never listed for deletion
        return stop("branch", f"{taken} already exists (another run in the same second?): try again")
    worktrees.mkdir(parents=True, exist_ok=True)
    code, out = git("worktree", "add", "-b", result.branch, str(result.worktree), BASE)
    if code:
        result.worktree = None
        return stop("branch", "git worktree add failed", out)
    note(f"2. branch {result.branch} in {result.worktree} (from {BASE}; your working copy is untouched)")
    wt = result.worktree

    # 3. baseline
    if baseline:
        code, out = run(_suite(python), wt)
        if code:
            return stop("baseline", "the suite already FAILS in a clean worktree, before the diff: a local file it needs "
                        "is probably git-ignored. Not the diff's fault; fix the worktree first.", out)  # fmt: skip
        note(f"3. baseline OK: {_ran(out)}")
    else:
        note("3. baseline skipped (--no-baseline)")

    # 4. apply
    # Applied to the INDEX (git's own LF copy), then written out by git: with core.autocrlf on Windows the files on
    # disk have CRLF while a diff has LF, and a plain `git apply` on the files would refuse every line.
    patch = wt / ".grow.diff"
    patch.write_text(diff if diff.endswith("\n") else diff + "\n", encoding="utf-8", newline="\n")
    code, out = git("apply", "--cached", "--check", patch.name, cwd=wt)
    if not code:
        code, out = git("apply", "--cached", patch.name, cwd=wt)
    patch.unlink()
    if code:
        return stop("apply", "git apply refused the diff (it does not fit main)", out)
    code, out = git("restore", "--", *paths, cwd=wt)
    if code:
        return stop("apply", "git restore could not write the changed files", out)
    note("4. git apply OK")

    # 5. suite + ruff
    code, tests = run(_suite(python), wt)
    if code:
        return stop("checks", "the test suite FAILS with the diff", tests)
    code_ruff, lint = run(_ruff(python), wt)
    if code_ruff:
        return stop("checks", "ruff FAILS with the diff", lint)
    note(f"5. suite OK ({_ran(tests)}), ruff OK")

    # 6. commit on the branch + packet
    message = (f"grow: {slugify(slug)}\n\nIdea (word for word):\n{str(idea).strip()}\n\n"
               "Checked by grow.py: paths, git apply, the whole suite, ruff. NOT reviewed yet (paste the packet into Claude).")  # fmt: skip
    code, out = git("add", "--", *paths, cwd=wt)
    if not code:
        code, out = git("commit", "-m", message, cwd=wt)
    if code:
        return stop("commit", "git commit failed on the branch", out)
    _, sha = git("rev-parse", "--short", "HEAD", cwd=wt)
    result.commit = sha.strip()
    note(f"6. committed {result.commit} on {result.branch} (local only; main is unchanged)")
    try:
        packet = claude_dialog.build_packet(idea, diff=diff, tests=tail(tests, 1200) + "\n" + tail(lint, 200),
                                            not_tested=not_tested, new_tests=[p for p in paths if NEW_TEST.match(p)])  # fmt: skip
    except claude_dialog.PacketError as exc:
        note(f"(no review packet: {exc})")
    else:
        result.packet = root / "logs" / "review_packet.md"
        result.packet.parent.mkdir(exist_ok=True)
        result.packet.write_text(packet, encoding="utf-8")
        note(f"   review packet: {result.packet} - paste it into Claude by hand, then \"Claude review: read the answer\"")
    result.ok = True
    return result


def _ran(output):
    found = re.findall(r"Ran (\d+) tests?", output)
    return f"{found[-1]} tests" if found else "suite passed"


# -- the report and the run --------------------------------------------------------------------------


def write_report(result, root=HERE, stamp=None):
    logs = root / "logs"
    logs.mkdir(exist_ok=True)
    path = logs / f"grow-{stamp or time.strftime('%Y%m%d-%H%M%S')}.md"
    head = "PASSED" if result.ok else f"STOPPED at {result.stage}"
    body = [f"# grow.py check: {head}", ""]
    if result.branch:
        body.append(f"Branch: {result.branch}  Worktree: {result.worktree}  Commit: {result.commit or '-'}")
    body += ["", *result.lines]
    if result.ok:
        body += ["", "Next: paste logs/review_packet.md into Claude by hand. To take the change into main yourself:",
                 f"  git merge --ff-only {result.branch}   (then the commit job / run_checks.py; push only when you say)"]
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
    return path


def note_for_deletion(result, root=HERE):
    """A failed run's worktree and branch go on the delete list (_to_delete/WHAT_IS_THIS.txt); nothing is deleted."""
    if result.ok or not result.worktree:
        return
    listing = root / "_to_delete" / "WHAT_IS_THIS.txt"
    listing.parent.mkdir(exist_ok=True)
    with listing.open("a", encoding="utf-8") as out:
        out.write(f"\n{result.worktree}  -  worktree of a FAILED grow.py run ({result.stage}). Remove it with:\n"
                  f"    git worktree remove --force \"{result.worktree}\"  and  git branch -D {result.branch}\n")  # fmt: skip


def _check_command(args):
    diff = Path(args.diff).read_text(encoding="utf-8")
    idea = Path(args.idea).read_text(encoding="utf-8") if Path(args.idea).is_file() else ""
    slug = args.slug or Path(args.diff).stem
    result = check(diff, idea, slug=slug, not_tested=args.not_tested, baseline=not args.no_baseline)
    path = write_report(result)
    note_for_deletion(result)
    print(f"\n{'PASSED' if result.ok else 'STOPPED'} - report: {path}")
    return 0 if result.ok else 1


def _main(argv):
    parser = argparse.ArgumentParser(description="The gate of the grow loop (stage 1: diffs written by hand).")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("check", help="check one diff on a new local branch")
    one.add_argument("diff", nargs="?", default="logs/change.diff")
    one.add_argument("--diff", dest="diff_flag", help="the same, as a flag (the Jobs page uses this)")
    one.add_argument("--idea", default="logs/idea.txt", help="your original idea, word for word")
    one.add_argument("--slug", default="", help="a few words for the branch name")
    one.add_argument("--not-tested", default="", help="what the tests do not cover (goes into the packet)")
    one.add_argument("--no-baseline", action="store_true", help="skip the clean-worktree suite run (saves ~90 s)")
    one.set_defaults(run=_check_command)
    args = parser.parse_args(argv)
    if getattr(args, "diff_flag", None):
        args.diff = args.diff_flag
    try:
        return args.run(args)
    except OSError as exc:
        print(f"[error] {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
