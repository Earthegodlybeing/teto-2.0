"""test_testbrowser.py - how the test browser is found (no browser is started).

Run with:  python -m unittest -v
"""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

import testbrowser


class FindChromeTests(unittest.TestCase):
    def test_an_existing_path_in_the_variable_is_used(self):
        with mock.patch.dict(os.environ, {"TETO_TEST_CHROME": sys.executable}):
            self.assertEqual(testbrowser.find_chrome(), sys.executable)

    def test_a_wrong_path_is_reported_and_not_used(self):
        missing = os.path.join(os.path.dirname(sys.executable), "no-such-browser.exe")
        errors = io.StringIO()
        with mock.patch.dict(os.environ, {"TETO_TEST_CHROME": missing}), contextlib.redirect_stderr(errors):
            found = testbrowser.find_chrome()
        self.assertNotEqual(found, missing)
        self.assertIn("not a file", errors.getvalue())

    def test_windows_places_use_the_program_files_variables(self):
        env = {"ProgramFiles": r"C:\PF", "ProgramFiles(x86)": r"C:\PF86", "LOCALAPPDATA": r"C:\L"}
        with mock.patch.dict(os.environ, env, clear=True):
            places = testbrowser._windows_browsers()
        self.assertEqual(len(places), 5)
        self.assertTrue(any(p.endswith("msedge.exe") for p in places))
        self.assertTrue(any(p.endswith("chrome.exe") for p in places))

    def test_no_variables_means_no_windows_places(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(testbrowser._windows_browsers(), [])


if __name__ == "__main__":
    unittest.main()
