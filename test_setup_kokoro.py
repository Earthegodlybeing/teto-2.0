"""test_setup_kokoro.py - the one-time setup of the natural voice, with fake commands and a fake download.

Run with:  python -m unittest -v
"""
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import setup_kokoro


class FakeResponse(io.BytesIO):
    def __init__(self, data, length=True):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))} if length else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def done(code=0, out=""):
    return subprocess.CompletedProcess([], code, stdout=out, stderr="")


class FindPythonTests(unittest.TestCase):
    def test_the_first_supported_version_that_exists_wins(self):
        asked = []

        def probe(command, **kwargs):
            asked.append(command[1])
            return done(0, "C:\\Python312\\python.exe\n") if command[1] == "-3.12" else done(103)

        self.assertEqual(setup_kokoro.find_python(probe), "C:\\Python312\\python.exe")
        self.assertEqual(asked, ["-3.10", "-3.11", "-3.12"])  # never 3.14: kokoro-onnx does not support it

    def test_no_launcher_or_no_python_means_none(self):
        def no_launcher(command, **kwargs):
            raise FileNotFoundError("py")

        self.assertIsNone(setup_kokoro.find_python(no_launcher))
        self.assertIsNone(setup_kokoro.find_python(lambda command, **kwargs: done(103)))
        self.assertNotIn("3.14", setup_kokoro.VERSIONS)


class DownloadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def fetch(self, data, smallest=10, url="https://example.com/a.bin", **kwargs):
        target = self.folder / "voice_models" / "a.bin"
        with redirect_stdout(io.StringIO()):
            ok = setup_kokoro.download(url, target, smallest, opener=lambda *a, **k: FakeResponse(data, **kwargs))
        return ok, target

    def test_a_complete_download_is_kept(self):
        ok, target = self.fetch(b"x" * 100)
        self.assertTrue(ok)
        self.assertEqual(target.read_bytes(), b"x" * 100)
        self.assertEqual(list(target.parent.glob("*.part")), [])

    def test_a_download_without_a_length_header_still_works(self):
        ok, target = self.fetch(b"x" * 100, length=False)
        self.assertTrue(ok)
        self.assertTrue(target.is_file())

    def test_a_too_small_file_is_thrown_away(self):
        ok, target = self.fetch(b"<html>error page</html>", smallest=1000)
        self.assertFalse(ok)
        self.assertFalse(target.exists())
        self.assertEqual(list(target.parent.glob("*.part")), [])

    def test_only_https_is_downloaded(self):
        ok, target = self.fetch(b"x" * 100, url="http://example.com/a.bin")
        self.assertFalse(ok)
        self.assertFalse(target.exists())

    def test_a_network_error_leaves_nothing_behind(self):
        target = self.folder / "voice_models" / "a.bin"

        def broken(*args, **kwargs):
            raise OSError("no internet")

        with redirect_stdout(io.StringIO()):
            self.assertFalse(setup_kokoro.download("https://example.com/a.bin", target, 10, opener=broken))
        self.assertFalse(target.exists())
        self.assertEqual(list(target.parent.glob("*.part")), [])

    def test_have_file_needs_the_plausible_size(self):
        target = self.folder / "a.bin"
        self.assertFalse(setup_kokoro.have_file(target, 5))
        target.write_bytes(b"1234")
        self.assertFalse(setup_kokoro.have_file(target, 5))
        target.write_bytes(b"12345")
        self.assertTrue(setup_kokoro.have_file(target, 5))


class MainTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.commands = []
        self.fetched = []
        self.fail_on = None

    def run_command(self, command, cwd=None):
        self.commands.append([str(part) for part in command])
        text = " ".join(map(str, command))
        if "-m venv" in text:  # the fake "venv" creates the python the later steps use
            python = setup_kokoro.kokoro_python(self.root)
            python.parent.mkdir(parents=True)
            python.write_bytes(b"")
        return done(1 if self.fail_on and self.fail_on in text else 0)

    def fetch(self, url, target, smallest):
        self.fetched.append(url.rsplit("/", 1)[1])
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(b"x" * smallest)
        return True

    def main(self, probe=None, fetch=None):
        probe = probe or (lambda command, **kwargs: done(0, "C:\\Python310\\python.exe\n"))
        with redirect_stdout(io.StringIO()) as out:
            code = setup_kokoro.main([], run=self.run_command, probe=probe, root=self.root,
                                     fetch=fetch or self.fetch)  # fmt: skip
        return code, out.getvalue()

    def test_a_fresh_setup_builds_the_venv_installs_downloads_and_checks(self):
        code, _ = self.main()
        self.assertEqual(code, 0)
        steps = [" ".join(command) for command in self.commands]
        self.assertIn("-m venv", steps[0])
        self.assertIn("pip install --upgrade kokoro-onnx", steps[1])
        self.assertEqual(self.fetched, ["kokoro-v1.0.onnx", "voices-v1.0.bin"])
        self.assertIn("kokoro_worker.py --prepare", steps[2])

    def test_a_second_run_repairs_only_what_is_missing(self):
        self.main()
        self.commands.clear()
        self.fetched.clear()
        code, output = self.main()
        self.assertEqual(code, 0)
        self.assertEqual(self.fetched, [])  # the files are there
        self.assertIn("already there", output)
        self.assertFalse(any("-m venv" in " ".join(command) for command in self.commands))

    def test_no_supported_python_is_said_plainly(self):
        code, output = self.main(probe=lambda command, **kwargs: done(103))
        self.assertEqual(code, 1)
        self.assertIn("setup_rvc.py", output)
        self.assertEqual(self.commands, [])

    def test_a_failed_pip_install_stops_before_any_download(self):
        self.fail_on = "pip install"
        code, _ = self.main()
        self.assertEqual(code, 1)
        self.assertEqual(self.fetched, [])

    def test_a_failed_download_stops_before_the_check(self):
        code, _ = self.main(fetch=lambda url, target, smallest: False)
        self.assertEqual(code, 1)
        self.assertFalse(any("--prepare" in " ".join(command) for command in self.commands))

    def test_a_model_that_does_not_load_is_a_failure(self):
        self.fail_on = "--prepare"
        code, output = self.main()
        self.assertEqual(code, 1)
        self.assertIn("did not load", output)

    def test_the_download_addresses_are_the_projects_release_over_https(self):
        self.assertTrue(setup_kokoro.BASE_URL.startswith("https://github.com/thewh1teagle/kokoro-onnx/releases/"))
        self.assertEqual([name for name, _, _ in setup_kokoro.MODEL_FILES], ["kokoro-v1.0.onnx", "voices-v1.0.bin"])


if __name__ == "__main__":
    unittest.main()
