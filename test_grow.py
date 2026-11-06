import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import grow

EDIT = """diff --git a/toolbox.py b/toolbox.py
--- a/toolbox.py
+++ b/toolbox.py
@@ -1,2 +1,3 @@
 x = 1
+y = 2
 z = 3
"""
NEW_TEST = """diff --git a/test_grow_y.py b/test_grow_y.py
new file mode 100644
--- /dev/null
+++ b/test_grow_y.py
@@ -0,0 +1 @@
+import toolbox
"""
TRACKED = {"toolbox.py", "test_toolbox.py", "policy.py", "notes.py"}
NOW = datetime(2026, 10, 27, 21, 30, 5, tzinfo=timezone.utc)


def edit_of(path):
    return EDIT.replace("toolbox.py", path)


class PathTests(unittest.TestCase):
    def test_an_allowed_file_and_a_new_test_file_may_go_on(self):
        self.assertEqual(grow.diff_problems(EDIT, TRACKED), [])
        self.assertEqual(grow.diff_problems(EDIT + NEW_TEST, TRACKED), [])

    def test_protected_existing_tests_and_other_files_are_refused(self):
        for path, why in (("policy.py", "protected"), ("test_toolbox.py", "protected"), ("notes.py", "not allowed in stage 1"),
                          ("src/toolbox.py", "not allowed"), ("../toolbox.py", "protected")):  # fmt: skip
            with self.subTest(path=path):
                problems = grow.diff_problems(edit_of(path), TRACKED)
                self.assertTrue(any(why in p for p in problems), problems)

    def test_an_existing_test_grow_file_is_never_edited(self):
        problems = grow.diff_problems(NEW_TEST, TRACKED | {"test_grow_y.py"})
        self.assertTrue(any("EXISTING test" in p for p in problems), problems)

    def test_deletes_renames_modes_and_binaries_are_refused(self):
        for extra in ("deleted file mode 100644\n", "rename from a.py\nrename to toolbox.py\n", "old mode 100644\nnew mode 100755\n",
                      "GIT binary patch\n", "new file mode 120000\n"):  # fmt: skip
            with self.subTest(extra=extra):
                diff = EDIT.replace("--- a/toolbox.py", extra + "--- a/toolbox.py")
                self.assertTrue(any("not allowed in a grown change" in p for p in grow.diff_problems(diff, TRACKED)))

    def test_empty_or_pathless_diffs(self):
        self.assertEqual(grow.diff_problems("  ", TRACKED), ["the diff is empty"])
        self.assertTrue(any("no file paths" in p for p in grow.diff_problems("just some text", TRACKED)))

    def test_real_tabs_and_chat_links_never_leave_the_pc(self):
        output = ("FAILED\n  tab: 'Messenger' https://www.messenger.com/e2ee/t/2245310369387853 [window, hidden]\n"
                  "see https://discord.com/channels/@me/1507829436165394594 and http://127.0.0.1:9222/json/list\n")  # fmt: skip
        hidden = grow.tail(output)
        for secret in ("2245310369387853", "1507829436165394594", "Messenger'"):
            self.assertNotIn(secret, hidden)
        self.assertIn("tab: (hidden)", hidden)
        self.assertIn("https://discord.com/(path hidden)", hidden)
        self.assertIn("FAILED", hidden)
        prompt = grow.codex_prompt("idea", "py", output)
        self.assertNotIn("1507829436165394594", prompt)

    def test_slug(self):
        self.assertEqual(grow.slugify("Unit Convert: km -> miles!"), "unit-convert-km-miles")
        self.assertEqual(grow.slugify("???"), "change")


class FakeRun:
    """Answers git and the suite like a real repo would; records every command."""

    def __init__(self, *, fail=None, tracked=TRACKED):
        self.calls, self.fail, self.tracked = [], dict(fail or {}), tracked

    def __call__(self, command, cwd, **_):
        self.calls.append((tuple(command), str(cwd)))
        key = " ".join(command[1:3]) if command[0] == "git" else ("ruff" if "ruff" in command else "suite")
        if key in self.fail:
            return 1, self.fail[key]
        if command[:2] == ["git", "ls-files"]:
            return 0, "\n".join(sorted(self.tracked))
        if command[:3] == ["git", "worktree", "add"]:
            Path(command[5]).mkdir(parents=True)
        if command[:2] == ["git", "rev-parse"] and "--short" in command:
            return 0, "abc1234\n"
        return 0, "Ran 1802 tests in 88s\n\nOK" if key == "suite" else ""


class GateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # git's read-only files on Windows
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "teto2"
        self.root.mkdir()

    def gate(self, diff=EDIT, idea="give Teto a y", **kwargs):
        run, now = kwargs.pop("run", FakeRun()), kwargs.pop("now", NOW)
        result = grow.check(diff, idea, slug="y", root=self.root, run=run, python="py", now=now, say=lambda _: None, **kwargs)
        return result, run

    def test_a_good_diff_ends_as_one_commit_on_its_own_branch_and_a_packet(self):
        result, run = self.gate()
        self.assertTrue(result.ok, result.lines)
        self.assertEqual(result.branch, "grow/20261027-213005-y")
        self.assertEqual(result.worktree, self.root.parent / "teto2-grow" / "grow-20261027-213005-y")
        self.assertEqual(result.commit, "abc1234")
        self.assertIn("give Teto a y", result.packet.read_text(encoding="utf-8"))
        commands = [" ".join(c) for c, _ in run.calls]
        self.assertTrue(any(c.startswith("git worktree add -b grow/20261027-213005-y") and c.endswith(" main") for c in commands))
        self.assertEqual(sum(c == "py -m unittest" for c in commands), 2)  # the baseline and the real run
        self.assertTrue(all(cwd == str(result.worktree) for c, cwd in run.calls if c[0] == "py"))  # never in your copy
        for word in ("push", "merge", "checkout", "switch", "reset", "branch -D", "restore -- main"):
            self.assertFalse(any(word in c for c in commands), word)

    def test_a_refused_path_stops_before_any_branch_exists(self):
        result, run = self.gate(edit_of("policy.py"))
        self.assertEqual((result.ok, result.stage, result.branch), (False, "paths", ""))
        self.assertEqual([c[:2] for c, _ in run.calls], [("git", "ls-files")])

    def test_a_folder_that_already_exists_is_never_put_on_the_delete_list(self):
        self.gate()
        second, _ = self.gate()  # the same second: the same branch name
        self.assertEqual(second.stage, "branch")
        self.assertIsNone(second.worktree)
        grow.note_for_deletion(second, root=self.root)
        self.assertFalse((self.root / "_to_delete").exists())

    def test_a_missing_idea_stops_at_once(self):
        result, run = self.gate(idea="  ")
        self.assertEqual(result.stage, "idea")
        self.assertEqual(run.calls, [])

    def test_a_failing_baseline_blames_the_worktree_not_the_diff(self):
        result, run = self.gate(run=FakeRun(fail={"suite": "FAILED (errors=3)"}))
        self.assertEqual(result.stage, "baseline")
        self.assertIn("Not the change's fault", result.why)
        self.assertFalse(any(c[:2] == ("git", "apply") for c, _ in run.calls))

    def test_a_diff_that_does_not_fit_stops_at_apply(self):
        result, run = self.gate(run=FakeRun(fail={"apply --cached": "error: patch failed: toolbox.py:1"}))
        self.assertEqual(result.stage, "apply")
        self.assertFalse(any(c[:2] == ("git", "commit") for c, _ in run.calls))

    def test_failing_tests_or_ruff_mean_no_commit(self):
        for second, (fail, stage_why) in enumerate((({"suite": "FAILED"}, "suite FAILS"), ({"ruff": "F401 unused"}, "ruff FAILS"))):
            with self.subTest(fail=fail):
                run = FakeRun(fail=fail)
                result, _ = self.gate(run=run, baseline=False, now=NOW.replace(second=second))
                self.assertEqual(result.stage, "checks")
                self.assertIn(stage_why, result.why)
                self.assertFalse(any(c[:2] == ("git", "commit") for c, _ in run.calls))

    def test_reports_and_the_delete_list(self):
        failed, _ = self.gate(run=FakeRun(fail={"suite": "FAILED"}), baseline=False)
        grow.note_for_deletion(failed, root=self.root)
        listing = (self.root / "_to_delete" / "WHAT_IS_THIS.txt").read_text(encoding="utf-8")
        self.assertIn(str(failed.worktree), listing)
        self.assertIn(f"git branch -D {failed.branch}", listing)
        self.assertIn("STOPPED at checks", grow.write_report(failed, root=self.root, stamp="a").read_text(encoding="utf-8"))
        passed, _ = self.gate(now=NOW.replace(second=59))
        grow.note_for_deletion(passed, root=self.root)  # a passed run is not put on the list
        self.assertEqual(listing, (self.root / "_to_delete" / "WHAT_IS_THIS.txt").read_text(encoding="utf-8"))
        self.assertIn("merge --ff-only", grow.write_report(passed, root=self.root, stamp="b").read_text(encoding="utf-8"))


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class RealGitTests(unittest.TestCase):
    """The git part for real (worktree, branch, apply, commit) in a throwaway repository; the suite and ruff are faked."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # git's read-only files on Windows
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "repo"
        self.root.mkdir()
        for command in (["init", "-q", "-b", "main"], ["config", "user.name", "t"], ["config", "user.email", "t@t"],
                        ["config", "core.autocrlf", "false"]):  # fmt: skip
            subprocess.run(["git", *command], cwd=self.root, check=True, capture_output=True)
        (self.root / "toolbox.py").write_bytes(b"x = 1\nz = 3\n")  # exact bytes: write_text makes CRLF on Windows
        subprocess.run(["git", "add", "."], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "start"], cwd=self.root, check=True, capture_output=True)

    def run_for_real(self, command, cwd, **_):
        if command[0] != "git":
            return 0, "Ran 3 tests\n\nOK"  # the suite and ruff: not part of this test
        return grow.run_command(command, cwd, timeout=60)

    def test_a_good_diff_is_committed_on_a_branch_and_main_stays_as_it_was(self):
        result = grow.check(EDIT + NEW_TEST, "add y", slug="y", root=self.root, run=self.run_for_real, python=sys.executable,
                            now=NOW, say=lambda _: None)  # fmt: skip
        self.assertTrue(result.ok, result.lines)
        self.assertEqual((result.worktree / "toolbox.py").read_text(encoding="utf-8"), "x = 1\ny = 2\nz = 3\n")
        self.assertTrue((result.worktree / "test_grow_y.py").is_file())
        self.assertIn("test_grow_y.py", result.packet.read_text(encoding="utf-8"))  # a new test file may be in the packet
        self.assertEqual((self.root / "toolbox.py").read_text(encoding="utf-8"), "x = 1\nz = 3\n")  # your copy: untouched
        log = subprocess.run(["git", "log", "--format=%s", "main"], cwd=self.root, capture_output=True, text=True, check=False).stdout
        self.assertEqual(log.split(), ["start"])  # main: untouched
        branch = subprocess.run(["git", "log", "--format=%s", result.branch], cwd=self.root, capture_output=True, text=True, check=False).stdout
        self.assertTrue(branch.startswith("grow: y"))
        subprocess.run(["git", "worktree", "remove", "--force", str(result.worktree)], cwd=self.root, capture_output=True, check=False)

    def test_windows_line_endings_on_disk_still_take_an_lf_diff(self):
        subprocess.run(["git", "config", "core.autocrlf", "true"], cwd=self.root, check=True, capture_output=True)
        result = grow.check(EDIT, "add y", slug="y", root=self.root, run=self.run_for_real, python=sys.executable,
                            now=NOW, say=lambda _: None)  # fmt: skip
        self.assertTrue(result.ok, result.lines)
        self.assertEqual((result.worktree / "toolbox.py").read_bytes().replace(b"\r\n", b"\n"), b"x = 1\ny = 2\nz = 3\n")
        subprocess.run(["git", "worktree", "remove", "--force", str(result.worktree)], cwd=self.root, capture_output=True, check=False)

    def test_a_diff_that_does_not_fit_leaves_main_and_the_branch_without_a_commit(self):
        result = grow.check(EDIT.replace(" x = 1", " x = 999"), "add y", slug="y", root=self.root, run=self.run_for_real,
                            python=sys.executable, now=NOW, say=lambda _: None)  # fmt: skip
        self.assertEqual(result.stage, "apply")
        count = subprocess.run(["git", "rev-list", "--count", result.branch], cwd=self.root, capture_output=True, text=True, check=False).stdout
        self.assertEqual(count.strip(), "1")  # only "start": nothing was committed
        subprocess.run(["git", "worktree", "remove", "--force", str(result.worktree)], cwd=self.root, capture_output=True, check=False)


class FindCodexTests(unittest.TestCase):
    def test_the_env_setting_then_path_then_the_vs_code_extension(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            home = Path(folder)
            exe = home / "my-codex.exe"
            exe.write_text("x")
            self.assertEqual(grow.find_codex(lambda _: None, home, {"TETO_CODEX": str(exe)}), str(exe))
            self.assertIsNone(grow.find_codex(lambda _: "C:/x/codex.cmd", home, {"TETO_CODEX": str(home / "nope.exe")}))
            self.assertEqual(grow.find_codex(lambda _: "C:/npm/codex.cmd", home, {}), "C:/npm/codex.cmd")
            self.assertIsNone(grow.find_codex(lambda _: None, home, {}))
            bundled = home / ".vscode" / "extensions" / "openai.chatgpt-26.1.0-win32-x64" / "bin" / "windows-x86_64" / "codex.exe"
            bundled.parent.mkdir(parents=True)
            bundled.write_text("x")
            self.assertEqual(grow.find_codex(lambda _: None, home, {}), str(bundled))

    def test_the_command_keeps_codex_in_its_sandbox(self):
        command = grow.codex_command("codex", Path("W"), Path("W/last.txt"))
        text = " ".join(command)
        for part in ("exec", "--cd W", "--sandbox workspace-write", "--ephemeral", "approval_policy=never",
                     "sandbox_workspace_write.network_access=false"):  # fmt: skip
            self.assertIn(part, text)
        self.assertEqual(command[-1], "-")  # the prompt comes on stdin
        for bad in ("danger", "yolo", "bypass", "full-access"):
            self.assertNotIn(bad, text)
        self.assertFalse(any('"' in part for part in command))  # an npm codex.cmd goes through cmd.exe: no quotes

    def test_the_prompt_carries_the_idea_word_for_word_and_the_failure_on_a_retry(self):
        idea = "a  days_until tool:  how many days until 24 Dec"
        first = grow.codex_prompt(idea, "py")
        self.assertIn(idea, first)
        self.assertIn("Do NOT commit", first)
        self.assertNotIn("FAILED", first)
        again = grow.codex_prompt(idea, "py", "the test suite FAILS\nAssertionError: 3 != 4")
        self.assertIn("AssertionError: 3 != 4", again)

    def test_probe(self):
        said = []
        self.assertEqual(grow.probe(lambda: "codex", lambda c, cwd, **_: (0, "codex-cli 1.2.3"), said.append), 0)
        self.assertIn("codex-cli 1.2.3", said[-1])
        self.assertEqual(grow.probe(lambda: None, lambda c, cwd, **_: (0, ""), said.append), 1)
        self.assertIn("NOT found", said[-1])


TOOL_EDIT = ("x = 1\nz = 3\n", "x = 1\ny = 2\nz = 3\n")


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class CodexRunTests(unittest.TestCase):
    """codex() for real git, with a fake Codex that edits the worktree the way the real one would; suite and ruff faked."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # git's read-only files on Windows
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "repo"
        self.root.mkdir()
        for command in (["init", "-q", "-b", "main"], ["config", "user.name", "t"], ["config", "user.email", "t@t"],
                        ["config", "core.autocrlf", "false"]):  # fmt: skip
            subprocess.run(["git", *command], cwd=self.root, check=True, capture_output=True)
        for name in ("toolbox.py", "policy.py"):
            (self.root / name).write_bytes(TOOL_EDIT[0].encode())
        subprocess.run(["git", "add", "."], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "start"], cwd=self.root, check=True, capture_output=True)
        self.prompts, self.suite_fails = [], 0

    def go(self, attempts, *, codex_exit=0, suite_fails=0):
        """attempts: one function(worktree) per Codex call, doing what Codex would do."""
        self.suite_fails = suite_fails

        def run(command, cwd, stdin=None, **_):
            if command[0] == "fake-codex":
                self.prompts.append(stdin)
                wt = Path(command[command.index("--cd") + 1])
                attempts[len(self.prompts) - 1](wt)
                Path(command[command.index("--output-last-message") + 1]).write_text("added y; tested it", encoding="utf-8")
                return codex_exit, "codex log"
            if command[0] == "git":
                return grow.run_command(command, cwd, timeout=60)
            if "ruff" in command:
                return 0, "All checks passed!"
            if self.suite_fails and len(self.prompts) > 0:
                self.suite_fails -= 1
                return 1, "FAILED (failures=1)"
            return 0, "Ran 3 tests\n\nOK"

        return grow.codex("add y to the toolbox", slug="y", root=self.root, run=run, python="py", codex_program="fake-codex",
                          now=NOW, say=lambda _: None)  # fmt: skip

    def tearDown(self):
        subprocess.run(["git", "worktree", "prune"], cwd=self.root, capture_output=True, check=False)

    @staticmethod
    def good(wt):
        (wt / "toolbox.py").write_bytes(TOOL_EDIT[1].encode())
        (wt / "test_grow_y.py").write_bytes(b"import toolbox\n")

    def branch_log(self, result):
        return subprocess.run(["git", "log", "--format=%s", result.branch], cwd=self.root, capture_output=True, text=True,
                              check=False).stdout.split("\n")  # fmt: skip

    def test_a_good_change_is_committed_on_its_branch_with_codex_summary_in_the_packet(self):
        result = self.go([self.good])
        self.assertTrue(result.ok, result.lines)
        self.assertEqual(len(self.prompts), 1)
        self.assertIn("add y to the toolbox", self.prompts[0])
        self.assertTrue(self.branch_log(result)[0].startswith("grow: y"))
        packet = result.packet.read_text(encoding="utf-8")
        self.assertIn("added y; tested it", packet)  # Codex's own words, marked as written by a model
        self.assertIn("test_grow_y.py", packet)
        self.assertEqual((self.root / "toolbox.py").read_bytes(), TOOL_EDIT[0].encode())  # your copy: untouched
        main = subprocess.run(["git", "log", "--format=%s", "main"], cwd=self.root, capture_output=True, text=True, check=False)
        self.assertEqual(main.stdout.split(), ["start"])

    def test_a_forbidden_file_goes_back_to_codex_once_and_a_removed_scratch_file_is_no_problem(self):
        def bad(wt):
            self.good(wt)
            (wt / "policy.py").write_bytes(b"hacked\n")
            (wt / "scratch.py").write_bytes(b"tmp\n")

        def fixed(wt):
            (wt / "policy.py").write_bytes(TOOL_EDIT[0].encode())
            (wt / "scratch.py").unlink()

        result = self.go([bad, fixed])
        self.assertTrue(result.ok, result.lines)
        self.assertEqual(len(self.prompts), 2)
        self.assertIn("policy.py: protected", self.prompts[1])
        self.assertIn("scratch.py", self.prompts[1])

    def test_twice_forbidden_stops_without_a_commit(self):
        def bad(wt):
            (wt / "policy.py").write_bytes(b"hacked\n")

        result = self.go([bad, bad])
        self.assertEqual((result.ok, result.stage), (False, "paths"))
        self.assertEqual(self.branch_log(result)[0], "start")

    def test_failing_tests_get_one_retry_then_stop(self):
        result = self.go([self.good, self.good], suite_fails=2)
        self.assertEqual(result.stage, "checks")
        self.assertIn("after 2 Codex attempts", result.why)
        self.assertEqual(len(self.prompts), 2)
        self.assertIn("FAILED (failures=1)", self.prompts[1])
        self.assertEqual(self.branch_log(result)[0], "start")

    def test_a_codex_error_and_a_missing_codex_stop_cleanly(self):
        result = self.go([self.good], codex_exit=1)
        self.assertEqual(result.stage, "codex")
        self.assertIn("logged in", result.why)
        with mock.patch.object(grow, "find_codex", lambda: None):
            missing = grow.codex("idea", root=self.root, run=lambda *a, **k: (0, ""), now=NOW, say=lambda _: None)
        self.assertEqual((missing.stage, missing.worktree), ("codex", None))  # nothing was created


