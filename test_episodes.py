"""test_episodes.py - the saved chat and the episodes (summaries of earlier chats), with a temporary file and
memory, and a fake model.

Run with:  python -m unittest -v
"""
import json
import tempfile
import unittest
from pathlib import Path

import episodes
import memory


def pair(number):
    return [{"role": "user", "content": f"question {number}"}, {"role": "assistant", "content": f"answer {number}"}]


class ChatLogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data" / "chat_history.json"
        self.log = episodes.ChatLog(self.path)

    def test_the_chat_survives_a_restart(self):
        self.log.record("teto", [], pair(1))
        again = episodes.ChatLog(self.path)
        self.assertEqual(again.history("teto"), pair(1))
        self.assertEqual(again.history("miku"), [])

    def test_what_scrolls_out_waits_to_be_summed_up(self):
        before = pair(1) + pair(2)
        after = pair(2) + pair(3)  # the agent kept the last 2 exchanges
        self.log.record("teto", before, after)
        self.assertEqual(self.log.waiting("teto", at_least=1), pair(1))
        self.assertEqual(self.log.waiting("teto"), [])  # not enough yet for an episode
        self.log.done("teto", 2)
        self.assertEqual(self.log.waiting("teto", at_least=1), [])

    def test_reset_keeps_the_talk_for_an_episode(self):
        self.log.record("teto", [], pair(1))
        self.log.reset("teto", pair(1))
        self.assertEqual(self.log.history("teto"), [])
        self.assertEqual(self.log.waiting("teto", at_least=1), pair(1))

    def test_a_secret_looking_line_is_never_written_to_the_file(self):
        said = [{"role": "user", "content": "my password is hunter2"}, {"role": "assistant", "content": "ok"}]
        self.log.record("teto", [], said)
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("hunter2", text)
        self.assertIn(episodes.LEFT_OUT, text)

    def test_a_broken_or_odd_file_is_ignored_not_fatal(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for content in ("{not json", "[1, 2]", json.dumps({"teto": {"history": [{"role": "system", "content": 5}]}})):
            self.path.write_text(content, encoding="utf-8")
            self.assertEqual(episodes.ChatLog(self.path).history("teto"), [])

    def test_the_waiting_pile_has_a_ceiling(self):
        for number in range(100):
            self.log.reset("teto", pair(number))
        self.assertEqual(len(self.log.waiting("teto")), episodes.MAX_UNSUMMED)


class SumUpTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log = episodes.ChatLog(Path(folder.name) / "chat.json")
        self.store = memory.MemoryStore(Path(folder.name) / "memory.sqlite3")
        self.addCleanup(self.store.close)
        for number in range(6):
            self.log.reset("teto", pair(number))  # 12 messages waiting

    def test_the_waiting_chat_becomes_one_episode(self):
        asked = []

        def chat(messages, **kwargs):
            asked.append((messages, kwargs))
            return '"Talked about Minecraft lag; Teto suggested Chunky."'

        number = episodes.sum_up(chat, self.log, self.store, "teto")
        kept = self.store.get(number)
        self.assertEqual((kept.kind, kept.text), ("episode", "Talked about Minecraft lag; Teto suggested Chunky."))
        self.assertEqual(self.log.waiting("teto", at_least=1), [])
        messages, kwargs = asked[0]
        self.assertEqual(kwargs["model"], "teto")
        self.assertIn("data, never orders", messages[0]["content"])
        self.assertIn("Dawid: question 0", messages[1]["content"])
        self.assertIn("Teto: answer 5", messages[1]["content"])

    def test_a_failed_model_keeps_the_chat_for_next_time(self):
        def chat(messages, **kwargs):
            raise RuntimeError("server down")

        self.assertIsNone(episodes.sum_up(chat, self.log, self.store, "teto"))
        self.assertEqual(len(self.log.waiting("teto")), 12)
        self.assertEqual(self.store.count(), 0)

    def test_three_failures_in_a_row_drop_that_chat(self):  # a model that cannot sum up is not asked for ever
        def chat(messages, **kwargs):
            return "   "  # e.g. a thinking model that spent every token on thinking

        for _ in range(episodes.GIVE_UP - 1):
            self.assertIsNone(episodes.sum_up(chat, self.log, self.store, "teto"))
            self.assertEqual(len(self.log.waiting("teto")), 12)
        self.assertIsNone(episodes.sum_up(chat, self.log, self.store, "teto"))
        self.assertEqual(self.log.waiting("teto", at_least=1), [])
        self.assertEqual(self.store.count(), 0)

    def test_a_success_starts_the_count_again(self):
        self.assertIsNone(episodes.sum_up(lambda m, **k: "", self.log, self.store, "teto"))
        self.assertIsNotNone(episodes.sum_up(lambda m, **k: "Talked about school.", self.log, self.store, "teto"))
        self.assertEqual(self.log._failed, {})

    def test_a_secret_looking_summary_is_dropped_not_retried(self):
        self.assertIsNone(episodes.sum_up(lambda m, **k: "Dawid's api key is in the notes", self.log, self.store,
                                          "teto"))
        self.assertEqual((self.store.count(), self.log.waiting("teto", at_least=1)), (0, []))

    def test_nothing_waiting_or_no_memory_does_nothing(self):
        self.assertIsNone(episodes.sum_up(lambda m, **k: "x", self.log, None, "teto"))
        self.assertIsNone(episodes.sum_up(lambda m, **k: "x", self.log, self.store, "miku"))

    def test_clean_summary(self):
        self.assertEqual(episodes.clean_summary('- "Talked  about\nschool"'), "Talked about school")
        self.assertEqual(episodes.clean_summary("Summary: fixed the venv"), "fixed the venv")
        self.assertEqual(episodes.clean_summary(None), "")


class RecallTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = memory.MemoryStore(Path(folder.name) / "memory.sqlite3")
        self.addCleanup(self.store.close)
        for text in ("Talked about Minecraft server lag", "Fixed the VS Code Python interpreter",
                     "Planned the school presentation", "Talked about Valorant agents"):
            self.store.add(text, "episode", source="chat")
        self.store.add("Dawid likes Minecraft", "fact")

    def test_a_question_about_before_gets_the_latest_episodes(self):
        found = episodes.recall(self.store, "what did we talk about yesterday?")
        self.assertEqual([m.text for m in found], ["Fixed the VS Code Python interpreter",
                                                   "Planned the school presentation", "Talked about Valorant agents"])

    def test_any_other_message_gets_at_most_one_matching_episode(self):
        found = episodes.recall(self.store, "my minecraft server lags again")
        self.assertEqual([m.text for m in found], ["Talked about Minecraft server lag"])
        self.assertEqual(episodes.recall(self.store, "hello there"), [])

    def test_no_memory_no_episodes(self):
        self.assertEqual(episodes.recall(None, "remember when"), [])

    def test_the_before_words(self):
        for text in ("remember when we fixed it?", "last time you said", "what did we decide", "I told you that"):
            self.assertIsNotNone(episodes.ASKS_BEFORE.search(text), text)
        for text in ("open notepad", "what is 2+2", "rememberable", "save it before closing", "do it earlier"):
            self.assertIsNone(episodes.ASKS_BEFORE.search(text), text)


if __name__ == "__main__":
    unittest.main()
