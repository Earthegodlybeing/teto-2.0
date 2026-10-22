import json
import tempfile
import unittest
from pathlib import Path

import notifications
from notifications import Store, promises, relayed, split_relay


class SplitTests(unittest.TestCase):
    def test_no_tag_changes_nothing(self):
        self.assertEqual(split_relay("hey there :)"), ("hey there :)", None))

    def test_the_tag_is_removed_and_its_text_returned(self):
        clean, note = split_relay("Sure, I'll tell him! [[TELL_DAWID: Anna asks about Friday]]")
        self.assertEqual((clean, note), ("Sure, I'll tell him!", "Anna asks about Friday"))

    def test_the_tag_in_the_middle_and_other_spellings(self):
        for tag in ("[[tell dawid: x]]", "[[ TELL-DAWID : x ]]", "[[TELL_DAWID:x]]"):
            with self.subTest(tag):
                self.assertEqual(split_relay(f"a {tag} b"), ("a b", "x"))

    def test_a_cut_off_tag_is_removed_too(self):
        self.assertEqual(split_relay("ok then [[TELL_DAWID: she wants to"), ("ok then", "she wants to"))

    def test_an_empty_tag_still_counts(self):
        self.assertEqual(split_relay("ok [[TELL_DAWID]]"), ("ok", ""))

    def test_the_prompt_tag_is_a_tag(self):
        self.assertEqual(split_relay("x " + notifications.TAG)[0], "x")


class PromiseTests(unittest.TestCase):
    def test_usual_promises(self):
        for text in ("I'll tell Dawid!", "ok i will let Dawid know :)", "Let me ask Dawid about that",
                     "I'm gonna pass it on to Dawid", "Dawid will hear about this", "powiem Dawidowi",
                     "Przekażę to Dawidowi", "Mình sẽ nói với Dawid nhé", "I'll make sure Dawid knows"):
            with self.subTest(text):
                self.assertTrue(promises(text))

    def test_the_real_example_and_the_david_spelling(self):  # Dawid's Instagram screenshot, 2026-10-21
        self.assertTrue(promises("Fine, fine, I'll relay your dramatic demands to Dawid. Don't let your battery die :)"))
        for text in ("Okay okay, I'll tell David!", "I'll pass it on to David", "powiem Davidowi"):
            self.assertTrue(promises(text), text)
        self.assertFalse(promises("See ya :) Don't forget to actually charge it up this time tho."))

    def test_him_only_counts_when_the_friend_named_dawid(self):
        for text in ("I'll let him know when he is free", "Sure, I'll pass it on", "I'll tell him :)"):
            with self.subTest(text):
                self.assertFalse(promises(text))
                self.assertFalse(promises(text, "see you tomorrow"))
                self.assertTrue(promises(text, "Just tell David to msg me later"))
        self.assertFalse(promises("hello there", "Just tell David to msg me later"))

    def test_other_sentences_are_not_promises(self):
        for text in ("hi there", "Dawid is my favourite human", "You should tell Dawid yourself", "I won't tell Dawid",
                     "Dawid told me about you", ""):
            with self.subTest(text):
                self.assertFalse(promises(text))


class RelayedTests(unittest.TestCase):
    """The tag alone is not trusted (Miku put it on every reply, 2026-10-22)."""

    def test_a_bare_tag_with_a_junk_note_is_not_a_promise(self):
        for text, note in (("Damn? You okay? :)", "Ask if knoxy is alright"), ("No? Okay then :)", "keep it light"),
                           ("haha", "")):  # fmt: skip
            with self.subTest(text):
                self.assertFalse(relayed(text, note, "No"))

    def test_real_promises_pass(self):
        self.assertTrue(relayed("Sure, I'll pass it on", "Anna says hi"))
        self.assertTrue(relayed("Ok :)", "Anna wants Dawid to call her"))
        self.assertTrue(relayed("Dawid will hear it", ""))
        self.assertTrue(relayed("Ok, noted :)", "she asks him to call", "tell David to call me"))

    def test_without_a_tag_only_the_usual_sentences_count(self):
        self.assertTrue(relayed("Okay, I'll tell Dawid!", None))
        self.assertFalse(relayed("haha", None))


