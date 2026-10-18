"""test_apps.py - finding installed apps by name, reading the list, and the /apps lines (nothing is really started).

Run with:  python -m unittest -v
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import apps
import config
import policy

NAMES = [
    "Spotify", "Visual Studio Code", "Notepad", "Microsoft Word", "Microsoft Excel", "Google Chrome",
    "Opera GX", "Calculator", "Discord", "File Explorer", "Windows PowerShell", "Uninstall Spotify",
]  # fmt: skip


def listing(names=NAMES):
    return [apps.App(name, f"id-{name}") for name in names]


class MatchTests(unittest.TestCase):
    def names(self, query, names=NAMES):
        found = apps.match(query, apps._clean(listing(names)))
        return found.status, [a.name for a in found.apps], found.fuzzy

    def test_whole_name_in_any_case(self):
        self.assertEqual(self.names("SPOTIFY"), ("ok", ["Spotify"], False))
        self.assertEqual(self.names("visual studio code"), ("ok", ["Visual Studio Code"], False))

    def test_aliases(self):
        self.assertEqual(self.names("vs code")[1], ["Visual Studio Code"])
        self.assertEqual(self.names("chrome")[1], ["Google Chrome"])
        self.assertEqual(self.names("calc")[1], ["Calculator"])

    def test_an_alias_that_matches_nothing_falls_back_to_the_words_as_said(self):
        # "opera" is an alias for "opera gx"; with plain Opera installed the words still work
        self.assertEqual(self.names("opera", ["Opera", "Notepad"])[1], ["Opera"])

    def test_a_word_of_the_name_is_enough_when_it_is_unique(self):
        self.assertEqual(self.names("excel")[1], ["Microsoft Excel"])

    def test_several_candidates_are_ambiguous_and_nothing_is_picked(self):
        status, found, _ = self.names("microsoft")
        self.assertEqual(status, "ambiguous")
        self.assertEqual(set(found), {"Microsoft Word", "Microsoft Excel"})

    def test_exact_beats_longer_names(self):
        self.assertEqual(self.names("blocks", ["Code", "Code Blocks"])[1], ["Code Blocks"])
        self.assertEqual(self.names("notepad", ["Notepad", "Notepad++"])[1], ["Notepad"])

    def test_a_spelling_alike_is_a_flagged_guess(self):
        self.assertEqual(self.names("spotfy"), ("ok", ["Spotify"], True))

    def test_nothing_close_is_none(self):
        self.assertEqual(self.names("weather widget")[0], "none")
        self.assertEqual(self.names("")[0], "none")

    def test_junk_entries_are_not_apps(self):
        cleaned = [a.name for a in apps._clean(listing())]
        self.assertNotIn("Uninstall Spotify", cleaned)
        self.assertNotEqual(self.names("uninstall spotify")[1], ["Uninstall Spotify"])  # never offered as an app

    def test_repeats_and_empty_targets_are_dropped(self):
        rows = [apps.App("Notepad", "a"), apps.App("notepad (x64)", "b"), apps.App("Empty", "")]
        self.assertEqual([a.name for a in apps._clean(rows)], ["Notepad"])


class ReadingTests(unittest.TestCase):
    def test_get_startapps_json_with_several_apps(self):
        text = json.dumps([{"Name": "Spotify", "AppID": "Spotify.exe"}, {"Name": "Ünïcode", "AppID": "x!App"}])
        self.assertEqual([a.name for a in apps.start_apps_from_json(text)], ["Spotify", "Ünïcode"])

    def test_get_startapps_json_with_a_single_app_is_an_object(self):
        found = apps.start_apps_from_json('{"Name":"Notepad","AppID":"notepad.exe"}')
        self.assertEqual([(a.name, a.target, a.kind) for a in found], [("Notepad", "notepad.exe", "appid")])

    def test_bad_json_is_an_app_error(self):
        for bad in ("", "not json", "5", '"x"'):
            with self.assertRaises(apps.AppError):
                apps.start_apps_from_json(bad)

    def test_rows_without_a_name_or_id_are_skipped(self):
        found = apps.start_apps_from_json('[{"Name":"A"},{"AppID":"b"},{"Name":"C","AppID":"c"},7]')
        self.assertEqual([a.name for a in found], ["C"])

    def test_shortcuts_are_the_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            sub = Path(folder, "Games")
            sub.mkdir()
            (sub / "Steam.lnk").write_text("")
            Path(folder, "Notes.txt").write_text("")
            Path(folder, "Paint.LNK").write_text("")
            found = apps.shortcut_list([folder])
            self.assertEqual(sorted(a.name for a in found), ["Paint", "Steam"])
            self.assertTrue(all(a.kind == "file" and a.target.startswith(folder) for a in found))

    def test_read_installed_falls_back_when_powershell_fails(self):
        fallback = [apps.App("Steam", "x.lnk", "file")]
        with (
            mock.patch.object(apps.sys, "platform", "win32"),
            mock.patch.object(apps, "_powershell_list", side_effect=FileNotFoundError("no powershell")),
            mock.patch.object(apps, "shortcut_list", return_value=fallback),
        ):
            self.assertEqual(apps.read_installed(), fallback)
        with (
            mock.patch.object(apps.sys, "platform", "win32"),
            mock.patch.object(apps, "_powershell_list", side_effect=subprocess.TimeoutExpired("p", 1)),
            mock.patch.object(apps, "shortcut_list", return_value=[]),
            self.assertRaises(apps.AppError),
        ):
            apps.read_installed()

    def test_not_windows_has_no_list(self):
        with mock.patch.object(apps.sys, "platform", "linux"), self.assertRaises(apps.AppError):
            apps.read_installed()


class StartTests(unittest.TestCase):
    def test_an_app_id_goes_to_explorer_without_a_shell(self):
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            apps.start_app(apps.App("Spotify", "SpotifyAB.Spotify_x!Spotify"))
        popen.assert_called_once_with(["explorer.exe", "shell:AppsFolder\\SpotifyAB.Spotify_x!Spotify"])

    def test_a_shortcut_goes_to_startfile(self):
        with mock.patch.object(apps.os, "startfile", create=True) as startfile:
            apps.start_app(apps.App("Steam", "C:\\Menu\\Steam.lnk", "file"))
        startfile.assert_called_once_with("C:\\Menu\\Steam.lnk")

    def test_os_errors_become_app_errors(self):
        with mock.patch.object(apps.subprocess, "Popen", side_effect=OSError("denied")), self.assertRaises(apps.AppError):
            apps.start_app(apps.App("X", "id"))


class IndexTests(unittest.TestCase):
    def make(self, names=("Spotify", "Notepad")):
        self.reads = 0
        self.now = 0.0
        self.names = list(names)

        def reader():
            self.reads += 1
            return listing(self.names)

        self.started = []
        return apps.AppIndex(reader=reader, starter=self.started.append, clock=lambda: self.now)

    def test_the_list_is_kept_for_a_while_then_read_again(self):
        index = self.make()
        index.find("spotify")
        index.find("notepad")
        self.assertEqual(self.reads, 1)
        self.now = config.APPS_CACHE_SECONDS + 1
        index.find("spotify")
        self.assertEqual(self.reads, 2)

    def test_a_new_app_is_found_after_a_short_wait_without_waiting_for_the_cache(self):
        index = self.make()
        self.assertEqual(index.find("discord").status, "none")
        self.names.append("Discord")
        self.now = 31
        self.assertEqual(index.find("discord").status, "ok")
        self.assertEqual(self.reads, 2)

    def test_a_miss_right_after_reading_does_not_read_again(self):
        index = self.make()
        index.find("nothing like it")
        index.find("nothing like it")
        self.assertEqual(self.reads, 1)

    def test_start_hands_the_app_to_the_starter(self):
        index = self.make()
        app = index.find("spotify").apps[0]
        index.start(app)
        self.assertEqual(self.started, [app])


class LinesTests(unittest.TestCase):
    def index(self, count=3):
        return apps.AppIndex(reader=lambda: listing([f"App {i:02d}" for i in range(count)] + ["Spotify"]))

    def test_off(self):
        self.assertEqual(apps.lines(None), ["(starting apps by name is off)"])

    def test_list_is_capped(self):
        text = apps.lines(self.index(50))[0]
        self.assertIn("51 installed apps", text)
        self.assertIn("and 11 more", text)
        self.assertNotIn("App 45", text)

    def test_one_name_says_what_it_would_start(self):
        self.assertEqual(apps.lines(self.index(), "spotify"), ["(would start: Spotify)"])
        self.assertIn("a guess", apps.lines(self.index(), "spotfy")[0])
        self.assertEqual(apps.lines(self.index(), "zzzz"), ["(no installed app matches 'zzzz')"])
        self.assertIn("matches several", apps.lines(self.index(), "app")[0])

    def test_an_unreadable_list_is_said_plainly(self):
        def broken():
            raise apps.AppError("PowerShell gave no app list")

        self.assertIn("couldn't read the app list", apps.lines(apps.AppIndex(reader=broken))[0])


class PolicyTests(unittest.TestCase):
    def test_plain_apps_run_by_themselves(self):
        for name in ("Spotify", "Notepad", "Discord", "Visual Studio Code", "Calculator"):
            self.assertTrue(policy.app_risk(name).auto, name)

    def test_shells_admin_tools_installers_and_password_managers_ask(self):
        for name in ("Windows PowerShell", "Command Prompt", "Registry Editor", "Task Scheduler", "Bitwarden",
                     "Windows Security", "Ubuntu", "Python 3.14 (64-bit)", "Windows Update"):  # fmt: skip
            self.assertFalse(policy.app_risk(name).auto, name)

    def test_a_guess_asks(self):
        self.assertFalse(policy.app_risk("Spotify", fuzzy=True).auto)

    def test_a_model_choice_needs_the_user_to_have_named_it(self):
        self.assertFalse(policy.app_risk("Spotify", goal="open my notes").auto)
        self.assertTrue(policy.app_risk("Spotify", goal="play lo-fi on spotify").auto)

    def test_auto_approve_off_asks_for_everything(self):
        with mock.patch.object(config, "AUTO_APPROVE_SAFE", False):
            self.assertFalse(policy.app_risk("Notepad").auto)


if __name__ == "__main__":
    unittest.main()
