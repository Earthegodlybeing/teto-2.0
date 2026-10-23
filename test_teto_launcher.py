"""test_teto_launcher.py - the double-click start and the app icon (Dawid 2026-10-23: "make an app icon in her
file to start it instantly? and create a shortcut")."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import teto_launcher

try:
    from PIL import Image
except ImportError:
    Image = None


class LauncherTests(unittest.TestCase):
    def test_a_quiet_start_writes_to_the_log_and_passes_the_arguments(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "teto_window.log"
            seen = []
            old = (sys.stdout, sys.stderr)
            original, teto_launcher.LOG = teto_launcher.LOG, log
            try:
                code = teto_launcher.main(["--live"], start=lambda argv: (seen.append(argv), print("window up"), 0)[2],
                                          quiet=True, alert=self.fail)  # fmt: skip
            finally:
                sys.stdout, sys.stderr = old
                teto_launcher.LOG = original
            self.assertEqual((code, seen), (0, [["--live"]]))
            text = log.read_text(encoding="utf-8")
            self.assertIn("Teto starts --live", text)
            self.assertIn("window up", text)

    def test_a_crash_is_logged_not_lost(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "teto_window.log"
            old = (sys.stdout, sys.stderr)
            original, teto_launcher.LOG = teto_launcher.LOG, log

            def broken(argv):
                raise RuntimeError("no PySide6")

            alerts = []
            try:
                code = teto_launcher.main([], start=broken, quiet=True, alert=alerts.append)  # never a real box
            finally:
                sys.stdout, sys.stderr = old
                teto_launcher.LOG = original
            self.assertEqual(code, 1)
            self.assertIn("could not start", alerts[0])
            self.assertIn("RuntimeError: no PySide6", log.read_text(encoding="utf-8"))

    def test_a_big_log_starts_over(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "x.log"
            log.write_text("old " * 100, encoding="utf-8")
            with teto_launcher.open_log(log, limit=10) as handle:
                handle.write("new")
            self.assertEqual(log.read_text(encoding="utf-8"), "new")
            with teto_launcher.open_log(log, limit=10_000) as handle:
                handle.write("+more")
            self.assertEqual(log.read_text(encoding="utf-8"), "new+more")


@unittest.skipIf(Image is None, "Pillow is not installed")
class IconTests(unittest.TestCase):
    def test_a_sticker_is_cropped_to_what_is_drawn_and_every_size_is_there(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "idle.png"
            picture = Image.new("RGBA", (400, 300), (0, 0, 0, 0))
            picture.paste((255, 0, 0, 255), (150, 100, 250, 200))
            picture.save(source)
            icon = teto_launcher.make_icon(source, Path(folder) / "out" / "teto.ico")
            with Image.open(icon) as made:
                self.assertEqual(set(made.info["sizes"]), {(s, s) for s in teto_launcher.ICON_SIZES})
                big = made.copy().convert("RGBA")
            self.assertEqual(big.getpixel((128, 128))[:3], (255, 0, 0))  # the red square fills the icon
            self.assertEqual(big.getpixel((2, 2))[0], 255)

    def test_without_a_picture_it_is_a_heart(self):
        with tempfile.TemporaryDirectory() as folder:
            icon = teto_launcher.make_icon(None, Path(folder) / "teto.ico")
            with Image.open(icon) as made:
                big = made.copy().convert("RGBA")
            self.assertGreater(big.getpixel((128, 140))[3], 0)  # the middle of the heart
            self.assertEqual(big.getpixel((128, 250))[3], 0)  # below its point

    def test_the_picture_is_found_in_the_theme_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(teto_launcher.icon_source(folder))
            Image.new("RGB", (8, 8)).save(Path(folder) / "thinking.png")
            self.assertEqual(teto_launcher.icon_source(folder).name, "thinking.png")
            Image.new("RGB", (8, 8)).save(Path(folder) / "idle.png")
            self.assertEqual(teto_launcher.icon_source(folder).name, "idle.png")
            Image.new("RGB", (8, 8)).save(Path(folder) / "icon.jpg")
            self.assertEqual(teto_launcher.icon_source(folder).name, "icon.jpg")


class ShortcutTests(unittest.TestCase):
    def test_what_the_shortcut_starts(self):
        env = teto_launcher.shortcut_env(root=Path("C:/dev/teto2"), icon=Path("C:/dev/teto2/data/theme/teto.ico"))
        self.assertEqual(env["TETO_NAME"], "Teto 2.0.lnk")
        self.assertTrue(env["TETO_ARGS"].startswith('"') and env["TETO_ARGS"].endswith('teto.pyw"'))
        self.assertEqual((env["TETO_DESKTOP"], env["TETO_START"]), ("1", "1"))
        live = teto_launcher.shortcut_env(live=True, desktop=False, start_menu=False, root=Path("C:/x"))
        self.assertEqual(live["TETO_NAME"], "Teto 2.0 (Live).lnk")
        self.assertTrue(live["TETO_ARGS"].endswith(" --live"))
        self.assertEqual((live["TETO_DESKTOP"], live["TETO_START"]), ("0", "0"))

    def test_make_shortcuts_reads_what_powershell_made(self):
        seen = []

        def run(cmd, **kw):
            seen.append((cmd, kw["env"]["TETO_NAME"]))
            return subprocess.CompletedProcess(cmd, 0, stdout="created: C:\\dev\\teto2\\Teto 2.0.lnk\ncreated: D\\Teto 2.0.lnk\n")

        made = teto_launcher.make_shortcuts({"TETO_NAME": "Teto 2.0.lnk"}, run=run)
        self.assertEqual(made, ["C:\\dev\\teto2\\Teto 2.0.lnk", "D\\Teto 2.0.lnk"])
        self.assertEqual(seen[0][0][:2], ["powershell", "-NoProfile"])

        def fails(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Access denied")

        with self.assertRaisesRegex(RuntimeError, "Access denied"):
            teto_launcher.make_shortcuts({}, run=fails)
