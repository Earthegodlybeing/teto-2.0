"""test_toolbox.py - the tool registry: inputs, permissions, timeouts, and each safe tool.

Run with:  python -m unittest -v
"""
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import memory
import toolbox


class RegistryTests(unittest.TestCase):
    def registry(self, **kwargs):
        slow = toolbox.Tool("slow", "sleeps", lambda: time.sleep(1), timeout=0.05)
        broken = toolbox.Tool("broken", "has a bug", lambda: 1 / 0)
        echo = toolbox.Tool("echo", "says it back", lambda text, times=1: text * times,
                          {"text": (str, True), "times": (int, False)})  # fmt: skip
        reader = toolbox.Tool("reader", "reads", lambda: "read", permission="read")
        return toolbox.Registry([slow, broken, echo, reader], allowed=kwargs.get("allowed", ("none", "read")),
                              disabled=kwargs.get("disabled", ()))  # fmt: skip

    def test_valid_inputs_run(self):
        result = self.registry().run("echo", {"text": "hi", "times": "3"})  # "3" from a command line is fine
        self.assertEqual((result.ok, result.output), (True, "hihihi"))
        self.assertGreaterEqual(result.seconds, 0)

    def test_invalid_inputs_never_reach_the_tool(self):
        registry = self.registry()
        for args, why in (
            ({}, "needs 'text'"), ({"text": "hi", "loud": True}, "does not take loud"),
            ({"text": 5}, "'text' must be str"), ({"text": "hi", "times": "x"}, "'times' must be int"),
            ({"text": "hi", "times": True}, "'times' must be int"),
        ):  # fmt: skip
            with self.subTest(args=args):
                result = registry.run("echo", args)
                self.assertFalse(result.ok)
                self.assertIn(why, result.error)
        self.assertIn("no tool called", registry.run("nope").error)
        self.assertIn("must be a dict", registry.run("echo", ["hi"]).error)

    def test_permissions_and_switches_come_from_config(self):
        self.assertIn("'read' permission", self.registry(allowed=("none",)).run("reader").error)
        self.assertIn("switched off", self.registry(disabled=("echo",)).run("echo", {"text": "x"}).error)
        self.assertNotIn("echo", [t.name for t in self.registry(disabled=("echo",)).available()])
        self.assertTrue(any("(switched off)" in line for line in self.registry(disabled=("echo",)).describe()))

    def test_a_slow_tool_times_out_and_a_broken_one_fails_without_crashing(self):
        slow = self.registry().run("slow")
        self.assertFalse(slow.ok)
        self.assertIn("longer than 0.05 s", slow.error)
        broken = self.registry().run("broken")
        self.assertFalse(broken.ok)
        self.assertIn("ZeroDivisionError", broken.error)
        self.assertEqual(broken.text(), f"[failed] {broken.error}")

    def test_two_tools_with_one_name_is_a_mistake(self):
        tool = toolbox.Tool("x", "x", lambda: "")
        with self.assertRaises(ValueError):
            toolbox.Registry([tool, tool])


class CalculatorTests(unittest.TestCase):
    def test_arithmetic(self):
        cases = {
            "2*(3+4)": "14", "2^10": "1024", "12 x 7": "84", "7 ÷ 2": "3.5", "0.1+0.2": "0.3", "-3 + +5": "2",
            "sqrt(16)": "4", "round(pi, 2)": "3.14", "17 // 5": "3", "17 % 5": "2", "0.15*80 =": "12",
            "2**100": "1267650600228229401496703205376", "2**300": "2.03703597633e+90",  # exact up to 60 digits
        }  # fmt: skip
        for expression, expected in cases.items():
            with self.subTest(expression=expression):
                self.assertEqual(toolbox.calculate(expression), expected)

    def test_anything_but_arithmetic_is_refused(self):
        for expression in ("__import__('os').system('x')", "open('f')", "x + 1", "[1, 2]", "'a' * 3", "1 if 1 else 2",
                           "sqrt(x=4)", "", "1" * 201, "9**9**9", "1/0", "sqrt(-1)", "1e308*10", "True + 1"):  # fmt: skip
            with self.subTest(expression=expression), self.assertRaises(toolbox.ToolProblem):
                toolbox.calculate(expression)


