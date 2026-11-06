"""grow.py - the gate of the "grow" loop (plan: project doc claude/plan-grow-loop-2026-10-27.md, approved 2026-10-27).

    python grow.py check logs/change.diff --idea logs/idea.txt [--slug unit-convert] [--not-tested "voice"] [--no-baseline]
    python grow.py codex --idea logs/idea.txt [--slug days-until] [--not-tested "..."] [--no-baseline] [--probe]

`check`: a diff written by hand goes through the gate. `codex`: Codex (OpenAI's coding agent, your ChatGPT account)
writes the change itself, inside the branch folder, and then the SAME gate decides. Plain-code steps, in this order;
the run stops at the first failure:
  1. paths     only ALLOWED_FILES and NEW test_grow_*.py files; never a protected file, an existing test, a rename, a
               delete, a mode change or a binary patch (claude_dialog.is_protected is checked too)
  2. branch    a separate git worktree (TETO2-grow next to this folder) on a new local branch grow/<time>-<slug> made
               from main: your own working copy, its open files and the running Teto are never touched
  3. baseline  the whole suite in that clean worktree BEFORE the change: if it already fails there, the problem is the
               worktree (a git-ignored local file it lacks), not the change, and the report says so
  4. change    check: `git apply` to the index, then `git restore` writes the files (CRLF-safe)
               codex: `codex exec` in the worktree: sandbox workspace-write (it may only write in that folder), network
               off, no approval questions, no saved session; then everything it changed is collected as one diff and
               must pass step 1 (for codex step 1 runs here, on what it really did)
  5. checks    the whole suite + ruff, inside the worktree. With codex, a failure goes back to Codex ONCE with the error
               (MAX_ATTEMPTS); a second failure stops the run
  6. commit    one local commit on that branch only, and logs/review_packet.md for Claude (you paste it by hand)
Never: push, merge, switch or touch main, run the change's code anywhere but inside the tests (and Codex's sandbox).
Report: logs/grow-<time>.md. A failed run leaves its worktree for you to look at and lists it in _to_delete/WHAT_IS_THIS.txt.
HONEST: step 5 runs the change's code (that is what tests do), and Codex itself runs commands in its sandbox; on Windows
that sandbox is OpenAI's own and they call it experimental. Only files that pass step 1 ever reach a commit.
"""
import argparse
import os
import re
import shutil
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
TIMEOUT = 1500  # seconds for one suite run or one Codex attempt
TAIL = 2500  # characters of command output kept in the report
MAX_ATTEMPTS = 2  # Codex: the first try + one fix after a failed check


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


_TAB_LINE = re.compile(r"^(\s*)tab: .*$", re.MULTILINE)
_LINK = re.compile(r"\bhttps?://(?:www\.)?([a-z0-9.-]+\.[a-z]{2,})(?::\d+)?/[^\s'\"<>)\]]*", re.IGNORECASE)


def redact(text):
    """Test output can hold your real browser tabs (titles, chat links). Never copy them into a packet, a Codex prompt or
    a report: tab lines are hidden and a link keeps only its site."""
    text = _TAB_LINE.sub(r"\1tab: (hidden)", str(text))
    return _LINK.sub(lambda m: f"https://{m[1]}/(path hidden)", text)


def tail(text, limit=TAIL):
    text = redact(text).strip()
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


