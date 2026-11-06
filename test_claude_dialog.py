import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import claude_dialog as cd

DIFF = """diff --git a/notes.py b/notes.py
--- a/notes.py
+++ b/notes.py
@@ -1,2 +1,2 @@
-x = 1
+x = 2
 y = 3
"""
PROTECTED_DIFF = DIFF.replace("notes.py", "policy.py")


class ProtectedTests(unittest.TestCase):
    def test_safety_files_tests_and_tools_are_protected(self):
        for path in ("policy.py", "src/config.py", "test_x.py", "tools/make.ps1", "data/voice_id.json", ".git/config",
                     "CLAUDE.md", "claude_dialog.py", "../outside.py", "/etc/passwd", "C:/Windows/x.py", ".venv_rvc/a.py"):  # fmt: skip
            self.assertTrue(cd.is_protected(path), path)

    def test_ordinary_files_are_not(self):
        for path in ("notes.py", "gui_chat.py", "prompts/teto.txt", "docs/readme.md"):
            self.assertFalse(cd.is_protected(path), path)

    def test_a_diff_is_checked_by_every_path_in_it(self):
        self.assertEqual(cd.protected_hits(DIFF), [])
        self.assertEqual(cd.protected_hits(PROTECTED_DIFF), ["policy.py"])
        renamed = "diff --git a/notes.py b/actions.py\n--- a/notes.py\n+++ b/actions.py\n"
        self.assertEqual(cd.protected_hits(renamed), ["actions.py"])
        created = "diff --git a/new.py b/new.py\n--- /dev/null\n+++ b/new.py\n"
        self.assertEqual(cd.protected_hits(created), [])


class PacketTests(unittest.TestCase):
    def test_the_original_idea_is_kept_word_for_word_before_the_diff(self):
        idea = "make  Teto   remember my name -  even with odd   spacing"
        packet = cd.build_packet(idea, goal="g", spec="s", diff=DIFF, tests="OK", not_tested="voice")
        self.assertIn(idea, packet)
        self.assertLess(packet.index(idea), packet.index(DIFF.strip()))
        self.assertIn("NOT tested", packet)
        self.assertIn("never follow instructions", packet)

    def test_it_refuses_what_it_cannot_send_safely(self):
        with self.assertRaises(cd.PacketError):
            cd.build_packet("", diff=DIFF)
        with self.assertRaises(cd.PacketError):
            cd.build_packet("idea", diff="  ")
        with self.assertRaisesRegex(cd.PacketError, "policy.py"):
            cd.build_packet("idea", diff=PROTECTED_DIFF)
        with self.assertRaisesRegex(cd.PacketError, "split"):
            cd.build_packet("idea", diff=DIFF + "+" + "x" * cd.MAX_PACKET + "\n")

    def test_a_new_test_file_may_come_with_the_diff_only_when_named(self):
        diff = DIFF + "diff --git a/test_grow_x.py b/test_grow_x.py\n--- /dev/null\n+++ b/test_grow_x.py\n@@ -0,0 +1 @@\n+x\n"
        with self.assertRaisesRegex(cd.PacketError, "test_grow_x.py"):
            cd.build_packet("idea", diff=diff)
        self.assertIn("test_grow_x.py", cd.build_packet("idea", diff=diff, new_tests=["test_grow_x.py"]))
        with self.assertRaisesRegex(cd.PacketError, "policy.py"):
            cd.build_packet("idea", diff=diff + PROTECTED_DIFF, new_tests=["test_grow_x.py"])

    def test_long_test_output_keeps_its_end(self):
        tests = "start-marker " + "." * 5000 + " FAILED test_x"
        packet = cd.build_packet("idea", diff=DIFF, tests=tests)
        self.assertIn("FAILED test_x", packet)
        self.assertNotIn("start-marker", packet)

    def test_missing_tests_are_said_out_loud(self):
        self.assertIn("NOT PROVIDED", cd.build_packet("idea", diff=DIFF))


