"""test_speech.py - what Teto reads aloud and how the speaking process is started (no sound is made here).

Run with:  python -m unittest -v
"""
import base64
import threading
import unittest

import speech


class SpeakableTests(unittest.TestCase):
    def test_smileys_and_pictures_are_not_read(self):
        self.assertEqual(speech.speakable("Nice one :) see you ;) xD <3"), "Nice one see you.")
        self.assertEqual(speech.speakable("Hello \U0001f600 there"), "Hello there.")

    def test_a_reply_of_only_smileys_is_nothing(self):
        self.assertEqual(speech.speakable(":) :D"), "")
        self.assertEqual(speech.speakable("   "), "")

    def test_markdown_and_bullets_are_dropped_but_words_stay(self):
        text = "# Title\n- **first** thing\n- `second` thing\n1. third"
        self.assertEqual(speech.speakable(text), "Title. first thing. second thing. third.")

    def test_a_hash_inside_a_word_stays(self):
        self.assertIn("C#", speech.speakable("I like C# a lot"))

    def test_code_blocks_become_one_short_sentence(self):
        spoken = speech.speakable("Try this:\n```python\nprint('x')\n```\nIt works.")
        self.assertNotIn("print", spoken)
        self.assertIn("code in the chat", spoken)
        self.assertIn("It works.", spoken)

    def test_links_are_not_spelled_out(self):
        spoken = speech.speakable("Look at https://example.com/a/b?x=1 now")
        self.assertNotIn("example", spoken)
        self.assertIn("a link", spoken)

    def test_a_colon_smiley_does_not_eat_the_scheme_or_a_time(self):
        self.assertIn("10:00", speech.speakable("At 10:00 we start"))

    def test_a_long_reply_is_cut_after_a_full_sentence(self):
        text = " ".join(f"This is sentence number {n}." for n in range(1, 60))
        spoken = speech.speakable(text, limit=200)
        self.assertLessEqual(len(spoken), 200)
        self.assertTrue(spoken.endswith("."))
        self.assertTrue(text.startswith(spoken))

    def test_one_endless_sentence_is_cut_at_a_word(self):
        spoken = speech.speakable("word " * 400, limit=100)
        self.assertLessEqual(len(spoken), 101)
        self.assertTrue(spoken.endswith("."))
        self.assertNotIn("wor.", spoken)

    def test_lines_get_a_pause(self):
        self.assertEqual(speech.speakable("first\nsecond"), "first. second.")


class ChatBodyTests(unittest.TestCase):
    def test_answers_of_the_three_voices(self):
        self.assertEqual(speech.chat_body("Teto > hello"), "hello")
        self.assertEqual(speech.chat_body("Miku>  use a list "), "use a list")
        self.assertEqual(speech.chat_body("neru > fix it > then run it"), "fix it > then run it")

    def test_everything_else_is_not_spoken(self):
        for line in ("You > hi", "(loading miku)", "[done] opened notepad", "[error] x > y", "Teto >", "no arrow"):
            self.assertIsNone(speech.chat_body(line), line)


class ScriptTests(unittest.TestCase):
    def test_the_text_travels_only_as_base64(self):
        text = "It's \"fine\"; $(calc) `whoami` & more é"
        program = speech.script(text)
        self.assertNotIn("calc", program)
        self.assertNotIn("whoami", program)
        encoded = program.split("FromBase64String('")[1].split("'")[0]
        self.assertEqual(base64.b64decode(encoded).decode("utf-8"), text)

    def test_a_voice_name_cannot_inject_code(self):
        program = speech.script("hi", voice="Zira'; Remove-Item *; '")
        self.assertNotIn("Remove-Item *", program.replace("RemoveItem", ""))
        self.assertNotIn(";", program.split("-like '")[1].split("'")[0])

    def test_no_voice_name_means_the_windows_default(self):
        self.assertNotIn("SelectVoice", speech.script("hi", voice=""))
        self.assertIn("SelectVoice", speech.script("hi", voice="Zira"))

    def test_rate_and_volume_stay_in_range(self):
        program = speech.script("hi", rate=99, volume=500)
        self.assertIn("$s.Rate = 10", program)
        self.assertIn("$s.Volume = 100", program)
        program = speech.script("hi", rate=-99, volume=-5)
        self.assertIn("$s.Rate = -10", program)
        self.assertIn("$s.Volume = 0", program)

    def test_the_command_is_an_encoded_powershell_call(self):
        argv = speech.command("hello", voice="Zira")
        self.assertEqual(argv[0], "powershell.exe")
        self.assertIn("-EncodedCommand", argv)
        program = base64.b64decode(argv[-1]).decode("utf-16-le")
        self.assertEqual(program, speech.script("hello", voice="Zira"))
        self.assertNotIn("hello", " ".join(argv[:-1]))


