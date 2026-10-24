"""test_setup_voice_id.py - teaching Teto Dawid's voice (2026-10-24), without pip, internet or a microphone."""
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
import setup_voice_id as svi


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()


class SetupVoiceIdTests(unittest.TestCase):
    def folder(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        python = root / ".venv_voice" / ("Scripts" if svi.voice_core.os.name == "nt" else "bin")
        python.mkdir(parents=True)
        (python / ("python.exe" if svi.voice_core.os.name == "nt" else "python")).write_text("")
        return root

    def test_without_the_voice_add_on_it_says_what_to_run(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("builtins.print") as said:
            self.assertEqual(svi.main([], root=folder), 1)
        self.assertIn("setup_voice.py", said.call_args.args[0])

    def test_install_only_installs_the_package_and_downloads_the_model_once(self):
        root = self.folder()
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            missing = cmd[1:3] == ["-c", "import sherpa_onnx"]
            return subprocess.CompletedProcess(cmd, 1 if missing else 0, stdout="", stderr="")

        body = b"x" * 1000
        with mock.patch.object(svi, "MODEL_BYTES", 1000), mock.patch("builtins.print"):
            code = svi.main(["--install"], run=run, root=root, opener=lambda url, timeout: Answer(body))
        self.assertEqual(code, 0)
        self.assertIn(svi.SHERPA, calls[1])
        self.assertEqual((root / config.VOICE_ID_MODEL).read_bytes(), body)

    def test_a_short_download_is_thrown_away(self):
        root = self.folder()
        target = root / "m.onnx"
        with mock.patch("builtins.print"):
            self.assertFalse(svi.download("u", target, opener=lambda url, timeout: Answer(b"x" * 10), expected=1000))
        self.assertFalse(target.exists())
        self.assertFalse(target.with_suffix(".onnx.part").exists())

    def test_a_failed_pip_stops_it(self):
        root = self.folder()

        def run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="no internet")

        with mock.patch("builtins.print") as said:
            self.assertEqual(svi.main([], run=run, root=root), 1)
        self.assertIn("no internet", said.call_args.args[0])
