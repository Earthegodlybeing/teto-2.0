"""test_setup_voice.py - the voice setup script with a fake process runner (nothing is installed).

Run with:  python -m unittest -v
"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import setup_voice
import voice_core


class FakeRun:
    def __init__(self, found=("3.12",), failing=()):
        self.found = found
        self.failing = failing
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        if command[0] == "py":
            version = command[1][1:]
            ok = version in self.found
            return SimpleNamespace(returncode=0 if ok else 1, stdout=f"C:\\Python{version}\\python.exe\n" if ok else "")
        if any(word in " ".join(map(str, command)) for word in self.failing):
            return SimpleNamespace(returncode=1, stdout="")
        return SimpleNamespace(returncode=0, stdout="")


@mock.patch("builtins.print")  # the script talks to the person; the tests do not need to hear it
class SetupTests(unittest.TestCase):
    def test_find_python_prefers_312_then_311_then_313(self, _print):
        self.assertEqual(setup_voice.find_python(FakeRun(("3.13", "3.11"))), "C:\\Python3.11\\python.exe")
        self.assertEqual(setup_voice.find_python(FakeRun(("3.13", "3.12"))), "C:\\Python3.12\\python.exe")
        self.assertIsNone(setup_voice.find_python(FakeRun(())))

    def test_a_fresh_setup_creates_installs_downloads_and_lists_microphones(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            run = FakeRun()
            self.assertEqual(setup_voice.main([], run=run, root=Path(folder)), 0)
            text = [" ".join(map(str, call)) for call in run.calls]
            self.assertTrue(any("-m venv" in line for line in text))
            self.assertTrue(any("pip install" in line and "faster-whisper" in line and "sounddevice" in line for line in text))
            self.assertTrue(any("WhisperModel('base'" in line for line in text))
            self.assertTrue(any("--list-devices" in line for line in text))

    def test_an_existing_venv_is_not_created_again_and_the_model_can_be_chosen(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            python = voice_core.voice_python(folder)
            python.parent.mkdir(parents=True)
            python.write_text("")
            run = FakeRun()
            self.assertEqual(setup_voice.main(["--model", "small"], run=run, root=Path(folder)), 0)
            text = [" ".join(map(str, call)) for call in run.calls]
            self.assertFalse(any("-m venv" in line for line in text))
            self.assertTrue(any("WhisperModel('small'" in line for line in text))

    def test_no_suitable_python_is_a_clear_failure(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(setup_voice.main([], run=FakeRun(()), root=Path(folder)), 1)

    def test_a_failed_install_stops_before_the_model_download(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            run = FakeRun(failing=("pip install",))
            self.assertEqual(setup_voice.main([], run=run, root=Path(folder)), 1)
            self.assertFalse(any("WhisperModel" in " ".join(map(str, call)) for call in run.calls))


if __name__ == "__main__":
    unittest.main()
