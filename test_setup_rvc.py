"""test_setup_rvc.py - the RVC setup script with a fake process runner (nothing is installed).

Run with:  python -m unittest -v
"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import setup_rvc


def yes(probe):
    return True


class FakeRun:
    def __init__(self, found=("3.10",), failing=(), appears_after_install=False,
                 signature="Valid|CN=Python Software Foundation, O=Python Software Foundation, C=US"):  # fmt: skip
        self.found = found
        self.failing = failing
        self.appears_after_install = appears_after_install
        self.signature = signature
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        if command[0] == "powershell":
            return SimpleNamespace(returncode=0, stdout=self.signature + "\n")
        if str(command[0]).endswith(".exe") and "python-3.10" in str(command[0]):
            if self.appears_after_install:
                self.found = ("3.10",)
            return SimpleNamespace(returncode=0, stdout="")
        if command[0] == "py":
            version = command[1][1:]
            ok = version in self.found
            return SimpleNamespace(returncode=0 if ok else 1, stdout=f"C:\\Python{version}\\python.exe\n" if ok else "")
        if any(word in " ".join(map(str, command)) for word in self.failing):
            return SimpleNamespace(returncode=1, stdout="")
        return SimpleNamespace(returncode=0, stdout="")


@mock.patch("builtins.print")
class SetupTests(unittest.TestCase):
    def test_only_python_310_will_do(self, _print):
        self.assertEqual(setup_rvc.find_python(FakeRun(("3.11", "3.10"))), "C:\\Python3.10\\python.exe")
        self.assertIsNone(setup_rvc.find_python(FakeRun(("3.11", "3.12", "3.13"))))

    def test_a_fresh_setup_creates_the_venv_and_installs_in_order(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            run, probe = FakeRun(), FakeRun()
            self.assertEqual(setup_rvc.main([], run=run, probe=probe, root=Path(folder), compiler=yes), 0)
            text = [" ".join(map(str, call)) for call in run.calls]
            order = [
                next(i for i, line in enumerate(text) if needle in line)
                for needle in ("-m venv", "pip==24.0", "torch==2.1.1+cu118", "rvc-python", "import torch, rvc_python")
            ]
            self.assertEqual(order, sorted(order))
            self.assertTrue(any("download.pytorch.org/whl/cu118" in line for line in text))
            self.assertTrue(any("numpy<2" in line for line in text))

    def fake_venv(self, folder, version):
        python = setup_rvc.rvc_python(folder)
        python.parent.mkdir(parents=True)
        python.write_text("")
        (Path(folder) / ".venv_rvc" / "pyvenv.cfg").write_text(f"home = C:\\x\nversion = {version}.4\n", encoding="utf-8")

    def test_an_existing_python_310_venv_is_not_created_again(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            self.fake_venv(folder, "3.10")
            run = FakeRun()
            self.assertEqual(setup_rvc.main([], run=run, probe=FakeRun(), root=Path(folder), compiler=yes), 0)
            self.assertFalse(any("-m venv" in " ".join(map(str, call)) for call in run.calls))

    def test_a_venv_made_with_another_python_is_rebuilt(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            self.fake_venv(folder, "3.11")
            run = FakeRun()
            self.assertEqual(setup_rvc.main([], run=run, probe=FakeRun(), root=Path(folder), compiler=yes), 0)
            self.assertTrue(any("-m venv --clear" in " ".join(map(str, call)) for call in run.calls))

    @staticmethod
    def download(url, target):
        Path(target).write_bytes(b"MZ" + b"x" * 100)

    def install(self, folder, **options):
        run = FakeRun((), appears_after_install=True, **options)  # the same fake finds Python and installs things
        with mock.patch.object(setup_rvc, "MIN_INSTALLER_BYTES", 50):
            code = setup_rvc.main([], run=run, probe=run, root=Path(folder), download=self.download, compiler=yes)
        return code, run

    def test_a_missing_python_310_is_downloaded_checked_installed_for_the_user_and_then_used(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            code, run = self.install(folder)
            self.assertEqual(code, 0)
            installer = next(c for c in run.calls if "python-3.10.11-amd64.exe" in str(c[0]))
            self.assertIn("InstallAllUsers=0", installer)
            self.assertIn("/quiet", installer)
            self.assertLess(
                next(i for i, c in enumerate(run.calls) if c[0] == "powershell"), run.calls.index(installer)
            )  # the signature is checked before the installer runs

    def test_an_installer_with_a_bad_signature_is_never_run(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            for signature in ("NotSigned|", "Valid|CN=Somebody Else", "HashMismatch|CN=Python Software Foundation"):
                code, run = self.install(folder, signature=signature)
                self.assertEqual(code, 1, signature)
                self.assertFalse(any("python-3.10.11-amd64.exe" in str(c[0]) for c in run.calls), signature)

    def test_a_tiny_download_is_not_run(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            run = FakeRun(())
            self.assertEqual(setup_rvc.main([], run=run, probe=run, root=Path(folder), download=self.download, compiler=yes), 1)
            self.assertFalse(any("python-3.10.11-amd64.exe" in str(c[0]) for c in run.calls))

    def test_a_failed_download_is_a_clear_failure(self, _print):
        def broken(url, target):
            raise OSError("no internet")

        with tempfile.TemporaryDirectory() as folder:
            run = FakeRun(())
            self.assertEqual(setup_rvc.main([], run=run, probe=run, root=Path(folder), download=broken, compiler=yes), 1)

    def test_no_suitable_python_is_a_clear_failure(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(setup_rvc.main([], run=FakeRun(), probe=FakeRun(()), root=Path(folder), compiler=yes), 1)

    def test_a_failed_torch_download_stops_before_rvc_python(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            run = FakeRun(failing=("torch==2.1.1",))
            self.assertEqual(setup_rvc.main([], run=run, probe=FakeRun(), root=Path(folder), compiler=yes), 1)
            self.assertFalse(any("rvc-python" in " ".join(map(str, call)) for call in run.calls))

    def test_a_failed_rvc_python_install_is_reported(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            run = FakeRun(failing=("rvc-python",))
            self.assertEqual(setup_rvc.main([], run=run, probe=FakeRun(), root=Path(folder), compiler=yes), 1)
            self.assertFalse(any("import torch, rvc_python" in " ".join(map(str, call)) for call in run.calls))


@mock.patch("builtins.print")
class BuildToolsTests(unittest.TestCase):
    @staticmethod
    def download(url, target):
        Path(target).write_bytes(b"MZ" + b"x" * 100)

    def run_main(self, folder, *, signature="Valid|CN=Microsoft Corporation, O=Microsoft Corporation, C=US", have=False,
                 installs=True):  # fmt: skip
        run = FakeRun(signature=signature)
        state = {"have": have}

        def compiler(probe):
            return state["have"]

        original = run.__call__

        def tracking(command, **kwargs):
            result = original(command, **kwargs)
            if command[0] == "powershell" and "Start-Process" in command[-1]:
                state["have"] = installs
            return result

        with mock.patch.object(setup_rvc, "MIN_BOOTSTRAPPER_BYTES", 50):
            code = setup_rvc.main([], run=tracking, probe=tracking, root=Path(folder), download=self.download,
                                  compiler=compiler)  # fmt: skip
        return code, run

    def test_with_a_compiler_nothing_is_downloaded(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            code, run = self.run_main(folder, have=True)
            self.assertEqual(code, 0)
            self.assertFalse(any("Start-Process" in str(c[-1]) for c in run.calls))

    def test_without_a_compiler_it_checks_the_signature_then_starts_the_installer_elevated(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            code, run = self.run_main(folder)
            self.assertEqual(code, 0)
            starts = [i for i, c in enumerate(run.calls) if c[0] == "powershell" and "Start-Process" in c[-1]]
            checks = [i for i, c in enumerate(run.calls) if c[0] == "powershell" and "Get-AuthenticodeSignature" in c[-1]]
            self.assertEqual(len(starts), 1)
            self.assertLess(checks[0], starts[0])
            command = run.calls[starts[0]][-1]
            self.assertIn("-Verb RunAs", command)
            self.assertIn("Microsoft.VisualStudio.Workload.VCTools", command)

    def test_an_installer_not_signed_by_microsoft_is_never_started(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            for signature in ("NotSigned|", "Valid|CN=Somebody Else", "HashMismatch|CN=Microsoft Corporation"):
                code, run = self.run_main(folder, signature=signature)
                self.assertEqual(code, 1, signature)
                self.assertFalse(any("Start-Process" in str(c[-1]) for c in run.calls), signature)

    def test_a_declined_admin_prompt_stops_before_pip_installs_rvc(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            code, run = self.run_main(folder, installs=False)
            self.assertEqual(code, 1)
            self.assertFalse(any("rvc-python" in " ".join(map(str, c)) for c in run.calls))

    def test_has_compiler_reads_vswhere(self, _print):
        with tempfile.TemporaryDirectory() as folder:
            vswhere = Path(folder) / "vswhere.exe"
            self.assertFalse(setup_rvc.has_compiler(FakeRun(), vswhere))  # Visual Studio is not installed at all
            vswhere.write_text("")
            self.assertTrue(setup_rvc.has_compiler(lambda command, **kw: SimpleNamespace(returncode=0, stdout="C:\\vs\n"), vswhere))
            self.assertFalse(setup_rvc.has_compiler(lambda command, **kw: SimpleNamespace(returncode=0, stdout=""), vswhere))


if __name__ == "__main__":
    unittest.main()
