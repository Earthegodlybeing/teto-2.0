"""test_settings.py - the Settings page's file: checking, saving, loading and applying (on a stand-in config).

Run with:  python -m unittest -v
"""
import json
import tempfile
import types
import unittest
from pathlib import Path

import config
import settings


def fake_config():
    """A copy of config.py's defaults, so the tests never change the real config module."""
    return types.SimpleNamespace(**{s.key: getattr(config, s.key) for s in settings.SETTINGS})


class DefinitionTests(unittest.TestCase):
    def test_every_setting_exists_in_config_and_its_default_fits(self):
        for setting in settings.SETTINGS:
            with self.subTest(setting.key):
                self.assertTrue(hasattr(config, setting.key))
                self.assertEqual(settings.check(setting, getattr(config, setting.key)), getattr(config, setting.key))
                self.assertIn(setting.section, settings.SECTIONS)
                self.assertIn(setting.when, settings.WHEN_TEXT)

    def test_names_are_unique(self):
        self.assertEqual(len(settings.BY_KEY), len(settings.SETTINGS))


class CheckTests(unittest.TestCase):
    def check(self, key, value):
        return settings.check(settings.BY_KEY[key], value)

    def test_numbers_stay_in_their_range(self):
        self.assertEqual(self.check("SPEAK_RATE", 3), 3)
        self.assertEqual(self.check("SPEAK_RATE", 3.0), 3)
        self.assertEqual(self.check("RVC_INDEX_RATE", 1), 1.0)
        for key, bad in (("SPEAK_RATE", 11), ("SPEAK_RATE", 2.5), ("SPEAK_VOLUME", -1), ("SPEAK_RATE", True),
                         ("SPEAK_RATE", "3"), ("RVC_INDEX_RATE", 1.5)):  # fmt: skip
            with self.subTest(key=key, bad=bad), self.assertRaises(settings.SettingsError):
                self.check(key, bad)

    def test_switches_must_be_on_or_off(self):
        self.assertIs(self.check("SPEAK", False), False)
        with self.assertRaises(settings.SettingsError):
            self.check("SPEAK", "yes")

    def test_choices_are_from_the_list(self):
        self.assertEqual(self.check("VOICE_LANGUAGE", "pl"), "pl")
        with self.assertRaises(settings.SettingsError):
            self.check("VOICE_LANGUAGE", "klingon")

    def test_sites_are_cleaned_and_checked(self):
        self.assertEqual(self.check("TRUSTED_SITES", " Instagram.com, https://www.youtube.com/ ,, instagram.com"),
                         ("instagram.com", "youtube.com"))  # fmt: skip
        self.assertEqual(self.check("TRUSTED_SITES", ""), ())
        self.assertEqual(self.check("TRUSTED_SITES", "bbc.co.uk, wp.pl"), ("bbc.co.uk", "wp.pl"))
        for bad in ("instagram", "evil.com/path?x", "javascript:alert(1)", "a b.com", ["x" * 300 + ".com"],
                    "co.uk", "com.pl"):  # fmt: skip  # an ending many sites share would trust all of them
            with self.subTest(bad=bad), self.assertRaises(settings.SettingsError):
                self.check("TRUSTED_SITES", bad)

    def test_text_is_one_short_line_and_an_empty_microphone_means_the_default(self):
        self.assertEqual(self.check("SPEAK_VOICE", "  Zira "), "Zira")
        self.assertEqual(self.check("SPEAK_VOICE", ""), "")
        self.assertIsNone(self.check("VOICE_DEVICE", "  "))
        self.assertIsNone(self.check("VOICE_DEVICE", None))
        for bad in ("line\nbreak", "x" * 200, 5):
            with self.subTest(bad=bad), self.assertRaises(settings.SettingsError):
                self.check("SPEAK_VOICE", bad)

    def test_multi_keeps_only_known_names_in_their_order(self):
        self.assertEqual(self.check("MEMORY_AUTO_SOCIAL", ["WhatsApp", "Instagram"]), ("Instagram", "WhatsApp"))
        self.assertEqual(self.check("MEMORY_AUTO_SOCIAL", ["Messenger", "WhatsApp"]), ("WhatsApp", "Messenger"))
        self.assertEqual(self.check("MEMORY_AUTO_SOCIAL", []), ())
        with self.assertRaises(settings.SettingsError):
            self.check("MEMORY_AUTO_SOCIAL", ["Telegram"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data" / "settings.json"
        self.module = fake_config()
        self.store = settings.Store(self.path, module=self.module)

    def test_only_changed_values_are_written(self):
        self.store.save({"SPEAK_RATE": 4, "SPEAK_VOLUME": self.module.SPEAK_VOLUME, "TRUSTED_SITES": "instagram.com"})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"SPEAK_RATE": 4,
                                                                             "TRUSTED_SITES": ["instagram.com"]})  # fmt: skip

    def test_a_bad_value_writes_nothing(self):
        with self.assertRaises(settings.SettingsError):
            self.store.save({"SPEAK_RATE": 4, "SPEAK_VOLUME": 400})
        self.assertFalse(self.path.exists())

    def test_saved_values_come_back_and_are_applied_at_start(self):
        self.store.save({"SPEAK_RATE": -3, "TRUSTED_SITES": ("youtube.com",), "VOICE_DEVICE": ""})
        module = fake_config()
        store = settings.Store(self.path, module=module)
        self.assertEqual(store.use_saved(), [])
        self.assertEqual((module.SPEAK_RATE, module.TRUSTED_SITES, module.VOICE_DEVICE), (-3, ("youtube.com",), None))
        self.assertEqual(store.defaults["SPEAK_RATE"], self.module.SPEAK_RATE)  # the defaults are remembered

    def test_a_broken_or_strange_file_never_stops_teto(self):
        self.path.parent.mkdir(parents=True)
        for text in ("{not json", "[1, 2]", ""):
            with self.subTest(text=text):
                self.path.write_text(text, encoding="utf-8")
                module = fake_config()
                notes = settings.Store(self.path, module=module).use_saved()
                self.assertTrue(notes)
                self.assertEqual(module.SPEAK_RATE, config.SPEAK_RATE)

    def test_unknown_and_bad_values_are_skipped_with_a_note_and_the_rest_applies(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"SPEAK_RATE": 99, "PASSWORD": "x", "SPEAK_VOLUME": 40}), encoding="utf-8")
        module = fake_config()
        notes = settings.Store(self.path, module=module).use_saved()
        self.assertEqual(module.SPEAK_VOLUME, 40)
        self.assertEqual(module.SPEAK_RATE, config.SPEAK_RATE)
        self.assertEqual(len(notes), 2)
        self.assertTrue(any("PASSWORD" in note for note in notes))

    def test_apply_says_what_really_changed(self):
        changed = self.store.apply({"SPEAK_RATE": self.module.SPEAK_RATE, "SPEAK_VOLUME": 10})
        self.assertEqual(changed, ["SPEAK_VOLUME"])
        self.assertEqual(self.module.SPEAK_VOLUME, 10)

    def test_without_a_path_nothing_is_written(self):
        store = settings.Store(None, module=self.module)
        self.assertEqual(store.save({"SPEAK_RATE": 2}), {"SPEAK_RATE": 2})
        self.assertEqual(store.load(), ({}, []))

    def test_going_back_to_the_default_removes_it_from_the_file(self):
        self.store.save({"SPEAK_RATE": 4})
        self.store.save({"SPEAK_RATE": self.module.SPEAK_RATE})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {})


if __name__ == "__main__":
    unittest.main()
