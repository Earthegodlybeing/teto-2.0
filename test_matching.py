"""test_matching.py - name matching, using real taskbar names.

Run with:  python -m unittest -v
"""
import unittest

import matching
from matching import normalize_name, normalize_query, resolve
from screen import Element

TASKBAR = [
    "Start", "Search", "File Explorer pinned", "WhatsApp pinned",
    "LM Studio - 1 running window", "Show Hidden Icons", "Show Desktop",
    "Clock 8:07 AM 10/9/2026", "# general-chatting | 2D World (`O´) - Discord",
    "Rebuilding Teto 2.0 multi-agent AI system - Claude", "Close",
]  # fmt: skip


def elements(names, kind="Button"):
    return [
        Element(i, name, kind, (i * 10, 0, i * 10 + 8, 8))
        for i, name in enumerate(names, 1)
    ]


class NormalizeTests(unittest.TestCase):
    def test_name_noise_is_removed(self):
        self.assertEqual(normalize_name("File Explorer pinned"), "file explorer")
        self.assertEqual(normalize_name("LM Studio - 1 running window"), "lm studio")
        self.assertEqual(normalize_name("Clock 8:07 AM"), "clock 8 07 am")

    def test_query_stop_words(self):
        self.assertEqual(normalize_query("the File Explorer app"), "file explorer")
        self.assertEqual(normalize_query("the"), "the")  # never reduce to nothing


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.els = elements(TASKBAR)

    def best_name(self, query):
        result = resolve(query, self.els)
        self.assertEqual(result.status, "ok", query)
        return result.best.element.name

    def test_clear_winners(self):
        self.assertEqual(self.best_name("file explorer"), "File Explorer pinned")
        self.assertEqual(self.best_name("explorer"), "File Explorer pinned")
        self.assertEqual(self.best_name("whatsapp"), "WhatsApp pinned")
        self.assertEqual(self.best_name("lm studio"), "LM Studio - 1 running window")
        self.assertEqual(self.best_name("start"), "Start")
        self.assertEqual(self.best_name("the file explorer app"), "File Explorer pinned")
        self.assertEqual(self.best_name("clock"), "Clock 8:07 AM 10/9/2026")

    def test_words_inside_long_window_titles(self):
        self.assertIn("Discord", self.best_name("discord"))
        self.assertIn("Claude", self.best_name("claude"))

    def test_typos_are_tolerated(self):
        self.assertEqual(self.best_name("explrer"), "File Explorer pinned")

    def test_ambiguous_when_candidates_are_close(self):
        result = resolve("show", self.els)
        self.assertEqual(result.status, "ambiguous")
        self.assertEqual(
            {m.element.name for m in result.matches}, {"Show Hidden Icons", "Show Desktop"}
        )

    def test_none_when_nothing_matches(self):
        result = resolve("spotify", self.els)
        self.assertEqual(result.status, "none")
        self.assertIsNone(result.best)

    def test_exact_beats_longer_names(self):
        els = elements(["Claude", "New chat - Claude"])
        self.assertEqual(resolve("claude", els).best.element.name, "Claude")

    def test_kind_filter_and_empty_inputs(self):
        mixed = elements(["Address bar"], kind="Edit") + elements(["Reload"])
        self.assertEqual(resolve("address bar", mixed, kinds=("Button",)).status, "none")
        self.assertEqual(resolve("address bar", mixed, kinds=("Edit",)).status, "ok")
        self.assertEqual(resolve("", self.els).status, "none")
        self.assertEqual(resolve("start", elements(["", "  "])).status, "none")

    def test_scores_are_between_zero_and_one(self):
        for query in ("start", "xyz", "file", "a"):
            for element in self.els:
                value = matching.score(normalize_query(query), normalize_name(element.name))
                self.assertTrue(0.0 <= value <= 1.0)


class FillerWordTests(unittest.TestCase):
    """"tab", "button" and friends are dropped from requests, but not when they are the name."""

    BROWSER = ("New tab", "New chat - Claude", "Search tabs", "Close")

    def test_new_tab_is_not_confused_with_other_new_things(self):
        found = resolve("new tab", elements(self.BROWSER))
        self.assertEqual(found.status, "ok")
        self.assertEqual(found.best.element.name, "New tab")

    def test_filler_words_are_still_ignored_when_they_help(self):
        found = resolve("the close button", elements(self.BROWSER))
        self.assertEqual(found.best.element.name, "Close")
        found = resolve("open the search tabs button", elements(self.BROWSER))
        self.assertEqual(found.best.element.name, "Search tabs")



class SpelledAlikeTests(unittest.TestCase):
    """A match only by spelling is a guess: "click play" must not silently click "Pay now"."""

    def test_spelling_only_matches_are_marked(self):
        from matching import resolve
        for query, name in (("play", "Pay now"), ("send", "Spend 100 coins"), ("save", "Slave mode")):
            with self.subTest(query=query):
                found = resolve(query, elements([name, "Settings"]))
                self.assertEqual(found.status, "ok")  # still found, so it can be offered...
                self.assertTrue(found.best.fuzzy)  # ...but as a guess

    def test_real_name_matches_are_not_marked(self):
        from matching import resolve
        for query, names in (("start", ["Start"]), ("file explorer", ["File Explorer pinned"]),
                             ("play", ["Play (k)"]), ("explore", ["File Explorer pinned"])):  # fmt: skip
            with self.subTest(query=query):
                self.assertFalse(resolve(query, elements(names)).best.fuzzy)

if __name__ == "__main__":
    unittest.main()