def run_command(command, cwd, timeout=TIMEOUT, stdin=None):
    """(exit code, output) of one command; a missing program or a timeout is a failure, never a crash."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        done = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env, check=False, input=stdin,
                              stdin=None if stdin is not None else subprocess.DEVNULL)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, f"{type(exc).__name__}: {exc}"
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _suite(python):
    return [python, "-m", "unittest"]


def _ruff(python):
    return [python, "-m", "ruff", "check", "."]


def _ran(output):
    found = re.findall(r"Ran (\d+) tests?", output)
    return f"{found[-1]} tests" if found else "suite passed"


# -- Codex ---------------------------------------------------------------------------------------------


def find_codex(which=shutil.which, home=None, env=os.environ):
    """The codex program: TETO_CODEX if set, else `codex` on PATH (npm i -g @openai/codex), else the newest copy that the
    ChatGPT / Codex extension of VS Code brings along. None when there is none."""
    if env.get("TETO_CODEX"):
        return env["TETO_CODEX"] if Path(env["TETO_CODEX"]).is_file() else None
    found = which("codex")
    if found:
        return found
    extensions = Path(home or Path.home()) / ".vscode" / "extensions"
    bundled = [p for p in extensions.glob("openai.chatgpt-*/bin/*/codex*") if p.is_file() and p.suffix in ("", ".exe")]
    return str(max(bundled, key=lambda p: p.stat().st_mtime)) if bundled else None


def codex_command(codex, worktree, last_message):
    """One non-interactive Codex run in the worktree; the prompt comes on stdin ("-")."""
    return [
        codex, "exec", "--cd", str(worktree), "--sandbox", "workspace-write", "--ephemeral",
        "-c", "approval_policy=never", "-c", "sandbox_workspace_write.network_access=false",
        "--output-last-message", str(last_message), "-",
    ]  # fmt: skip


def codex_prompt(idea, python, problem=""):
    """What Codex is asked. The rules are checked by plain code afterwards; they are told so it does not waste a try."""
    text = (
        "You are improving Teto 2.0, a local Python desktop assistant, in this git worktree.\n\n"
        f"TASK - the owner's idea, word for word:\n{str(idea).strip()}\n\n"
        "RULES - a program checks them after you; breaking one throws your work away:\n"
        f"- Only edit {' and '.join(ALLOWED_FILES)}. You may ADD new test files named test_grow_<name>.py. Change nothing "
        "else: no other file, no existing test, no deleting or renaming.\n"
        "- A new tool goes into toolbox.py like the existing ones (a Tool(...) in build_registry, permission \"none\"), "
        "with a /command in commands.py (and its name in HELP), and unit tests in one new test_grow_<name>.py file.\n"
        "- The code you add: no network, no new packages, no subprocess, no writing files, no eval/exec.\n"
        "- Keep it small and in the style of the file (AGENTS.md and CLAUDE.md describe the project).\n"
        "- Do NOT commit and do not run git commands that change anything.\n"
        f"- Check your work with: {python} -m unittest test_grow_<name>   and   {python} -m ruff check .\n"
        "- At the end, reply in 3 to 5 lines: what you changed and how you tested it.\n"
    )
    if problem:
        text += ("\nYOUR PREVIOUS CHANGE FAILED THE CHECK BELOW. Fix it, same rules, keep the parts that were fine:\n"
                 f"```\n{tail(problem, 3000)}\n```\n")  # fmt: skip
    return text


# -- the gate ------------------------------------------------------------------------------------------


class _Gate:
    """One run: the shared steps of `check` and `codex`."""

    def __init__(self, *, slug, root, worktrees, run, python, now, say):
        self.result = Result()
        self.slug, self.root, self.run, self.python, self.say = slugify(slug), root, run, python, say
        self.worktrees = Path(worktrees) if worktrees else root.parent / f"{root.name}-grow"
        self.stamp = (now or datetime.now().astimezone()).strftime("%Y%m%d-%H%M%S")
        self.tests = self.lint = ""

    def note(self, text):
        self.result.lines.append(text)
        self.say(text)

    def stop(self, stage, why, output=""):
        self.result.stage, self.result.why = stage, why
        self.note(f"STOPPED at {stage}: {why}")
        if output:
            self.note("```\n" + tail(output) + "\n```")
        return self.result

    def git(self, *args, cwd=None):
        return self.run(["git", *args], cwd or self.root)

    def tracked(self):
        code, listing = self.git("ls-files")
        return (set(listing.split()) if not code else None), listing

    def branch(self):
        """Step 2. Returns None on success, else the stopped Result."""
        result = self.result
        result.branch = f"grow/{self.stamp}-{self.slug}"
        result.worktree = self.worktrees / result.branch.replace("/", "-")
        code, out = self.git("rev-parse", "--verify", "--quiet", BASE)
        if code:
            return self.stop("branch", f"there is no '{BASE}' branch", out)
        if result.worktree.exists():
            taken, result.worktree = result.worktree, None  # not this run's folder: never listed for deletion
            return self.stop("branch", f"{taken} already exists (another run in the same second?): try again")
        self.worktrees.mkdir(parents=True, exist_ok=True)
        code, out = self.git("worktree", "add", "-b", result.branch, str(result.worktree), BASE)
        if code:
            result.worktree = None
            return self.stop("branch", "git worktree add failed", out)
        self.note(f"2. branch {result.branch} in {result.worktree} (from {BASE}; your working copy is untouched)")
        return None

    def baseline(self, wanted):
        if not wanted:
            self.note("3. baseline skipped (--no-baseline)")
            return None
        code, out = self.run(_suite(self.python), self.result.worktree)
        if code:
            return self.stop("baseline", "the suite already FAILS in a clean worktree, before the change: a local file it "
                             "needs is probably git-ignored. Not the change's fault; fix the worktree first.", out)  # fmt: skip
        self.note(f"3. baseline OK: {_ran(out)}")
        return None

    def checks(self):
        """Step 5: (None, "") when both pass, else (what failed, its output)."""
        code, self.tests = self.run(_suite(self.python), self.result.worktree)
        if code:
            return "the test suite FAILS with the change", self.tests
        code, self.lint = self.run(_ruff(self.python), self.result.worktree)
        if code:
            return "ruff FAILS with the change", self.lint
        return None, ""

    def commit(self, idea, diff, paths, not_tested, how, spec=""):
        """Step 6: one commit on the branch, then the review packet."""
        result, wt = self.result, self.result.worktree
        message = (f"grow: {self.slug}\n\nIdea (word for word):\n{str(idea).strip()}\n\n"
                   f"Written by: {how}. Checked by grow.py: paths, the whole suite, ruff. NOT reviewed yet (paste the packet "
                   "into Claude).")  # fmt: skip
        code, out = self.git("add", "--", *paths, cwd=wt)
        if not code:
            code, out = self.git("commit", "-m", message, cwd=wt)
        if code:
            return self.stop("commit", "git commit failed on the branch", out)
        _, sha = self.git("rev-parse", "--short", "HEAD", cwd=wt)
        result.commit = sha.strip()
        self.note(f"6. committed {result.commit} on {result.branch} (local only; main is unchanged)")
        try:
            packet = claude_dialog.build_packet(idea, spec=spec, diff=diff, tests=tail(self.tests, 1200) + "\n" + tail(self.lint, 200),
                                                not_tested=not_tested, new_tests=[p for p in paths if NEW_TEST.match(p)])  # fmt: skip
        except claude_dialog.PacketError as exc:
            self.note(f"(no review packet: {exc})")
        else:
            result.packet = self.root / "logs" / "review_packet.md"
            result.packet.parent.mkdir(exist_ok=True)
            result.packet.write_text(packet, encoding="utf-8")
            self.note(f"   review packet: {result.packet} - paste it into Claude by hand, then \"Claude review: read the answer\"")
        result.ok = True
        return result


def check(diff, idea, *, slug="change", not_tested="", baseline=True, root=HERE, worktrees=None, run=run_command,
          python=sys.executable, now=None, say=print):  # fmt: skip
    """Run the gate on one diff written by hand. Returns a Result; never raises for a refused or failing change."""
    gate = _Gate(slug=slug, root=root, worktrees=worktrees, run=run, python=python, now=now, say=say)
    if not str(idea).strip():
        return gate.stop("idea", "the original idea is missing (write it in logs/idea.txt)")
    tracked, listing = gate.tracked()  # 1. paths
    if tracked is None:
        return gate.stop("paths", "git ls-files failed (is this a git repository?)", listing)
    problems = diff_problems(diff, tracked)
    if problems:
        return gate.stop("paths", "; ".join(problems))
    paths = claude_dialog._paths_in(diff)
    gate.note(f"1. paths OK: {', '.join(paths)}")
    if gate.branch() or gate.baseline(baseline):  # 2. + 3.
        return gate.result
    wt = gate.result.worktree  # 4. apply to the INDEX (git's LF copy), then let git write the files (CRLF on Windows)
    patch = wt / ".grow.diff"
    patch.write_text(diff if diff.endswith("\n") else diff + "\n", encoding="utf-8", newline="\n")
    code, out = gate.git("apply", "--cached", "--check", patch.name, cwd=wt)
    if not code:
        code, out = gate.git("apply", "--cached", patch.name, cwd=wt)
    patch.unlink()
    if code:
        return gate.stop("apply", "git apply refused the diff (it does not fit main)", out)
    code, out = gate.git("restore", "--", *paths, cwd=wt)
    if code:
        return gate.stop("apply", "git restore could not write the changed files", out)
    gate.note("4. git apply OK")
    failed, output = gate.checks()  # 5.
    if failed:
        return gate.stop("checks", failed, output)
    gate.note(f"5. suite OK ({_ran(gate.tests)}), ruff OK")
    return gate.commit(idea, diff, paths, not_tested, "a diff given to grow.py check")  # 6.


def collect_change(gate, base):
    """Everything Codex changed in the worktree, as one diff against `base` (new files included), and its paths."""
    wt = gate.result.worktree
    code, status = gate.git("status", "--porcelain", "--untracked-files=all", cwd=wt)
    if code:
        return None, [], status
    new = [line[3:].strip().strip('"') for line in status.splitlines() if line.startswith("??")]
    if new:
        gate.git("add", "--intent-to-add", "--", *new, cwd=wt)  # so that `git diff` shows the new files
    code, diff = gate.git("diff", "--no-color", "--no-ext-diff", base, cwd=wt)
    if new:  # back out of the index again: a file Codex removes on its next try must not look like a deleted file
        gate.git("reset", "-q", "--", *new, cwd=wt)
    if code:
        return None, [], diff
    return diff, claude_dialog._paths_in(diff), ""


def codex(idea, *, slug="change", not_tested="", baseline=True, root=HERE, worktrees=None, run=run_command,
          python=sys.executable, codex_program=None, now=None, say=print):  # fmt: skip
    """Codex writes the change in its own branch folder; the same gate decides. Returns a Result."""
    gate = _Gate(slug=slug, root=root, worktrees=worktrees, run=run, python=python, now=now, say=say)
    if not str(idea).strip():
        return gate.stop("idea", "the original idea is missing (write it in logs/idea.txt)")
    program = codex_program or find_codex()
    if not program:
        return gate.stop("codex", "Codex was not found: install it (npm i -g @openai/codex), or the ChatGPT/Codex "
                         "extension in VS Code, or set TETO_CODEX to the path of codex.exe")  # fmt: skip
    gate.note(f"1. Codex: {program}")
    if gate.branch() or gate.baseline(baseline):  # 2. + 3.
        return gate.result
    wt = gate.result.worktree
    code, listing = gate.git("ls-files", cwd=wt)  # what main had: the files Codex found there
    if code:
        return gate.stop("paths", "git ls-files failed in the worktree", listing)
    tracked = set(listing.split())
    _, base = gate.git("rev-parse", "HEAD", cwd=wt)
    base = base.strip()
    problem, summary, diff, paths = "", "", "", []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        last = wt / ".codex-last-message.txt"
        code, out = run(codex_command(program, wt, last), wt, stdin=codex_prompt(idea, python, problem))
        summary = last.read_text(encoding="utf-8", errors="replace").strip() if last.is_file() else ""
        last.unlink(missing_ok=True)
        if code:
            return gate.stop("codex", f"Codex ended with an error (attempt {attempt}): is it logged in? (run `codex` once)", out)
        gate.note(f"4. Codex attempt {attempt} done: {' '.join(summary.split())[:300] or '(it said nothing)'}")
        diff, paths, error = collect_change(gate, base)
        if diff is None:
            return gate.stop("codex", "could not read what Codex changed", error)
        problems = diff_problems(diff, tracked)  # 1. paths, on what Codex really did
        if problems:
            failed, output = "it changed files it may not change", "\n".join(problems)
        else:
            gate.note(f"   paths OK: {', '.join(paths)}")
            failed, output = gate.checks()  # 5.
        if not failed:
            gate.note(f"5. suite OK ({_ran(gate.tests)}), ruff OK")
            return gate.commit(idea, diff, paths, not_tested, "Codex (codex exec)", spec=summary)  # 6.
        gate.note(f"   attempt {attempt} failed: {failed}")
        if problems and attempt == MAX_ATTEMPTS:
            return gate.stop("paths", "; ".join(problems))
        if attempt == MAX_ATTEMPTS:
            return gate.stop("checks", f"{failed} (after {MAX_ATTEMPTS} Codex attempts)", output)
        problem = f"{failed}\n{output}"
    return gate.result  # not reached


def probe(find=find_codex, run=run_command, say=print):
    """Is Codex there, and which version? Sends nothing to any model."""
    program = find()
    if not program:
        say("Codex NOT found: install it (npm i -g @openai/codex) or the ChatGPT/Codex extension in VS Code, or set "
            "TETO_CODEX to the path of codex.exe")  # fmt: skip
        return 1
    code, out = run([program, "--version"], HERE, timeout=60)
    say(f"Codex: {program}\n{out.strip() or '(no version text)'}")
    return 0 if code == 0 else 1


# -- the report and the run --------------------------------------------------------------------------


def write_report(result, root=HERE, stamp=None):
    logs = root / "logs"
    logs.mkdir(exist_ok=True)
    path = logs / f"grow-{stamp or time.strftime('%Y%m%d-%H%M%S')}.md"
    head = "PASSED" if result.ok else f"STOPPED at {result.stage}"
    body = [f"# grow.py: {head}", ""]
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


def _finish(result):
    path = write_report(result)
    note_for_deletion(result)
    print(f"\n{'PASSED' if result.ok else 'STOPPED'} - report: {path}")
    return 0 if result.ok else 1


def _idea(path):
    return Path(path).read_text(encoding="utf-8") if Path(path).is_file() else ""


def _check_command(args):
    diff = Path(args.diff).read_text(encoding="utf-8")
    slug = args.slug or Path(args.diff).stem
    return _finish(check(diff, _idea(args.idea), slug=slug, not_tested=args.not_tested, baseline=not args.no_baseline))


def _codex_command(args):
    if args.probe:
        return probe()
    slug = args.slug or " ".join(_idea(args.idea).split()[:4])
    return _finish(codex(_idea(args.idea), slug=slug, not_tested=args.not_tested, baseline=not args.no_baseline))


def _common(parser):
    parser.add_argument("--idea", default="logs/idea.txt", help="your original idea, word for word")
    parser.add_argument("--slug", default="", help="a few words for the branch name")
    parser.add_argument("--not-tested", default="", help="what the tests do not cover (goes into the packet)")
    parser.add_argument("--no-baseline", action="store_true", help="skip the clean-worktree suite run (saves ~90 s)")


def _main(argv):
    parser = argparse.ArgumentParser(description="The gate of the grow loop.")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("check", help="check one diff written by hand, on a new local branch")
    one.add_argument("diff", nargs="?", default="logs/change.diff")
    one.add_argument("--diff", dest="diff_flag", help="the same, as a flag (the Jobs page uses this)")
    _common(one)
    one.set_defaults(run=_check_command)
    agent = commands.add_parser("codex", help="let Codex write the change on a new local branch; the same gate decides")
    _common(agent)
    agent.add_argument("--probe", action="store_true", help="only check that Codex is found (sends nothing)")
    agent.set_defaults(run=_codex_command)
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
