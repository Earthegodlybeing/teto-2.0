"""test_speech.py - what Teto reads aloud and how the speaking process is started (no sound is made here).

Run with:  python -m unittest -v
"""
import base64
import tempfile
import threading
import unittest
from pathlib import Path

import speech


class PiecesTests(unittest.TestCase):
    def test_a_short_text_is_one_piece(self):
        self.assertEqual(speech.pieces("Hello there. How are you?"), ["Hello there. How are you?"])

    def test_the_first_piece_is_short_and_the_rest_fill_up(self):
        text = "Hi! " + " ".join(f"Sentence number {n} is here." for n in range(30))
        parts = speech.pieces(text, first=40, size=120)
        self.assertLessEqual(len(parts[0]), 40)
        self.assertTrue(all(len(p) <= 120 for p in parts[1:]))
        self.assertTrue(all(p.endswith((".", "!")) for p in parts))
        self.assertEqual(" ".join(parts), " ".join(text.split()))

    def test_one_long_sentence_stays_whole(self):
        long = "word " * 80 + "end."
        self.assertEqual(speech.pieces(long.strip(), first=40, size=120), [" ".join(long.split())])

    def test_the_pieces_grow_so_the_next_is_ready_in_time(self):
        text = " ".join(f"This is sentence number {n}." for n in range(40))  # 28-29 characters each
        parts = speech.pieces(text, first=50, size=260)
        self.assertLessEqual(len(parts[0]), 50)
        self.assertLessEqual(len(parts[1]), 2 * len(parts[0]) + 30)
        self.assertGreater(len(parts[2]), len(parts[1]))  # growing ...
        self.assertTrue(all(len(p) <= 260 for p in parts))  # ... up to the most
        self.assertEqual(" ".join(parts), text)

    def test_a_long_first_sentence_is_cut_after_a_comma(self):
        text = ("Oh wow, that is honestly amazing, really the most amazing thing anyone told me all week long, and I "
                "mean it. Thanks!")
        parts = speech.pieces(text, first=30)
        self.assertEqual(parts[0], "Oh wow, that is honestly amazing,")
        self.assertEqual(" ".join(parts), text)

    def test_nothing_is_no_pieces(self):
        self.assertEqual(speech.pieces("   "), [])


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


class WaveAndPlayTests(unittest.TestCase):
    def test_no_wave_file_means_the_speakers(self):
        program = speech.script("hi")
        self.assertNotIn("SetOutputToWaveFile", program)
        self.assertNotIn("Dispose", program)

    def test_a_wave_file_is_written_and_closed(self):
        program = speech.script("hi", wav=r"C:\tmp\it's.wav")
        self.assertIn(r"$s.SetOutputToWaveFile('C:\tmp\it''s.wav')", program)
        self.assertLess(program.index("SetOutputToWaveFile"), program.index("$s.Speak"))
        self.assertLess(program.index("$s.Speak"), program.index("$s.Dispose()"))

    def test_the_player_plays_the_file_to_the_end(self):
        program = speech.play_script(r"C:\tmp\it's.wav")
        self.assertIn(r"System.Media.SoundPlayer('C:\tmp\it''s.wav')", program)
        self.assertIn("PlaySync", program)

    def test_the_play_command_is_an_encoded_powershell_call(self):
        argv = speech.play_command(r"C:\a.wav")
        self.assertEqual(argv[0], "powershell.exe")
        self.assertEqual(base64.b64decode(argv[-1]).decode("utf-16-le"), speech.play_script(r"C:\a.wav"))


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


class FakeConverter:
    def __init__(self, fail=None):
        self.fail = fail
        self.calls = []

    def convert(self, source, target):
        self.calls.append((str(source), str(target)))
        if self.fail:
            raise RuntimeError(self.fail)
        with open(target, "wb") as handle:
            handle.write(b"teto")