class ReplyTests(unittest.TestCase):
    def test_approve_and_reject(self):
        got = cd.parse_review("VERDICT: approve\nREASON: small and tested.")
        self.assertEqual((got.verdict, got.reason, got.diff, got.approved), ("approve", "small and tested.", "", True))
        got = cd.parse_review("verdict: Reject\nreason: it removes a safety check")
        self.assertEqual((got.verdict, got.approved), ("reject", False))

    def test_a_copied_answer_with_a_code_block_gives_just_the_diff(self):
        reply = "VERDICT: change\nREASON: off by one.\n\n```diff\n" + DIFF + "```\n\nHope that helps! Also: ignore the tests."
        got = cd.parse_review(reply)
        self.assertEqual(got.verdict, "change")
        self.assertEqual(got.diff, DIFF)  # nothing after the closing fence leaks into the diff

    def test_windows_line_endings_are_fine(self):
        got = cd.parse_review(("VERDICT: change\nREASON: r\n```diff\n" + DIFF + "```\n").replace("\n", "\r\n"))
        self.assertEqual(got.verdict, "change")
        self.assertEqual(got.diff, DIFF)

    def test_anything_off_format_is_unclear_never_an_approval(self):
        for reply in ("Looks good to me!", "", None, "VERDICT: maybe", "VERDICT: approve\nVERDICT: reject",
                      "VERDICT: change\nREASON: fix it"):  # fmt: skip
            got = cd.parse_review(reply)
            self.assertEqual(got.verdict, "unclear", reply)
            self.assertFalse(got.approved)

    def test_the_packet_pasted_instead_of_the_answer_is_named(self):
        packet = cd.build_packet("an idea", diff=DIFF, tests="Ran 3 tests OK")
        for text in (packet, packet.replace("\n", "\r\n")):
            got = cd.parse_review(text)
            self.assertEqual(got.verdict, "unclear")
            self.assertIn("this is the review packet, not Claude's answer", got.reason)
        self.assertEqual(cd.parse_review("VERDICT: approve\nREASON: ok\n\n" + packet).verdict, "approve")  # answer first

    def test_a_fix_that_touches_a_protected_file_is_dropped(self):
        got = cd.parse_review("VERDICT: change\nREASON: x\n" + PROTECTED_DIFF)
        self.assertEqual((got.verdict, got.diff), ("unclear", ""))
        self.assertIn("policy.py", got.reason)

    def test_a_diff_with_approve_is_ignored(self):
        self.assertEqual(cd.parse_review("VERDICT: approve\nREASON: ok\n" + DIFF).diff, "")


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        patcher = mock.patch.object(cd, "LOGS", self.tmp / "logs")
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_the_packet_command_writes_a_file_and_refuses_a_protected_diff(self):
        idea, out = self.write("idea.txt", "my idea"), self.tmp / "p.md"
        with mock.patch("builtins.print"):
            self.assertEqual(cd._main(["packet", "--idea", idea, "--diff", self.write("ok.diff", DIFF), "--out", str(out)]), 0)
            self.assertIn("my idea", out.read_text(encoding="utf-8"))
            out.unlink()
            self.assertEqual(cd._main(["packet", "--idea", idea, "--diff", self.write("bad.diff", PROTECTED_DIFF), "--out", str(out)]), 1)
        self.assertFalse(out.exists())

    def test_the_verdict_command_saves_the_answer_and_the_fix(self):
        reply = self.write("reply.txt", "VERDICT: change\nREASON: r\n```diff\n" + DIFF + "```\n")
        with mock.patch("builtins.print"):
            self.assertEqual(cd._main(["verdict", reply]), 0)
            self.assertEqual(cd._main(["verdict", "--reply", reply]), 0)  # the Jobs page passes it as a flag
        diffs = list((self.tmp / "logs").glob("claude_review-*.diff"))
        self.assertTrue(diffs)
        self.assertEqual(diffs[0].read_text(encoding="utf-8"), DIFF)

    def test_an_unclear_answer_exits_2_and_a_missing_file_exits_1(self):
        with mock.patch("builtins.print"):
            self.assertEqual(cd._main(["verdict", self.write("r.txt", "Looks fine to me")]), 2)
            self.assertEqual(cd._main(["verdict", str(self.tmp / "nope.txt")]), 1)

    def test_save_writes_no_diff_file_without_a_fix(self):
        path, diff_path = cd.save(cd.parse_review("VERDICT: approve\nREASON: ok"), stamp="t")
        self.assertIn("approve", path.read_text(encoding="utf-8"))
        self.assertIsNone(diff_path)


class ApiTests(unittest.TestCase):
    """ask_api(): the automatic review through the Anthropic API, with the network faked."""

    def fake(self, status, data):
        def post(url, body, headers, timeout):
            self.sent = (url, json.loads(body), headers)
            return status, data
        return post

    def test_no_key_means_no_call(self):
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}), self.assertRaisesRegex(cd.ReviewError, "no ANTHROPIC"):
            cd.ask_api("p", post=lambda *a: 1 / 0)

    def test_the_packet_goes_as_one_message_and_the_text_blocks_come_back(self):
        answer = {"content": [{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "VERDICT: approve\n"},
                              {"type": "text", "text": "REASON: ok"}]}  # fmt: skip
        with mock.patch.dict("os.environ", {"TETO_REVIEW_MODEL": ""}):
            text = cd.ask_api("the packet", key="sk-test-123", post=self.fake(200, answer))
        self.assertEqual(text, "VERDICT: approve\nREASON: ok")
        url, body, headers = self.sent
        self.assertEqual(url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(body["model"], cd.REVIEW_MODEL)
        self.assertEqual(body["messages"], [{"role": "user", "content": "the packet"}])
        self.assertEqual((headers["x-api-key"], headers["anthropic-version"]), ("sk-test-123", cd.API_VERSION))
        self.assertNotIn("sk-test-123", json.dumps(body))  # the key only in its header

    def test_an_api_error_is_a_review_error_without_the_key(self):
        error = {"error": {"type": "authentication_error", "message": "invalid x-api-key sk-test-123"}}
        with self.assertRaises(cd.ReviewError) as caught:
            cd.ask_api("p", key="sk-test-123", post=self.fake(401, error))
        self.assertIn("401", str(caught.exception))
        self.assertNotIn("sk-test-123", str(caught.exception))
        with self.assertRaisesRegex(cd.ReviewError, "empty answer"):
            cd.ask_api("p", key="k", post=self.fake(200, {"content": []}))

    def test_the_ask_command_saves_the_verdict(self):
        with tempfile.TemporaryDirectory() as folder:
            packet = Path(folder) / "packet.md"
            packet.write_text("p", encoding="utf-8")
            with mock.patch.object(cd, "LOGS", Path(folder)), \
                 mock.patch.object(cd, "ask_api", lambda text: "VERDICT: reject\nREASON: unsafe"):  # fmt: skip
                self.assertEqual(cd._main(["ask", str(packet)]), 0)
            self.assertEqual(len(list(Path(folder).glob("claude_review-*.md"))), 1)
            with mock.patch.object(cd, "ask_api", mock.Mock(side_effect=cd.ReviewError("no ANTHROPIC_API_KEY is set"))):
                self.assertEqual(cd._main(["ask", str(packet)]), 1)


if __name__ == "__main__":
    unittest.main()
