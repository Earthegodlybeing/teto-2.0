"""test_run_wiki_live.py - the runner starts the Teto browser like its desktop shortcut, only when needed.

Run with:  python -m unittest -v
"""
import tempfile
import unittest
from pathlib import Path

import config
import run_wiki_chibi
import run_wiki_live
import run_wiki_miku


class FakeBrowser:
    def __init__(self, answers):
        self.answers = list(answers)

    def is_up(self):
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


class RunnerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.local = Path(folder.name)
        exe = self.local / "Programs" / "Opera GX" / "opera.exe"
        exe.parent.mkdir(parents=True)
        exe.write_text("", encoding="utf-8")
        self.env = {"LOCALAPPDATA": str(self.local)}

    def test_the_command_is_the_shortcut_one(self):
        command = run_wiki_live.teto_browser_command(self.env)
        self.assertTrue(command[0].endswith("opera.exe"))
        self.assertIn(f"--user-data-dir={self.local / 'Teto2' / 'opera-profile'}", command)
        self.assertIn(f"--remote-debugging-port={config.BROWSER_PORT}", command)
        self.assertIn("--remote-debugging-address=127.0.0.1", command)  # this PC only
        self.assertIsNone(run_wiki_live.teto_browser_command({"LOCALAPPDATA": str(self.local / "none")}))

    def test_a_running_browser_is_not_started_again(self):
        started = []
        ok = run_wiki_live.ensure_teto_browser(FakeBrowser([True]), start=started.append, env=self.env)
        self.assertTrue(ok)
        self.assertEqual(started, [])

    def test_a_missing_browser_is_started_and_waited_for(self):
        started = []
        browser = FakeBrowser([False, False, True])
        ok = run_wiki_live.ensure_teto_browser(browser, start=started.append, sleep=lambda s: None, env=self.env)
        self.assertTrue(ok)
        self.assertEqual(len(started), 1)

    def test_it_gives_up_when_the_browser_never_answers(self):
        ok = run_wiki_live.ensure_teto_browser(FakeBrowser([False]), start=lambda c: None, sleep=lambda s: None,
                                               wait=1.0, env=self.env)  # fmt: skip
        self.assertFalse(ok)

    def test_the_miku_runner_runs_screen_and_baseline_on_miku_for_every_question(self):
        args = run_wiki_miku.DEFAULT
        self.assertEqual(args[args.index("--model") + 1], "miku")
        self.assertIn("--live", args)
        self.assertIn("--baseline", args)
        self.assertNotIn("--only", args)  # all of them

    def test_the_chibi_runner_uses_the_exact_chibi_id_for_every_question(self):
        args = run_wiki_chibi.DEFAULT
        self.assertEqual(args[args.index("--model") + 1], "chibi-miku")
        self.assertIn("--baseline", args)
        self.assertNotIn("--only", args)


if __name__ == "__main__":
    unittest.main()
