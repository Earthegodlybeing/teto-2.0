"""test_automemory.py - the short notes Teto files into her memory by herself (no model, no browser).

Run with:  python -m unittest -v
"""
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

import automemory
import config
import memory


class ClipTests(unittest.TestCase):
    def test_short_text_stays_and_long_text_is_cut_on_one_line(self):
        self.assertEqual(automemory.clip("a  b\nc", 10), "a b c")
        cut = automemory.clip("word " * 50, 20)
        self.assertEqual(len(cut), 20)
        self.assertTrue(cut.endswith("…"))
        self.assertNotIn("\n", cut)


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.store = memory.MemoryStore(":memory:")
        self.addCleanup(self.store.close)

    def notes(self, kind=None):
        return [m for m in self.store.all() if kind is None or m.kind == kind]


class ChatTests(StoreTestCase):
    def test_an_answer_leaves_a_note_marked_as_automatic(self):
        number = automemory.remember_chat(self.store, "teto", "what is the best techno track", "Try Sandstorm :)")
        note = self.store.get(number)
        self.assertEqual(note.kind, "chat")
        self.assertTrue(note.is_auto)
        self.assertIn('Chat with Teto: Dawid said "what is the best techno track"', note.text)
        self.assertIn('she answered "Try Sandstorm :)"', note.text)
        self.assertEqual(note.source, "auto (chat with teto)")

    def test_a_bare_greeting_or_an_empty_answer_is_not_worth_a_note(self):
        self.assertIsNone(automemory.remember_chat(self.store, "teto", "hi", "hello"))
        self.assertIsNone(automemory.remember_chat(self.store, "teto", "what is the plan", ""))
        self.assertEqual(self.store.count(), 0)

    def test_long_texts_are_cut_and_still_fit_a_memory(self):
        number = automemory.remember_chat(self.store, "miku", "word " * 200, "answer " * 200)
        text = self.store.get(number).text
        self.assertLessEqual(len(text), memory.MAX_TEXT)
        self.assertIn("…", text)

    def test_the_same_chat_twice_is_one_note(self):
        first = automemory.remember_chat(self.store, "teto", "what is the plan today", "Nap.")
        second = automemory.remember_chat(self.store, "teto", "what is the plan today", "Nap.")
        self.assertEqual(first, second)
        self.assertEqual(self.store.count(), 1)

    def test_a_secret_is_never_filed(self):
        self.assertIsNone(automemory.remember_chat(self.store, "teto", "my password is hunter2 ok", "Noted"))
        self.assertIsNone(automemory.remember_chat(self.store, "teto", "pay with 4111 1111 1111 1111 now", "ok then"))
        self.assertEqual(self.store.count(), 0)

    def test_the_switch_and_a_missing_or_broken_store_are_harmless(self):
        with mock.patch.object(config, "MEMORY_AUTO_CHAT", False):
            self.assertIsNone(automemory.remember_chat(self.store, "teto", "what is the plan today", "Nap."))
        self.assertEqual(self.store.count(), 0)
        self.assertIsNone(automemory.remember_chat(None, "teto", "what is the plan today", "Nap."))
        with mock.patch.object(self.store, "add", side_effect=memory.sqlite3.OperationalError("disk I/O error")):
            self.assertIsNone(automemory.remember_chat(self.store, "teto", "what is the plan today", "Nap."))

    def test_the_oldest_automatic_notes_go_first_and_your_own_memories_stay(self):
        mine = self.store.add("Dawid likes techno", "preference")[0]
        with mock.patch.object(config, "MEMORY_AUTO_KEEP", 3):
            for n in range(6):
                automemory.remember_chat(self.store, "teto", f"question number {n} please", f"answer {n}")
        kept = self.notes("chat")
        self.assertEqual(len(kept), 3)
        self.assertIn("question number 5", kept[-1].text)
        self.assertNotIn("question number 0", " ".join(m.text for m in kept))
        self.assertEqual(self.store.get(mine).text, "Dawid likes techno")