class StoreTests(unittest.TestCase):
    def stores(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return (Store(None), Store(Path(folder.name) / "data" / "n.jsonl"))

    def test_add_list_and_read(self):
        for store in self.stores():
            first = store.add("WhatsApp", "Anna", "ask Dawid?", "ok - by teto", "Anna asks something")
            second = store.add("Messenger", "Bo", "tell him hi", "ok", "Bo says hi")
            self.assertEqual([e["id"] for e in store.all()], [second["id"], first["id"]])  # newest first
            self.assertEqual(store.unread(), 2)
            store.mark_read([first["id"]])
            self.assertEqual(store.unread(), 1)
            self.assertEqual({e["chat"]: e["read"] for e in store.all()}, {"Anna": True, "Bo": False})
            store.mark_read()
            self.assertEqual(store.unread(), 0)

    def test_mark_all_does_not_cover_later_notifications(self):
        for store in self.stores():
            store.add("WhatsApp", "A", "x", "y", "n")
            store.mark_read()
            store.add("WhatsApp", "B", "x", "y", "n")
            self.assertEqual(store.unread(), 1)

    def test_delete_and_delete_read(self):
        for store in self.stores():
            a = store.add("WhatsApp", "A", "x", "y", "n")
            b = store.add("WhatsApp", "B", "x", "y", "n")
            c = store.add("WhatsApp", "C", "x", "y", "n")
            store.mark_read([a["id"]])
            store.delete([b["id"]])
            self.assertEqual([e["chat"] for e in store.all()], ["C", "A"])
            store.delete_read()
            self.assertEqual([e["id"] for e in store.all()], [c["id"]])

    def test_a_second_store_on_the_same_file_sees_it(self):  # the job writes, the GUI reads
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "n.jsonl"
        job, gui = Store(path), Store(path)
        self.assertEqual((gui.unread(), gui.signature()), (0, None))
        before = gui.signature()
        job.add("Instagram", "Cy", "x", "y", "n")
        self.assertEqual(gui.unread(), 1)
        self.assertNotEqual(gui.signature(), before)
        gui.mark_read()
        self.assertEqual(job.unread(), 0)

    def test_broken_lines_are_skipped(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "n.jsonl"
        store = Store(path)
        store.add("WhatsApp", "A", "x", "y", "n")
        with path.open("a", encoding="utf-8") as handle:
            handle.write("not json\n[1, 2]\n\"text\"\n{\"op\": \"add\"}\n{\"op\": \"read\", \"ids\": 5}\n")
        self.assertEqual([e["chat"] for e in store.all()], ["A"])

    def test_long_texts_are_cut_and_unicode_is_kept(self):
        store = Store(None)
        entry = store.add("WhatsApp", "Wiktoria Kotlarz", "ą" * 1000, "ok", "Mình sẽ nói")
        self.assertLessEqual(len(entry["they"]), notifications.MAX_TEXT)
        self.assertEqual(store.all()[0]["note"], "Mình sẽ nói")

    def test_a_long_log_is_compacted_by_a_delete(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "n.jsonl"
        store = Store(path)
        ids = [store.add("WhatsApp", f"c{n}", "x", "y", "n")["id"] for n in range(5)]
        store.mark_read([ids[0]])
        with mock_compact_after(3):
            store.delete([ids[1]])
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 5)  # 4 adds + 1 read, the delete is gone
        self.assertNotIn("delete", "".join(json.loads(line)["op"] for line in lines))
        self.assertEqual([(e["chat"], e["read"]) for e in store.all()], [("c4", False), ("c3", False), ("c2", False), ("c0", True)])


class mock_compact_after:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        self.old, notifications.COMPACT_AFTER = notifications.COMPACT_AFTER, self.lines

    def __exit__(self, *exc):
        notifications.COMPACT_AFTER = self.old


if __name__ == "__main__":
    unittest.main()