class TetoVoiceTests(unittest.TestCase):
    """Windows voice -> wave file -> converter -> player, with fakes for every process."""

    def setUp(self):
        self.events = []
        self.cond = threading.Condition()
        self.procs = []
        self.programs = []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def emit(self, kind, event):
        with self.cond:
            self.events.append((kind, event))
            self.cond.notify_all()

    def popen(self, argv, **kwargs):
        with self.cond:
            proc = FakeProc()
            self.procs.append(proc)
            self.programs.append(base64.b64decode(argv[-1]).decode("utf-16-le"))
            self.cond.notify_all()
        return proc

    def speaker(self, converter):
        return speech.Speaker(self.emit, popen=self.popen, converter=converter, work_dir=self.folder)

    def wait_for_procs(self, count):
        with self.cond:
            self.assertTrue(self.cond.wait_for(lambda: len(self.procs) >= count, 5), self.programs)

    def wait_for_events(self, count):
        with self.cond:
            self.assertTrue(self.cond.wait_for(lambda: len(self.events) >= count, 5), self.events)

    def quiet(self):
        threading.Event().wait(0.2)

    def test_the_teto_voice_is_written_converted_and_played(self):
        converter = FakeConverter()
        speaker = self.speaker(converter)
        self.assertTrue(speaker.say("Hello there"))
        self.wait_for_procs(1)
        self.assertIn("SetOutputToWaveFile", self.programs[0])
        self.assertNotIn("PlaySync", self.programs[0])
        self.procs[0].finish()
        self.wait_for_procs(2)
        target = converter.calls[0][1]
        self.assertIn(f"SoundPlayer('{target}')", self.programs[1])
        self.assertTrue(Path(target).is_file())
        self.assertTrue(speaker.speaking)
        self.procs[1].finish()
        self.wait_for_events(1)
        self.assertEqual(self.events, [("speech", {"event": "done"})])
        self.assertFalse(speaker.speaking)
        self.assertEqual(list(self.folder.iterdir()), [])  # the wave files are cleaned up

    def test_when_the_converter_cannot_the_plain_voice_is_played_and_said_once(self):
        converter = FakeConverter(fail="the real voice is still loading")
        speaker = self.speaker(converter)
        speaker.say("First one")
        self.wait_for_procs(1)
        self.procs[0].finish()
        self.wait_for_procs(2)
        source = converter.calls[0][0]
        self.assertIn(f"SoundPlayer('{source}')", self.programs[1])
        self.procs[1].finish()
        self.wait_for_events(2)
        self.assertEqual(self.events[0], ("speech", {"event": "fallback", "message": "the real voice is still loading"}))
        self.assertEqual(self.events[1], ("speech", {"event": "done"}))
        speaker.say("Second one")
        self.wait_for_procs(3)
        self.procs[2].finish()
        self.wait_for_procs(4)
        self.procs[3].finish()
        self.wait_for_events(3)
        self.assertEqual(self.events[2], ("speech", {"event": "done"}))  # no second fallback note

    def test_a_voice_that_cannot_write_is_an_error_and_nothing_is_converted(self):
        converter = FakeConverter()
        self.speaker(converter).say("Hello")
        self.wait_for_procs(1)
        self.procs[0].finish(1, b"line one\nno voice installed\n")
        self.wait_for_events(1)
        self.assertEqual(self.events, [("speech", {"event": "error", "message": "no voice installed"})])
        self.assertEqual(converter.calls, [])

    def test_a_player_that_fails_is_an_error(self):
        speaker = self.speaker(FakeConverter())
        speaker.say("Hello")
        self.wait_for_procs(1)
        self.procs[0].finish()
        self.wait_for_procs(2)
        self.procs[1].finish(1, b"no sound device")
        self.wait_for_events(1)
        self.assertEqual(self.events, [("speech", {"event": "error", "message": "no sound device"})])

    def test_stop_while_writing_ends_everything_quietly(self):
        converter = FakeConverter()
        speaker = self.speaker(converter)
        speaker.say("Hello")
        self.wait_for_procs(1)
        self.assertTrue(speaker.stop())
        self.assertTrue(self.procs[0].killed)
        self.quiet()
        self.assertEqual(self.events, [])
        self.assertEqual(converter.calls, [])
        self.assertEqual(len(self.procs), 1)
        self.assertFalse(speaker.stop())

    def test_stop_while_playing_kills_the_player_quietly(self):
        speaker = self.speaker(FakeConverter())
        speaker.say("Hello")
        self.wait_for_procs(1)
        self.procs[0].finish()
        self.wait_for_procs(2)
        self.assertTrue(speaker.stop())
        self.assertTrue(self.procs[1].killed)
        self.quiet()
        self.assertEqual(self.events, [])

    def test_a_new_sentence_replaces_the_old_one(self):
        speaker = self.speaker(FakeConverter())
        speaker.say("First")
        self.wait_for_procs(1)
        speaker.say("Second")
        self.assertTrue(self.procs[0].killed)
        self.wait_for_procs(2)
        self.procs[1].finish()
        self.wait_for_procs(3)
        self.procs[2].finish()
        self.wait_for_events(1)
        self.quiet()
        self.assertEqual(self.events, [("speech", {"event": "done"})])

    def test_nothing_to_say_starts_nothing(self):
        speaker = self.speaker(FakeConverter())
        self.assertFalse(speaker.say(":) :D"))
        self.quiet()
        self.assertEqual(self.procs, [])