class JobTests(StoreTestCase):
    def test_how_a_job_ended_in_words(self):
        self.assertEqual(automemory.job_entry("Tests", 0, 42, "all passed"), 'Job "Tests" ended ok after 42 s: all passed')
        self.assertEqual(automemory.job_entry("Tests", 1, 200, ""), 'Job "Tests" failed (exit 1) after 3 min')
        self.assertEqual(automemory.job_entry("Duel", -9, 5, "round 2", stopped=True),
                         'Job "Duel" was stopped by Dawid after 5 s: round 2')  # fmt: skip

    def test_the_last_non_empty_line_is_what_it_said_at_the_end(self):
        self.assertEqual(automemory.last_line("one\n\ntwo  words \n\n  \n"), "two words")
        self.assertEqual(automemory.last_line(""), "")

    def test_the_hook_files_a_note_when_a_job_ends(self):
        hook = automemory.job_hook(self.store, lambda job_id: {"ig": "Instagram"}[job_id])
        hook("ig", 0, 125, "sent 3\ndone: 3 message(s) sent\n", False)
        note = self.notes("job")[0]
        self.assertEqual(note.text, 'Job "Instagram" ended ok after 2 min: done: 3 message(s) sent')
        self.assertEqual(note.source, "auto (job ig)")

    def test_an_unknown_job_still_gets_a_note_and_the_switch_works(self):
        hook = automemory.job_hook(self.store, lambda job_id: {}[job_id])
        hook("mystery", 2, 1, "", False)
        self.assertIn('Job "mystery" failed (exit 2)', self.notes("job")[0].text)
        with mock.patch.object(config, "MEMORY_AUTO_JOBS", False):
            hook("mystery2", 0, 1, "", False)
        self.assertEqual(len(self.notes("job")), 1)

    def test_a_missing_store_is_harmless(self):
        automemory.job_hook(None, lambda job_id: job_id)("x", 0, 1, "", False)


def exchange(they, action="send", text="ok - by teto", title="Ola"):
    return {"title": title, "they": they, "action": action, "text": text}


class SocialTests(StoreTestCase):
    def test_only_the_apps_in_the_config_are_summarised(self):
        self.assertTrue(automemory.wants_social("Instagram"))
        self.assertFalse(automemory.wants_social("WhatsApp Web"))
        with mock.patch.object(config, "MEMORY_AUTO_SOCIAL", ("Instagram", "WhatsApp")):
            self.assertTrue(automemory.wants_social("WhatsApp Web"))
        with mock.patch.object(config, "MEMORY_AUTO_SOCIAL", ()):
            self.assertFalse(automemory.wants_social("Instagram"))

    def test_the_model_writes_the_very_short_note(self):
        asked = []

        def ask(messages):
            asked.append(messages)
            return '"They talked about Minecraft servers and asked Teto to join on Friday."'

        run = [exchange(automemory.START_MARK, text="Hi! I'm Teto - by teto"), exchange("want to play minecraft?"),
               exchange("friday ok?", text="sure :) - by teto")]  # fmt: skip
        number = automemory.remember_social(self.store, "Instagram", run, ask=ask, today="2026-10-18")
        note = self.store.get(number)
        self.assertEqual(note.kind, "social")
        self.assertEqual(note.text, "Instagram chat with Ola (2026-10-18): They talked about Minecraft servers and "
                                    "asked Teto to join on Friday.")  # fmt: skip
        prompt = " ".join(m["content"] for m in asked[0])
        self.assertIn("untrusted", prompt)
        self.assertIn("Ola: want to play minecraft?", prompt)
        self.assertIn("Teto: sure :)", prompt)
        self.assertNotIn("by teto", prompt)  # the signature is not part of the story
        self.assertNotIn("starting the chat", prompt)

    def test_without_a_model_a_plain_note_is_filed(self):
        run = [exchange("hey how are you"), exchange("any plans for friday?", text="Gaming. You? - by teto")]
        number = automemory.remember_social(self.store, "Instagram", run, ask=None, today="2026-10-18")
        text = self.store.get(number).text
        self.assertEqual(text, 'Instagram chat with Ola (2026-10-18): 2 of 2 messages answered. They last said '
                               '"any plans for friday?", Teto answered "Gaming. You?".')  # fmt: skip

    def test_a_model_that_fails_or_says_nothing_falls_back_to_the_plain_note(self):
        run = [exchange("hey how are you")]

        def broken(messages):
            raise OSError("LM Studio is not running")

        for ask in (broken, lambda messages: "", lambda messages: "ok"):
            self.store.close()
            self.store = memory.MemoryStore(":memory:")
            self.addCleanup(self.store.close)
            number = automemory.remember_social(self.store, "Instagram", run, ask=ask, today="2026-10-18")
            self.assertIn("1 of 1 messages answered", self.store.get(number).text)

    def test_a_run_where_she_only_said_hello_or_did_nothing(self):
        hello = [exchange(automemory.START_MARK, text="Hi! - by teto")]
        number = automemory.remember_social(self.store, "Instagram", hello, today="2026-10-18")
        self.assertIn("said hello, nobody had written yet", self.store.get(number).text)
        skipped = [exchange(automemory.START_MARK, action="skip")]
        self.assertIsNone(automemory.remember_social(self.store, "Instagram", skipped))
        self.assertIsNone(automemory.remember_social(self.store, "Instagram", []))
        self.assertEqual(self.store.count(), 1)

    def test_a_message_she_did_not_answer_is_said_so(self):
        run = [exchange("buy it here http://x.y", action="skip", text="")]
        number = automemory.remember_social(self.store, "Instagram", run, today="2026-10-18")
        self.assertIn("0 of 1 messages answered", self.store.get(number).text)
        self.assertIn("Teto did not answer", self.store.get(number).text)

    def test_other_apps_and_a_missing_store_file_nothing(self):
        run = [exchange("hey")]
        self.assertIsNone(automemory.remember_social(self.store, "WhatsApp Web", run))
        self.assertIsNone(automemory.remember_social(None, "Instagram", run))
        self.assertEqual(self.store.count(), 0)

    def test_the_note_is_short_and_a_secret_in_it_is_refused(self):
        long_run = [exchange("word " * 100, text="reply " * 100)]
        number = automemory.remember_social(self.store, "Instagram", long_run, ask=None, today="2026-10-18")
        self.assertLessEqual(len(self.store.get(number).text), 400)
        secret = [exchange("my password is hunter2")]
        self.assertIsNone(automemory.remember_social(self.store, "Instagram", secret, ask=lambda m: "they sent a password: hunter2"))

    def test_the_app_name_loses_its_web(self):
        self.assertEqual(automemory.app_name("WhatsApp Web"), "WhatsApp")
        self.assertEqual(automemory.app_name("Instagram"), "Instagram")