class TimeTests(unittest.TestCase):
    def test_the_time_says_the_day_and_zone(self):
        fixed = datetime(2026, 10, 14, 10, 53, tzinfo=timezone(timedelta(hours=2), "CEST"))
        self.assertEqual(toolbox.current_time(lambda: fixed), "Wednesday 14 October 2026, 10:53 (CEST)")


class FileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "project"
        outside = Path(folder.name) / "outside"
        for path, text in {
            "project/notes.md": "Teto likes techno\nsecond line",
            "project/src/app.py": "print('techno')",
            "project/.venv/lib.py": "techno inside the venv",
            "project/logs/run.log.txt": "techno in a log",
            "project/.env": "TOKEN=techno",
            "project/api_token.txt": "techno",
            "project/picture.png": "techno",
            "outside/private.txt": "techno outside",
        }.items():
            target = Path(folder.name) / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        self.outside = outside / "private.txt"
        self.roots = [self.root]

    def test_find_looks_in_allowed_text_files_only(self):
        found = toolbox.find_in_files("TECHNO", self.roots)
        self.assertEqual(found.splitlines(), ["notes.md:1: Teto likes techno", "src/app.py:1: print('techno')"])
        self.assertIn("nothing contains", toolbox.find_in_files("pizza", self.roots))
        with self.assertRaises(toolbox.ToolProblem):
            toolbox.find_in_files("x", self.roots)

    def test_read_stays_inside_the_folders_and_away_from_secrets(self):
        self.assertEqual(toolbox.read_file("notes.md", self.roots), "Teto likes techno\nsecond line")
        self.assertIn("techno", toolbox.read_file(str(self.root / "src" / "app.py"), self.roots))
        for path in ("../outside/private.txt", str(self.outside), ".env", "api_token.txt", ".venv/lib.py",
                     "logs/run.log.txt", "missing.md"):  # fmt: skip
            with self.subTest(path=path), self.assertRaises(toolbox.ToolProblem):
                toolbox.read_file(path, self.roots)
        with self.assertRaises(toolbox.ToolProblem):
            toolbox.read_file("picture.png", self.roots)  # not a text file

    @unittest.skipIf(os.name == "nt", "making links needs extra rights on Windows")
    def test_a_link_pointing_outside_is_not_followed(self):
        (self.root / "escape.txt").symlink_to(self.outside)
        with self.assertRaises(toolbox.ToolProblem):
            toolbox.read_file("escape.txt", self.roots)
        self.assertNotIn("outside", toolbox.find_in_files("techno", self.roots))

    def test_a_long_file_is_cut(self):
        (self.root / "long.txt").write_text("x" * 5000, encoding="utf-8")
        text = toolbox.read_file("long.txt", self.roots)
        self.assertTrue(text.endswith(f"(first {toolbox.MAX_READ_CHARS} of 5000 characters)"))


class MemoryToolTests(unittest.TestCase):
    def setUp(self):
        self.store = memory.MemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.registry = toolbox.build_registry(self.store, roots=[], allowed=("none", "read", "memory"), disabled=())

    def test_remember_recall_fix_forget(self):
        run = self.registry.run
        self.assertEqual(run("remember", {"text": "I like techno", "kind": "preference"}).output, "remembered as #1")
        self.assertEqual(run("remember", {"text": "i like TECHNO"}).output, "I already had that, as #1")
        self.assertIn("#1 I like techno (preference", run("recall", {"words": "techno"}).output)
        self.assertEqual(run("recall", {"words": "pizza"}).output, "nothing in my memory matches that")
        self.assertIn("I like techno and vocaloid", run("fix", {"number": "1", "text": "I like techno and vocaloid"}).output)
        self.assertIn("#1", run("memories").output)
        self.assertEqual(run("forget", {"number": 1}).output, "forgot #1: I like techno and vocaloid")
        self.assertEqual(run("memories").output, "my memory is empty")

    def test_memory_problems_are_failed_results(self):
        self.assertIn("password", self.registry.run("remember", {"text": "my password is x"}).error)
        self.assertIn("no memory #7", self.registry.run("forget", {"number": 7}).error)
        self.assertIn("kind must be", self.registry.run("remember", {"text": "x", "kind": "gossip"}).error)

    def test_without_a_store_there_are_no_memory_tools(self):
        names = [t.name for t in toolbox.build_registry(None, allowed=("none", "read", "memory"), disabled=()).available()]
        self.assertNotIn("remember", names)
        self.assertIn("calculator", names)


if __name__ == "__main__":
    unittest.main()