class FakeSource:
    """Stands in for kokoro_client.KokoroClient: synthesize(text, target) writes a file or raises."""

    def __init__(self, fail=None, hold=None):
        self.fail = fail
        self.hold = hold  # a threading.Event the call waits for (to stop her while Kokoro is still working)
        self.calls = []

    def synthesize(self, text, target):
        self.calls.append((text, str(target)))
        if self.hold is not None:
            self.hold.wait(5)
        if self.fail:
            raise RuntimeError(self.fail)
        with open(target, "wb") as handle:
            handle.write(b"kokoro")


class NaturalVoiceTests(unittest.TestCase):
    """Kokoro writes the words, the Windows voice only steps in when it cannot (fake processes everywhere)."""

    def setUp(self):
        self.events = []
        self.cond = threading.Condition()
        self.procs = []
        self.programs = []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def emit(self, kind, event):
        with self.cond:
            self.events.append((kind, event))
            self.cond.notify_all()

    def popen(self, argv, **kwargs):
        with self.cond:
            proc = FakeProc()
            self.procs.append(proc)
            self.programs.append(base64.b64decode(argv[-1]).decode("utf-16-le"))
            self.cond.notify_all()
        return proc

    def speaker(self, source, converter=None):
        return speech.Speaker(self.emit, popen=self.popen, source=source, converter=converter, work_dir=self.folder)

    def wait_for_procs(self, count):
        with self.cond:
            self.assertTrue(self.cond.wait_for(lambda: len(self.procs) >= count, 5), self.programs)

    def wait_for_events(self, count):
        with self.cond:
            self.assertTrue(self.cond.wait_for(lambda: len(self.events) >= count, 5), self.events)

    def quiet(self):
        threading.Event().wait(0.2)

    def test_kokoro_writes_the_words_and_the_windows_voice_is_not_used(self):
        source, converter = FakeSource(), FakeConverter()
        speaker = self.speaker(source, converter)
        self.assertTrue(speaker.say("Hello there"))
        self.wait_for_procs(1)  # the player: no PowerShell step wrote the words
        self.assertNotIn("SetOutputToWaveFile", self.programs[0])
        self.assertIn("SoundPlayer", self.programs[0])
        self.assertEqual(source.calls[0][0], "Hello there.")
        self.assertEqual(converter.calls[0][0], source.calls[0][1])  # RVC converts what Kokoro wrote
        self.assertIn(f"SoundPlayer('{converter.calls[0][1]}')", self.programs[0])
        self.procs[0].finish()
        self.wait_for_events(1)
        self.assertEqual(self.events, [("speech", {"event": "done"})])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_kokoro_without_a_converter_plays_its_own_file(self):
        source = FakeSource()
        speaker = self.speaker(source)
        speaker.say("Hello there")
        self.wait_for_procs(1)
        self.assertIn(f"SoundPlayer('{source.calls[0][1]}')", self.programs[0])
        self.procs[0].finish()
        self.wait_for_events(1)
        self.assertEqual(self.events, [("speech", {"event": "done"})])

    def test_when_kokoro_cannot_the_windows_voice_writes_the_words_and_it_is_said_once(self):
        source, converter = FakeSource(fail="the natural voice is still loading"), FakeConverter()
        speaker = self.speaker(source, converter)
        speaker.say("First one")
        self.wait_for_procs(1)
        self.assertIn("SetOutputToWaveFile", self.programs[0])  # the Windows voice wrote the words
        self.procs[0].finish()
        self.wait_for_procs(2)  # ... RVC still converted them, then the player
        self.assertEqual(len(converter.calls), 1)
        self.procs[1].finish()
        self.wait_for_events(2)
        self.assertEqual(self.events[0], ("speech", {"event": "fallback", "voice": "natural",
                                                     "message": "the natural voice is still loading"}))  # fmt: skip
        self.assertEqual(self.events[1], ("speech", {"event": "done"}))
        speaker.say("Second one")
        self.wait_for_procs(3)
        self.procs[2].finish()
        self.wait_for_procs(4)
        self.procs[3].finish()
        self.wait_for_events(3)
        self.assertEqual(self.events[2], ("speech", {"event": "done"}))  # no second note for the same reason

    def test_a_new_reason_is_said_again(self):
        source = FakeSource(fail="the natural voice is still loading")
        speaker = self.speaker(source)
        speaker.say("One")
        self.wait_for_procs(1)
        self.procs[0].finish()
        self.wait_for_procs(2)
        self.procs[1].finish()
        self.wait_for_events(2)
        source.fail = "the natural voice stopped"
        speaker.say("Two")
        self.wait_for_procs(3)
        self.procs[2].finish()
        self.wait_for_procs(4)
        self.procs[3].finish()
        self.wait_for_events(4)
        self.assertEqual([e["message"] for _, e in self.events if e["event"] == "fallback"],
                         ["the natural voice is still loading", "the natural voice stopped"])  # fmt: skip

    def test_nothing_is_spoken_twice_when_both_voices_fail(self):
        speaker = self.speaker(FakeSource(fail="no model"))
        speaker.say("Hello")
        self.wait_for_procs(1)
        self.procs[0].finish(1, b"no voice installed\n")
        self.wait_for_events(2)
        self.assertEqual(self.events[0][1]["event"], "fallback")
        self.assertEqual(self.events[1], ("speech", {"event": "error", "message": "no voice installed"}))

    def test_stop_while_kokoro_is_working_ends_everything_quietly(self):
        hold = threading.Event()
        source, converter = FakeSource(hold=hold), FakeConverter()
        speaker = self.speaker(source, converter)
        speaker.say("Hello")
        for _ in range(100):  # wait until the call is inside Kokoro
            if source.calls:
                break
            self.quiet()
        self.assertTrue(speaker.stop())
        hold.set()
        self.quiet()
        self.assertEqual(self.events, [])
        self.assertEqual(converter.calls, [])  # no wasted conversion for a sentence nobody waits for
        self.assertEqual(self.procs, [])  # nothing was played
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_the_first_voice_that_can_writes_the_words(self):
        emotional, natural = FakeSource(fail="only 2.0 GB free"), FakeSource()
        emotional.LABEL = "emotional"
        speaker = self.speaker([emotional, natural])
        speaker.say("Hello there")
        self.wait_for_procs(1)  # the player (no Windows voice step)
        self.assertIn(f"SoundPlayer('{natural.calls[0][1]}')", self.programs[0])
        self.procs[0].finish()
        self.wait_for_events(2)
        self.assertEqual(self.events[0], ("speech", {"event": "fallback", "voice": "emotional",
                                                     "message": "only 2.0 GB free"}))  # fmt: skip
        self.assertEqual(len(emotional.calls), 1)

    def test_the_emotional_voice_first_when_it_can(self):
        emotional, natural = FakeSource(), FakeSource()
        speaker = self.speaker([emotional, natural, None])
        self.assertIs(speaker.source, emotional)
        speaker.say("Hello there")
        self.wait_for_procs(1)
        self.procs[0].finish()
        self.wait_for_events(1)
        self.assertEqual((len(emotional.calls), natural.calls), (1, []))

    def test_a_long_reply_plays_piece_by_piece_while_the_next_is_made(self):
        source, converter = FakeSource(), FakeConverter()
        speaker = self.speaker(source, converter)
        first = "Hi Dawid! It is good to see you again."
        rest = " ".join(["This is a longer sentence that keeps going for a while."] * 6)
        speaker.say(f"{first} {rest}")
        self.wait_for_procs(1)  # the first piece plays...
        self.assertEqual(source.calls[0][0], speech.pieces(f"{first} {rest}")[0])  # ...only the short first part
        self.assertLessEqual(len(source.calls[0][0]), speech.FIRST_PIECE)
        for _ in range(100):  # the next piece is made while the first one plays
            if len(converter.calls) >= 2:
                break
            self.quiet()
        self.assertGreaterEqual(len(converter.calls), 2)
        self.assertEqual(len(self.procs), 1)  # still one player: the pieces play one after the other
        count = len(speech.pieces(f"{first} {rest}"))
        for number in range(count):
            self.wait_for_procs(number + 1)
            self.procs[number].finish()
        self.wait_for_events(1)
        self.assertEqual(self.events, [("speech", {"event": "done"})])
        self.assertEqual(len(self.procs), count)
        self.assertEqual(" ".join(call[0] for call in source.calls), f"{first} {rest}")
        self.assertEqual(list(self.folder.iterdir()), [])  # every piece's files are cleaned up

    def test_stop_in_the_middle_of_a_long_reply_ends_it_quietly(self):
        source, converter = FakeSource(), FakeConverter()
        speaker = self.speaker(source, converter)
        speaker.say(" ".join(["One more sentence that is not short at all, really."] * 10))
        self.wait_for_procs(1)
        self.assertTrue(speaker.stop())
        self.assertTrue(self.procs[0].killed)
        self.quiet()
        self.assertEqual(self.events, [])
        self.assertEqual(len(self.procs), 1)  # nothing else was played
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_without_a_source_and_a_converter_the_old_way_is_used(self):
        speaker = self.speaker(None)
        speaker.say("Hello")
        self.wait_for_procs(1)
        self.assertIn("$s.Speak($t)", self.programs[0])  # speaks straight to the speakers, as before
        self.assertNotIn("SetOutputToWaveFile", self.programs[0])
        self.procs[0].finish()


if __name__ == "__main__":
    unittest.main()
