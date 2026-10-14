import types
import unittest

import run_checks


def done(code, out="", err=""):
    return types.SimpleNamespace(returncode=code, stdout=out, stderr=err)


class RunChecksTests(unittest.TestCase):
    def test_both_commands_run_in_order(self):
        seen = []
        ok, _ = run_checks.run(say=lambda _: None, runner=lambda cmd, **kw: seen.append(cmd[1:]) or done(0))
        self.assertTrue(ok)
        self.assertEqual(seen, [["-m", "unittest"], ["-m", "ruff", "check"]])

    def test_one_failure_fails_the_whole_check_but_both_still_run(self):
        codes = iter([1, 0])
        said = []
        ok, text = run_checks.run(say=said.append, runner=lambda cmd, **kw: done(next(codes), "out", "err"))
        self.assertFalse(ok)
        self.assertIn("SOMETHING FAILED (see above)", said)
        self.assertEqual(text.count("$ -m"), 2)


if __name__ == "__main__":
    unittest.main()