class FakeProc:
    """A speaking process that ends when finish() is called (or when it is killed)."""

    def __init__(self):
        self.returncode = None
        self.killed = False
        self._done = threading.Event()
        self.output = b""

    def poll(self):
        return self.returncode

    def communicate(self):
        self._done.wait(10)
        return self.output, None

    def finish(self, code=0, output=b""):
        self.returncode, self.output = code, output
        self._done.set()

    def kill(self):
        self.killed = True
        self.finish(-9)


class SpeakerTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.cond = threading.Condition()
        self.procs = []

    def emit(self, kind, event):
        with self.cond:
            self.events.append((kind, event))
            self.cond.notify_all()

    def popen(self, argv, **kwargs):
        self.argv = argv
        proc = FakeProc()
        self.procs.append(proc)
        return proc

    def speaker(self, **options):
        return speech.Speaker(self.emit, popen=self.popen, **options)

    def wait_for_events(self, count):
        with self.cond:
            self.assertTrue(self.cond.wait_for(lambda: len(self.events) >= count, 5), self.events)

    def test_it_speaks_and_reports_done(self):
        speaker = self.speaker()
        self.assertTrue(speaker.say("Hello :)"))
        self.assertTrue(speaker.speaking)
        base64.b64decode(self.argv[-1]).decode("utf-16-le")  # a real encoded program
        self.procs[0].finish()
        self.wait_for_events(1)
        self.assertEqual(self.events, [("speech", {"event": "done"})])
        self.assertFalse(speaker.speaking)

    def test_nothing_to_say_starts_nothing(self):
        speaker = self.speaker()
        self.assertFalse(speaker.say(":) :)"))
        self.assertEqual(self.procs, [])

    def test_a_failing_process_reports_its_last_line(self):
        speaker = self.speaker()
        speaker.say("Hello")
        self.procs[0].finish(1, b"first\nno voice installed\n")
        self.wait_for_events(1)
        self.assertEqual(self.events[0][1], {"event": "error", "message": "no voice installed"})

    def test_a_failing_process_without_output_still_says_something(self):
        speaker = self.speaker()
        speaker.say("Hello")
        self.procs[0].finish(5)
        self.wait_for_events(1)
        self.assertIn("code 5", self.events[0][1]["message"])

    def test_stop_kills_it_and_reports_nothing(self):
        speaker = self.speaker()
        speaker.say("Hello")
        self.assertTrue(speaker.stop())
        self.assertTrue(self.procs[0].killed)
        self.assertFalse(speaker.stop())
        self.procs[0]._done.wait(1)
        threading.Event().wait(0.2)
        self.assertEqual(self.events, [])

    def test_a_new_sentence_replaces_the_old_one_without_a_report(self):
        speaker = self.speaker()
        speaker.say("First")
        speaker.say("Second")
        self.assertTrue(self.procs[0].killed)
        self.assertFalse(self.procs[1].killed)
        threading.Event().wait(0.2)
        self.assertEqual(self.events, [])
        self.procs[1].finish()
        self.wait_for_events(1)
        self.assertEqual(self.events, [("speech", {"event": "done"})])

    def test_a_missing_powershell_is_an_error_event_not_a_crash(self):
        def broken(argv, **kwargs):
            raise FileNotFoundError("powershell.exe")

        speaker = speech.Speaker(self.emit, popen=broken)
        self.assertFalse(speaker.say("Hello"))
        self.assertEqual(self.events[0][1]["event"], "error")
        self.assertIn("powershell", self.events[0][1]["message"])

    def test_the_options_reach_the_program(self):
        speaker = self.speaker(voice="David", rate=3, volume=40)
        speaker.say("Hello")
        program = base64.b64decode(self.argv[-1]).decode("utf-16-le")
        self.assertIn("*David*", program)
        self.assertIn("$s.Rate = 3", program)
        self.assertIn("$s.Volume = 40", program)


if __name__ == "__main__":
    unittest.main()
