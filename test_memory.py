"""test_memory.py - long-term memory in a temporary SQLite file.

Run with:  python -m unittest -v
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import memory


class MemoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sub" / "memory.sqlite3"
        self.store = memory.MemoryStore(self.path)
        self.addCleanup(self.store.close)

    def test_add_and_find_by_words(self):
        first, new = self.store.add("Dawid prefers short answers with an English summary", "preference")
        self.assertTrue(new)
        self.store.add("Teto runs on an RTX 4060 with 8 GB VRAM", "fact")
        found = self.store.search("how long should the answers be?")
        self.assertEqual([m.id for m in found], [first])
        self.assertEqual(found[0].kind, "preference")
        self.assertEqual(self.store.search("vram")[0].text, "Teto runs on an RTX 4060 with 8 GB VRAM")

    def test_nothing_matching_gives_nothing(self):
        self.store.add("I like techno")
        self.assertEqual(self.store.search("pizza recipes"), [])
        self.assertEqual(self.store.search("what is the"), [])  # only small words
        self.assertEqual(self.store.search(""), [])

    def test_the_same_text_again_is_not_a_second_memory(self):
        first, _ = self.store.add("Dawid prefers short answers")
        again, new = self.store.add("  dawid prefers SHORT answers!  ")
        self.assertEqual((again, new), (first, False))
        self.assertEqual(self.store.count(), 1)

    def test_it_survives_a_restart(self):
        self.store.add("voice comes last, in its own venv", "decision")
        self.store.close()
        reopened = memory.MemoryStore(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.search("venv")[0].kind, "decision")

    def test_secrets_are_refused(self):
        for text in (
            "my password is hunter2", "the api key is sk-abcdefghijklmnop1234", "card 4111 1111 1111 1111",
            "PL61 1090 1014 0000 0712 1981 2874", "my pin code is 1234", "ghp_abcdefghijklmnopqrstuvwxyz",
        ):  # fmt: skip
            with self.subTest(text=text), self.assertRaises(memory.MemoryProblem):
                self.store.add(text)
        self.assertEqual(self.store.count(), 0)
        self.assertFalse(memory.is_secret("I was born in 2008 and like techno"))

    def test_bad_input(self):
        for text, kind in (("", "note"), ("x" * (memory.MAX_TEXT + 1), "note"), ("ok", "gossip")):
            with self.subTest(kind=kind), self.assertRaises(memory.MemoryProblem):
                self.store.add(text, kind)

    def test_correct_and_delete(self):
        number, _ = self.store.add("Teto runs on an RTX 3060")
        fixed = self.store.update(number, "Teto runs on an RTX 4060")
        self.assertEqual(fixed.text, "Teto runs on an RTX 4060")
        self.assertEqual([m.id for m in self.store.search("4060")], [number])
        self.assertEqual(self.store.search("3060"), [])  # the index follows the change
        self.assertEqual(self.store.delete(number).id, number)
        self.assertEqual((self.store.count(), self.store.search("4060")), (0, []))
        with self.assertRaises(memory.MemoryProblem):
            self.store.get(number)
        with self.assertRaises(memory.MemoryProblem):
            self.store.delete(99)

    def test_a_correction_cannot_duplicate_another_memory_or_hold_a_secret(self):
        a, _ = self.store.add("one")
        self.store.add("two")
        with self.assertRaises(memory.MemoryProblem):
            self.store.update(a, "two")
        with self.assertRaises(memory.MemoryProblem):
            self.store.update(a, "password is 123")

    def test_search_words_are_never_read_as_search_syntax(self):
        self.store.add("the NEAR tower")
        for query in ('tower" OR "x', "near(tower", "tower*", "NOT tower", "a:b tower"):
            with self.subTest(query=query):
                self.assertEqual(len(self.store.search(query)), 1)

    def test_without_full_text_search_a_word_search_still_works(self):
        with mock.patch.object(memory.MemoryStore, "_make_index", lambda self: False):
            store = memory.MemoryStore(":memory:")
        store.add("Teto runs on an RTX 4060")
        store.add("I like techno and vocaloid")
        self.assertFalse(store.fts)
        self.assertEqual([m.text for m in store.search("techno music")], ["I like techno and vocaloid"])
        self.assertEqual(store.search("pizza"), [])

    def test_a_memory_line_shows_where_it_comes_from(self):
        number, _ = self.store.add("I like techno", "preference")
        self.assertRegex(self.store.get(number).line(), rf"^#{number} I like techno \(preference, saved \d{{4}}-\d\d-\d\d\)$")


if __name__ == "__main__":
    unittest.main()