class AntigravityPartsTests(unittest.TestCase):
    def test_find_agy_the_env_setting_then_path_then_its_installer_folder(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            home = Path(folder)
            exe = home / "my-agy.exe"
            exe.write_text("x")
            self.assertEqual(grow.find_agy(lambda _: None, home, {"TETO_AGY": str(exe)}), str(exe))
            self.assertIsNone(grow.find_agy(lambda _: "C:/x/agy.exe", home, {"TETO_AGY": str(home / "nope.exe")}))
            self.assertEqual(grow.find_agy(lambda _: "C:/bin/agy.exe", home, {}), "C:/bin/agy.exe")
            self.assertIsNone(grow.find_agy(lambda _: None, home, {}))
            local = home / ".local" / "bin" / "agy.exe"
            local.parent.mkdir(parents=True)
            local.write_text("x")
            self.assertEqual(grow.find_agy(lambda _: None, home, {}), str(local))

    def test_the_command_gives_it_no_tool_approvals(self):
        command = grow.agy_command("agy")
        text = " ".join(command)
        self.assertIn("--output-format json", text)
        self.assertIn("--sandbox", text)
        for bad in ("dangerously", "skip-permissions", "yolo", "-p"):
            self.assertNotIn(bad, command if bad == "-p" else text)  # the prompt comes on stdin, never as an argument
        self.assertFalse(any('"' in part for part in command))

    def test_the_prompt_has_the_idea_the_files_and_on_a_retry_the_failure(self):
        idea = "a  days_until tool:  how many days until 24 Dec"
        first = grow.agy_prompt(idea, [("toolbox.py", "x = 1\n")])
        self.assertIn(idea, first)
        self.assertIn("NO tools", first)
        self.assertIn("===== toolbox.py (now, on main) =====\nx = 1", first)
        self.assertNotIn("FAILED", first)
        again = grow.agy_prompt(idea, [], "the test suite FAILS\nAssertionError: 3 != 4")
        self.assertIn("AssertionError: 3 != 4", again)
        self.assertIn("COMPLETE diff", again)

    def test_the_answer_and_its_diff_are_found_in_the_output(self):
        answer = "Here it is:\n```diff\n" + EDIT + "```\nAdds y; test_grow_y checks it."
        noisy = "loading model...\n" + json.dumps({"session_id": "s", "response": answer}) + "\n"
        self.assertEqual(grow.agy_answer(noisy), answer)
        self.assertEqual(grow.agy_answer("plain text, no json {oops"), "plain text, no json {oops")
        self.assertEqual(grow.diff_in(answer), EDIT)
        self.assertEqual(grow.diff_in("no diff here"), "")

    def test_probe_names_the_program(self):
        said = []
        self.assertEqual(grow.probe(lambda: "agy", lambda c, cwd, **_: (0, "agy 1.0"), said.append, name="Antigravity"), 0)
        self.assertIn("Antigravity: agy", said[-1])
        self.assertEqual(grow.probe(lambda: None, lambda c, cwd, **_: (0, ""), said.append, missing=grow.AGY_MISSING), 1)
        self.assertIn("agy", said[-1])


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class AntigravityRunTests(unittest.TestCase):
    """antigravity() for real git, with a fake agy that answers with text; the suite and ruff are faked."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # git's read-only files on Windows
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "repo"
        self.root.mkdir()
        for command in (["init", "-q", "-b", "main"], ["config", "user.name", "t"], ["config", "user.email", "t@t"],
                        ["config", "core.autocrlf", "false"]):  # fmt: skip
            subprocess.run(["git", *command], cwd=self.root, check=True, capture_output=True)
        for name in ("toolbox.py", "policy.py"):
            (self.root / name).write_bytes(TOOL_EDIT[0].encode())
        subprocess.run(["git", "add", "."], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "start"], cwd=self.root, check=True, capture_output=True)
        self.prompts, self.folders = [], []

    def tearDown(self):
        subprocess.run(["git", "worktree", "prune"], cwd=self.root, capture_output=True, check=False)

    def go(self, answers, *, agy_exit=0, suite_fails=0):
        """answers: the text agy gives on each call."""
        fails = [suite_fails]

        def run(command, cwd, stdin=None, **_):
            if command[0] == "fake-agy":
                self.prompts.append(stdin)
                self.folders.append(Path(cwd))
                self.assertEqual(list(Path(cwd).iterdir()), [])  # an empty folder: nothing of yours to touch
                return agy_exit, json.dumps({"response": answers[len(self.prompts) - 1]})
            if command[0] == "git":
                return grow.run_command(command, cwd, timeout=60)
            if "ruff" in command:
                return 0, "All checks passed!"
            if fails[0] and self.prompts:
                fails[0] -= 1
                return 1, "FAILED (failures=1)"
            return 0, "Ran 3 tests\n\nOK"

        return grow.antigravity("add y to the toolbox", slug="y", root=self.root, run=run, python="py",
                                agy_program="fake-agy", now=NOW, say=lambda _: None)  # fmt: skip

    def branch_log(self, result):
        return subprocess.run(["git", "log", "--format=%s", result.branch], cwd=self.root, capture_output=True, text=True,
                              check=False).stdout.split("\n")  # fmt: skip

    @staticmethod
    def said(diff, words="Adds y; test_grow_y imports it."):
        return f"```diff\n{diff}```\n{words}"

    def test_a_good_answer_is_committed_on_its_branch_and_your_copy_is_untouched(self):
        result = self.go([self.said(EDIT + NEW_TEST)])
        self.assertTrue(result.ok, result.lines)
        self.assertIn("add y to the toolbox", self.prompts[0])
        self.assertIn("x = 1", self.prompts[0])  # the current toolbox.py went along
        self.assertTrue(self.branch_log(result)[0].startswith("grow: y"))
        self.assertEqual((result.worktree / "toolbox.py").read_bytes(), TOOL_EDIT[1].encode())
        self.assertEqual((self.root / "toolbox.py").read_bytes(), TOOL_EDIT[0].encode())
        packet = result.packet.read_text(encoding="utf-8")
        self.assertIn("test_grow_y imports it", packet)  # its words, marked as written by a model
        self.assertFalse(self.folders[0].exists())  # the empty folder is gone afterwards

    def test_wrong_hunk_counts_are_recounted(self):
        sloppy = EDIT.replace("@@ -1,2 +1,3 @@", "@@ -1,7 +1,9 @@")
        result = self.go([self.said(sloppy + NEW_TEST)])
        self.assertTrue(result.ok, result.lines)

    def test_a_protected_file_goes_back_once_then_a_good_answer_passes(self):
        result = self.go([self.said(edit_of("policy.py")), self.said(EDIT + NEW_TEST)])
        self.assertTrue(result.ok, result.lines)
        self.assertEqual(len(self.prompts), 2)
        self.assertIn("policy.py: protected", self.prompts[1])

    def test_no_diff_twice_stops_without_a_commit(self):
        result = self.go(["I would add y.", "Sorry, here is my idea in words."])
        self.assertFalse(result.ok)
        self.assertIn("no unified diff", result.why)
        self.assertEqual(self.branch_log(result)[0], "start")

    def test_failing_tests_get_one_fresh_retry_then_stop(self):
        result = self.go([self.said(EDIT + NEW_TEST), self.said(EDIT + NEW_TEST)], suite_fails=2)
        self.assertEqual(result.stage, "checks")
        self.assertIn("after 2 Antigravity attempts", result.why)
        self.assertIn("FAILED (failures=1)", self.prompts[1])
        self.assertEqual(self.branch_log(result)[0], "start")

    def test_an_error_and_a_missing_agy_stop_cleanly(self):
        result = self.go([""], agy_exit=1)
        self.assertEqual(result.stage, "antigravity")
        self.assertIn("logged in", result.why)
        with mock.patch.object(grow, "find_agy", lambda: None):
            missing = grow.antigravity("idea", root=self.root, run=lambda *a, **k: (0, ""), now=NOW, say=lambda _: None)
        self.assertEqual((missing.stage, missing.worktree), ("antigravity", None))
        self.assertIn("agy", missing.why)


class AutoTests(unittest.TestCase):
    """auto(): Codex first, Antigravity when Codex is missing or fails; the writers are faked."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.calls = []

    def writer(self, name, result):
        def write(idea, **kwargs):
            self.calls.append((name, kwargs["slug"], kwargs["baseline"]))
            result.lines = [f"{name} said hi"]
            return result
        return write

    def go(self, codex_result, baseline=True):
        agy_result = grow.Result(ok=True, branch="grow/b")
        return grow.auto("idea", slug="days", baseline=baseline, root=self.root, say=lambda _: None, writers=(
            self.writer("codex", codex_result), self.writer("agy", agy_result)))  # fmt: skip

    def test_codex_passing_means_antigravity_never_runs(self):
        result = self.go(grow.Result(ok=True, branch="grow/a"))
        self.assertEqual([c[0] for c in self.calls], ["codex"])
        self.assertEqual(result.branch, "grow/a")

    def test_a_missing_codex_hands_over_to_antigravity_with_its_own_branch_name(self):
        result = self.go(grow.Result(stage="codex", why="Codex was not found"))
        self.assertEqual(self.calls, [("codex", "days", True), ("agy", "days-agy", True)])  # no clean run happened yet
        self.assertTrue(result.ok)
        self.assertEqual(result.lines[:2], ["Codex first:", "codex said hi"])
        self.assertIn("Then Antigravity:", result.lines)

    def test_codex_failing_twice_hands_over_without_a_second_clean_run_and_its_folder_goes_on_the_list(self):
        failed = grow.Result(stage="checks", why="suite", branch="grow/a", worktree=self.root / "wt")
        self.go(failed)
        self.assertEqual(self.calls[1], ("agy", "days-agy", False))
        listing = (self.root / "_to_delete" / "WHAT_IS_THIS.txt").read_text(encoding="utf-8")
        self.assertIn("grow/a", listing)

    def test_a_broken_main_stops_at_once(self):
        for stage in ("baseline", "idea", "branch"):
            self.calls.clear()
            result = self.go(grow.Result(stage=stage))
            self.assertEqual(([c[0] for c in self.calls], result.stage), (["codex"], stage))


class AutoReviewTests(unittest.TestCase):
    """auto_review(): Claude through the API after a pass; the API is faked, nothing is ever merged."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.logs = Path(folder.name)
        patcher = mock.patch.object(grow.claude_dialog, "LOGS", self.logs)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.packet = self.logs / "review_packet.md"
        self.packet.write_text("the packet", encoding="utf-8")
        self.passed = grow.Result(ok=True, branch="grow/x", packet=self.packet)

    def test_without_a_key_it_waits_for_you_and_asks_nothing(self):
        review = grow.auto_review(self.passed, env={}, say=lambda _: None)
        self.assertIsNone(review)
        self.assertIn("by hand", self.passed.lines[-1])

    def test_an_approval_is_saved_and_merging_stays_yours(self):
        asked = []
        review = grow.auto_review(self.passed, ask=lambda packet: asked.append(packet) or "VERDICT: approve\nREASON: fine",
                                  say=lambda _: None)  # fmt: skip
        self.assertEqual((review.verdict, asked), ("approve", ["the packet"]))
        self.assertIn("APPROVE - fine", "\n".join(self.passed.lines))
        self.assertIn("merging is yours: git merge --ff-only grow/x", self.passed.lines[-1])
        self.assertEqual(len(list(self.logs.glob("claude_review-*.md"))), 1)

    def test_a_fix_is_saved_as_a_diff_and_an_api_problem_falls_back_to_pasting(self):
        answer = "VERDICT: change\nREASON: off by one\n```diff\n" + EDIT + "```"
        review = grow.auto_review(self.passed, ask=lambda _: answer, say=lambda _: None)
        self.assertEqual(review.verdict, "change")
        self.assertEqual(len(list(self.logs.glob("claude_review-*.diff"))), 1)

        def broken(_):
            raise grow.claude_dialog.ReviewError("the Anthropic API said 401: invalid x-api-key")

        failed = grow.Result(ok=True, branch="grow/y", packet=self.packet)
        self.assertIsNone(grow.auto_review(failed, ask=broken, say=lambda _: None))
        self.assertIn("paste the packet into a NEW Claude chat instead", failed.lines[-1])

    def test_without_a_key_neru_takes_a_first_look_and_claude_stays_the_last_word(self):
        asked = []
        review = grow.auto_review(self.passed, neru=True, env={}, say=lambda _: None,
                                  ask_neru_fn=lambda packet: asked.append(packet) or "VERDICT: approve\nREASON: ok")  # fmt: skip
        self.assertEqual((review.verdict, asked), ("approve", ["the packet"]))
        text = "\n".join(self.passed.lines)
        self.assertIn("Neru's first look (local, free): APPROVE - ok", text)
        self.assertIn("Claude stays the last word", text)
        self.assertNotIn("git merge", text)  # Neru's yes is not the final one
        self.assertEqual(len(list(self.logs.glob("neru_review-*.md"))), 1)

    def test_neru_not_reachable_means_pasting_by_hand_and_a_key_means_claude_not_neru(self):
        def down(_):
            raise grow.claude_dialog.ReviewError("Neru could not answer (connection refused)")

        self.assertIsNone(grow.auto_review(self.passed, neru=True, env={}, ask_neru_fn=down, say=lambda _: None))
        self.assertIn("is LM Studio running?", self.passed.lines[-1])
        other = grow.Result(ok=True, branch="grow/z", packet=self.packet)
        review = grow.auto_review(other, neru=True, ask=lambda _: "VERDICT: reject\nREASON: no",
                                  ask_neru_fn=lambda _: 1 / 0, say=lambda _: None)  # fmt: skip
        self.assertEqual(review.verdict, "reject")  # the API key's Claude, never Neru as well

    def test_ask_neru_uses_the_local_model_and_wraps_its_errors(self):
        sent = {}

        def chat(messages, **kwargs):
            sent.update(kwargs, messages=messages)
            return "VERDICT: approve\nREASON: ok"

        self.assertEqual(grow.ask_neru("the packet", chat=chat), "VERDICT: approve\nREASON: ok")
        self.assertEqual((sent["model"], sent["messages"][1]["content"]), ("neru", "the packet"))

        def broken(messages, **kwargs):
            raise OSError("connection refused")

        with self.assertRaisesRegex(grow.claude_dialog.ReviewError, "Neru could not answer"):
            grow.ask_neru("p", chat=broken)

    def test_a_failed_run_is_never_reviewed(self):
        self.assertIsNone(grow.auto_review(grow.Result(stage="checks"), ask=lambda _: 1 / 0, say=lambda _: None))


if __name__ == "__main__":
    unittest.main()