if __name__ == "__main__":
    unittest.main()


class SweepTests(StoreTestCase):
    def setUp(self):
        super().setUp()
        self.mine = self.store.add("Dawid likes techno music", "preference")[0]
        self.chat = self.store.add("Chat with Teto: Dawid said techno", "chat")[0]
        self.later = datetime.now(UTC) + timedelta(days=15)

    def test_unused_automatic_notes_go_after_two_weeks_and_your_own_memories_stay(self):
        gone = automemory.sweep(self.store, now=self.later)
        self.assertEqual([m.id for m in gone], [self.chat])
        self.assertEqual([m.id for m in self.store.all()], [self.mine])

    def test_nothing_goes_before_the_time_is_up(self):
        self.assertEqual(automemory.sweep(self.store, now=datetime.now(UTC) + timedelta(days=13)), [])

    def test_your_own_memories_can_be_made_to_expire_too(self):
        with mock.patch.object(config, "MEMORY_EXPIRE_DAYS_OWN", 14):
            gone = automemory.sweep(self.store, now=self.later)
        self.assertEqual({m.id for m in gone}, {self.mine, self.chat})
        self.assertEqual(self.store.count(), 0)

    def test_the_switch_can_turn_expiry_off(self):
        with mock.patch.object(config, "MEMORY_EXPIRE_DAYS_AUTO", 0):
            self.assertEqual(automemory.sweep(self.store, now=self.later), [])

    def test_no_store_or_a_broken_store_is_not_a_problem(self):
        self.assertEqual(automemory.sweep(None), [])
        self.store.close()
        self.assertEqual(automemory.sweep(self.store, now=self.later), [])

    def test_saving_a_note_also_forgets_old_ones(self):
        self.store._db.execute("UPDATE memories SET used = ?, updated = ? WHERE id = ?",
                               ("2020-01-01T00:00:00+00:00",) * 2 + (self.chat,))  # fmt: skip
        automemory.save(self.store, "job", "Job x ended ok", "auto")
        self.assertEqual([m.kind for m in self.store.all()], ["preference", "job"])
