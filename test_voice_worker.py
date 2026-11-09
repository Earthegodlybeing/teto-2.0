"""test_voice_worker.py - the listening loop with made-up sound and a made-up speech model (no microphone).

Run with:  python -m unittest -v
"""
import unittest

import voice_core as core
import voice_worker as worker
from test_voice_core import quiet, tone

STEP = 1024 / 16000  # seconds per block


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def sound(pattern, clock, start=0.0):
    """(time, bytes) blocks for a pattern: "." quiet, "#" loud, "_" nothing arrived (None)."""
    for index, mark in enumerate(pattern):
        stamp = start + index * STEP
        clock.now = stamp
        if mark == "_":
            yield stamp, None
        else:
            yield stamp, (tone(STEP, 3000) if mark == "#" else quiet(STEP))


class RunTests(unittest.TestCase):
    def listen(self, pattern, texts, *, wait=8.0):
        """Run the loop over the pattern; the fake speech model answers with the next of `texts` per sentence."""
        clock = Clock()
        events, heard = [], iter(texts)
        worker.run(
            sound(pattern, clock), lambda pcm: next(heard), events.append,
            flow=core.WakeFlow(wait=wait, clock=clock), segmenter=core.Segmenter(), clock=clock,
        )  # fmt: skip
        return [e["event"] if e["event"] != "command" else ("command", e["text"]) for e in events]

    QUIET = "." * 12
    SENTENCE = "#" * 20 + "." * 16  # speech, then the silence that ends it

    def test_hey_teto_and_the_command_in_one_sentence(self):
        got = self.listen(self.QUIET + self.SENTENCE, ["Hey Teto, open notepad"])
        self.assertEqual(got, ["thinking", "wake", ("command", "open notepad")])

    def test_two_sentences_wake_then_command(self):
        got = self.listen(self.QUIET + self.SENTENCE + "." * 30 + self.SENTENCE, ["Hey Teto", "what time is it"])
        self.assertEqual(got, ["thinking", "wake", "listening", "thinking", ("command", "what time is it")])

    def test_talk_that_is_not_for_teto_gives_no_command(self):
        got = self.listen(self.QUIET + self.SENTENCE + self.SENTENCE, ["so then he said", "I know right"])
        self.assertNotIn("wake", got)
        self.assertFalse([e for e in got if isinstance(e, tuple)])

    def test_the_chime_is_not_heard_as_the_command(self):
        # a loud sound starting right after the wake (the chime) is skipped; the real command later is used
        chime_then_command = "#" * 6 + "." * 16 + "." * 20 + self.SENTENCE
        got = self.listen(self.QUIET + self.SENTENCE + chime_then_command, ["Hey Teto", "open notepad"])
        self.assertEqual([e for e in got if isinstance(e, tuple)], [("command", "open notepad")])
        self.assertEqual(got.count("thinking"), 2)  # the chime never reached the speech model

    def test_silence_after_a_lone_wake_times_out(self):
        got = self.listen(self.QUIET + self.SENTENCE + "." * 200, ["Hey Teto"], wait=2.0)
        self.assertEqual(got, ["thinking", "wake", "listening", "timeout"])

    def test_idle_blocks_still_close_the_window(self):
        got = self.listen(self.QUIET + self.SENTENCE + "_" * 40, ["hey teto"], wait=1.0)
        self.assertEqual(got[-1], "timeout")


class MuteTests(unittest.TestCase):
    """While Teto talks the microphone is ignored, so she cannot hear herself."""

    QUIET = "." * 12
    SENTENCE = "#" * 20 + "." * 16

    def listen(self, pattern, texts, muted_between):
        """muted_between = (from_second, to_second): the window says "mute" at the first and "unmute" at the second."""
        clock = Clock()
        events, heard = [], iter(texts)
        low, high = muted_between
        worker.run(
            sound(pattern, clock), lambda pcm: next(heard), events.append,
            flow=core.WakeFlow(clock=clock), segmenter=core.Segmenter(), clock=clock,
            muted=lambda: low <= clock.now < high,
        )  # fmt: skip
        return [e["event"] if e["event"] != "command" else ("command", e["text"]) for e in events]

    def test_a_sentence_spoken_while_muted_is_never_heard(self):
        pattern = self.QUIET + self.SENTENCE + "." * 40
        got = self.listen(pattern, ["hey teto open notepad"], (STEP * 12, STEP * 80))
        self.assertEqual(got, [])

    def test_after_unmute_there_is_a_short_deaf_moment_then_it_listens_again(self):
        # muted over the first sentence; a short burst right after the unmute (echo) is not heard; the next sentence is
        pattern = self.QUIET + self.SENTENCE + "#" * 6 + "." * 16 + "." * 30 + self.SENTENCE
        unmute = STEP * (12 + 36)
        got = self.listen(pattern, ["hey teto stop it"], (STEP * 12, unmute))
        self.assertEqual(got, ["thinking", "wake", ("command", "stop it")])

    def test_half_a_sentence_from_before_the_mute_is_thrown_away(self):
        # loud sound starts, then the mute begins before its silence: nothing is transcribed afterwards
        pattern = self.QUIET + "#" * 6 + "." * 60
        got = self.listen(pattern, ["hey teto open notepad"], (STEP * 16, STEP * 40))
        self.assertEqual(got, [])


class GateLogTests(unittest.TestCase):
    def test_lines_are_appended_with_the_time(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "logs" / "gate.log"
            worker.write_gate_log(path, "ignored (x)", now=lambda fmt: "T")
            worker.write_gate_log(path, "call heard", now=lambda fmt: "T")
            self.assertEqual(path.read_text(encoding="utf-8").splitlines(), ["T ignored (x)", "T call heard"])

    def test_a_big_log_starts_again_and_a_bad_path_never_raises(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "gate.log"
            path.write_bytes(b"x" * (worker.GATE_LOG_LIMIT + 1))
            worker.write_gate_log(path, "fresh", now=lambda fmt: "T")
            self.assertEqual(path.read_text(encoding="utf-8").splitlines(), ["T fresh"])
            worker.write_gate_log(Path(folder) / "gate.log" / "inside-a-file" / "x.log", "never raises")
            worker.write_gate_log(None, "nothing")


class EnglishOnlyOptionTests(unittest.TestCase):
    def test_the_options_reach_the_speech_model_and_the_loop_tells_it_when_she_waits(self):
        import contextlib
        import io
        import sys
        from unittest import mock

        def transcribe(pcm):
            return ""

        original = transcribe.waiting = lambda: False
        out = io.StringIO()
        microphone = mock.Mock()
        microphone.query_devices.return_value = {"name": "Made-up microphone"}
        with mock.patch.dict(sys.modules, {"sounddevice": microphone}), \
                mock.patch.object(worker, "load_transcriber", return_value=transcribe) as load, \
                mock.patch.object(worker, "microphone_blocks", return_value=iter(())), contextlib.redirect_stdout(out):
            code = worker._main(["--english-only", "--gate-log", "gate.log"])
        self.assertEqual(code, 0)
        self.assertEqual(load.call_args.kwargs, {"english_only": True, "gate_log": "gate.log", "speaker": None})
        self.assertIsNot(transcribe.waiting, original)  # now answers from the wake flow
        self.assertFalse(transcribe.waiting())

    def test_off_by_default(self):
        import contextlib
        import io
        import sys
        from unittest import mock

        out = io.StringIO()
        microphone = mock.Mock()
        microphone.query_devices.return_value = {"name": "Made-up microphone"}
        with mock.patch.dict(sys.modules, {"sounddevice": microphone}), \
                mock.patch.object(worker, "load_transcriber", return_value=lambda pcm: "") as load, \
                mock.patch.object(worker, "microphone_blocks", return_value=iter(())), contextlib.redirect_stdout(out):
            worker._main([])
        self.assertEqual(load.call_args.kwargs, {"english_only": False, "gate_log": None, "speaker": None})


try:
    import numpy as _numpy
except ImportError:  # pragma: no cover
    _numpy = None


@unittest.skipIf(_numpy is None, "numpy is not installed")
class TranscriberGateTests(unittest.TestCase):
    """load_transcriber with a made-up faster-whisper: Vietnamese that looks like a call never comes out."""

    class Part:
        def __init__(self, text, avg_logprob=-0.4):
            self.text, self.avg_logprob = text, avg_logprob

    def make(self, text, probs, *, logprob=-0.4, english_only=True, speaker=None):
        import sys
        import tempfile
        import types
        from pathlib import Path
        from unittest import mock

        part, asked = self.Part(text, logprob), []

        class Model:
            def __init__(self, *args, **kwargs):
                pass

            def transcribe(self, audio, **kwargs):
                return iter([part]), None

            def detect_language(self, audio):
                asked.append(True)
                return probs[0][0], probs[0][1], probs

        fake = types.ModuleType("faster_whisper")
        fake.WhisperModel = Model
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        log = Path(folder.name) / "gate.log"
        with mock.patch.dict(sys.modules, {"faster_whisper": fake}):
            transcribe = worker.load_transcriber("base", "en", english_only=english_only, gate_log=log, speaker=speaker)
        return transcribe, asked, log

    PCM = b"\x00\x01" * 24000  # 1.5 s: a real clip (0.1 s made every sentence "too many words a second")

    def test_a_vietnamese_call_is_dropped_and_logged_without_its_words(self):
        transcribe, asked, log = self.make("Hey Teto open the door", [("vi", 0.92), ("en", 0.03)])
        self.assertEqual(transcribe(self.PCM), "")
        self.assertTrue(asked)
        line = log.read_text(encoding="utf-8")
        self.assertIn("ignored (sounds like Vietnamese", line)
        self.assertNotIn("door", line)

    def test_an_english_call_comes_out_and_is_logged(self):
        transcribe, _, log = self.make("Hey Teto open the door", [("en", 0.95), ("vi", 0.01)])
        self.assertEqual(transcribe(self.PCM), "Hey Teto open the door")
        self.assertIn("call heard: 'Hey Teto open the door'", log.read_text(encoding="utf-8"))

    def test_ordinary_talk_is_left_alone_with_no_language_guess(self):
        transcribe, asked, log = self.make("so then he said no", [("vi", 0.92), ("en", 0.03)])
        self.assertEqual(transcribe(self.PCM), "so then he said no")
        self.assertEqual((asked, log.exists()), ([], False))

    def test_while_she_waits_for_a_command_it_is_checked(self):
        transcribe, _, _ = self.make("mở cửa ra", [("vi", 0.92), ("en", 0.03)])
        self.assertEqual(transcribe(self.PCM), "mở cửa ra")  # not waiting: not a call, passes (the flow ignores it)
        transcribe.waiting = lambda: True
        self.assertEqual(transcribe(self.PCM), "")

    def test_a_made_up_line_is_dropped_and_logged_without_its_words(self):
        transcribe, asked, log = self.make("you you you you you you", [("en", 0.95)], english_only=False)
        self.assertEqual(transcribe(self.PCM), "")
        self.assertEqual(asked, [])  # dropped before any language guess
        line = log.read_text(encoding="utf-8")
        self.assertIn("ignored (made up by the speech model): one word 6 times in a row", line)
        self.assertNotIn("you you", line)

    def test_off_returns_the_words_as_they_were_heard(self):
        transcribe, asked, _ = self.make("Hey Teto open the door", [("vi", 0.92), ("en", 0.03)], english_only=False)
        self.assertEqual(transcribe(self.PCM), "Hey Teto open the door")
        self.assertEqual(asked, [])


class ControlTests(unittest.TestCase):
    def test_mute_and_unmute_lines_are_followed(self):
        control = worker.Control()
        control.watch(["mute\n"])
        self.assertTrue(control.muted)
        control = worker.Control()
        control.watch(["mute\n", "  UNMUTE \n", "garbage\n"])
        self.assertFalse(control.muted)

    def test_the_end_of_the_input_means_the_window_is_gone(self):
        control = worker.Control()
        self.assertFalse(control.closed)
        control.watch([])
        self.assertTrue(control.closed)


class ChooseDeviceTests(unittest.TestCase):
    class Fake:
        @staticmethod
        def query_devices():
            return [
                {"name": "Speakers", "max_input_channels": 0},
                {"name": "Microphone (Razer Seiren)", "max_input_channels": 1},
                {"name": "Stereo Mix", "max_input_channels": 2},
            ]

    def test_default_index_and_name(self):
        self.assertIsNone(worker.pick_device(self.Fake, None))
        self.assertEqual(worker.pick_device(self.Fake, "2"), 2)
        self.assertEqual(worker.pick_device(self.Fake, "seiren"), 1)

    def test_an_output_only_device_is_never_picked(self):
        with self.assertRaises(ValueError):
            worker.pick_device(self.Fake, "speakers")

    def test_the_webcam_microphone_is_found_by_its_short_name(self):
        class Pc:
            @staticmethod
            def query_devices():
                return [
                    {"name": "Microsoft Sound Mapper - Input", "max_input_channels": 2},
                    {"name": "SteelSeries Sonar - Microphone", "max_input_channels": 1},
                    {"name": "Microphone (HD Pro Webcam C920)", "max_input_channels": 2},
                    {"name": "Microphone (HD Pro Webcam C920)", "max_input_channels": 2},
                ]

        self.assertEqual(worker.pick_device(Pc, "C920"), 2)  # the first one that matches
        self.assertEqual(worker.pick_device(Pc, "webcam"), 2)

    def test_a_missing_microphone_is_reported_as_an_error_event_not_a_crash(self):
        import contextlib
        import io
        import sys
        from unittest import mock

        fake = mock.Mock()
        fake.query_devices.return_value = [{"name": "Speakers", "max_input_channels": 0}]
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"sounddevice": fake}), contextlib.redirect_stdout(out):
            code = worker._main(["--device", "C920"])
        self.assertEqual(code, 1)
        event = core.decode(out.getvalue().strip().splitlines()[-1])
        self.assertEqual(event["event"], "error")
        self.assertIn("C920", event["message"])
        self.assertIn("plugged in", event["message"])


class AnswerLoopTests(unittest.TestCase):
    """While her question box is open, the next sentence is only a yes or a no (and "hey Teto" is not listened for)."""

    QUIET = "." * 12
    SENTENCE = "#" * 20 + "." * 16

    def listen(self, pattern, asks, heard, *, answer=None):
        clock = Clock()
        events, texts, state = [], iter(heard), {"i": 0}

        def asking():
            state["i"] += 1
            return asks(state["i"])

        worker.run(
            sound(pattern, clock), lambda pcm: next(texts), events.append, flow=core.WakeFlow(clock=clock),
            segmenter=core.Segmenter(), clock=clock, asking=asking, answer=answer,
        )  # fmt: skip
        return events

    def test_a_yes_while_the_box_is_open_is_an_answer_event(self):
        events = self.listen(self.QUIET + self.SENTENCE, lambda n: True, [], answer=lambda pcm: True)
        self.assertEqual([e["event"] for e in events], ["thinking", "answer"])
        self.assertIs(events[-1]["yes"], True)

    def test_a_no_is_an_answer_too(self):
        events = self.listen(self.QUIET + self.SENTENCE, lambda n: True, [], answer=lambda pcm: False)
        self.assertEqual(events[-1], {"event": "answer", "yes": False})

    def test_something_that_is_not_an_answer_gives_no_event_and_never_wakes_her(self):
        events = self.listen(self.QUIET + self.SENTENCE, lambda n: True, ["Hey Teto, open notepad"],
                             answer=lambda pcm: None)  # fmt: skip
        self.assertEqual([e["event"] for e in events], ["thinking"])  # the speech model was not even asked

    def test_when_nothing_is_asked_a_yes_is_just_talk(self):
        events = self.listen(self.QUIET + self.SENTENCE, lambda n: False, ["yes"], answer=lambda pcm: True)
        self.assertNotIn("answer", [e["event"] for e in events])

    def test_without_an_answer_function_the_box_changes_nothing(self):
        events = self.listen(self.QUIET + self.SENTENCE, lambda n: True, ["Hey Teto, open notepad"])
        self.assertEqual([e["event"] for e in events], ["thinking", "wake", "command"])

    def test_a_yes_said_before_the_box_opened_is_not_the_answer(self):
        # the box opens 5 blocks into a 8-block "yes": what was said so far is thrown away, 3 blocks are too short
        kept = self.listen(self.QUIET + "#" * 8 + "." * 16, lambda n: n > 17, [], answer=lambda pcm: True)
        self.assertNotIn("answer", [e["event"] for e in kept])
        whole = self.listen(self.QUIET + "#" * 8 + "." * 16, lambda n: True, [], answer=lambda pcm: True)
        self.assertIn("answer", [e["event"] for e in whole])  # the same sound is an answer when the box was already open


@unittest.skipIf(_numpy is None, "numpy is not installed")
class AnswerTranscriberTests(unittest.TestCase):
    Part = TranscriberGateTests.Part
    make = TranscriberGateTests.make
    PCM = TranscriberGateTests.PCM

    def test_his_yes_is_accepted_and_logged(self):
        mine = (lambda pcm: [1.0, 0.0], [1.0, 0.0], 0.55)
        transcribe, _, log = self.make("Yes.", [("en", 0.9)], speaker=mine)
        self.assertIs(transcribe.answer(self.PCM), True)
        self.assertIn("answer yes (voice 1.00 (needs 0.55)", log.read_text(encoding="utf-8"))

    def test_his_no_is_accepted(self):
        mine = (lambda pcm: [1.0, 0.0], [1.0, 0.0], 0.55)
        transcribe, _, _ = self.make("No.", [("en", 0.9)], speaker=mine)
        self.assertIs(transcribe.answer(self.PCM), False)

    def test_another_voice_saying_yes_is_ignored_and_logged(self):
        theirs = (lambda pcm: [0.0, 1.0], [1.0, 0.0], 0.55)
        transcribe, _, log = self.make("Yes.", [("en", 0.9)], speaker=theirs)
        self.assertIsNone(transcribe.answer(self.PCM))
        self.assertIn("answer ignored (not your voice)", log.read_text(encoding="utf-8"))

    def test_talk_that_is_not_a_yes_or_no_leaves_no_trace(self):
        mine = (lambda pcm: [1.0, 0.0], [1.0, 0.0], 0.55)
        transcribe, _, log = self.make("I think so, yes, open notepad", [("en", 0.9)], speaker=mine)
        self.assertIsNone(transcribe.answer(self.PCM))
        self.assertFalse(log.exists())

    def test_without_voice_id_nothing_is_ever_an_answer(self):
        transcribe, _, _ = self.make("Yes.", [("en", 0.9)], speaker=None)
        self.assertIsNone(transcribe.answer(self.PCM))


@unittest.skipIf(_numpy is None, "numpy is not installed")
class NotMeTranscriberTests(unittest.TestCase):
    """"Not my voice": the calls that just got through are stored, and the same voice is refused afterwards."""

    Part = TranscriberGateTests.Part
    make = TranscriberGateTests.make
    PCM = TranscriberGateTests.PCM

    def speaker(self, clips, now):
        import tempfile
        from pathlib import Path

        import voice_core

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "voice_id.json"
        voice_core.save_profile(path, [[1.0, 0.0] + [0.0] * 14, [0.99, 0.05] + [0.0] * 14])
        profile = voice_core.load_profile(path)
        return worker.Speaker(lambda pcm: clips[0], profile["vector"], 0.55, profile["others"], path,
                              clock=lambda: now[0]), path  # fmt: skip

    def test_a_family_call_that_got_through_is_refused_after_not_my_voice(self):
        import voice_core

        family = [0.8, 0.6] + [0.0] * 14  # 0.8 like him: passes his 0.55
        clips, now = [family], [100.0]
        speaker, path = self.speaker(clips, now)
        transcribe, _, log = self.make("Hey Teto open the door", [("en", 0.99)], speaker=speaker)
        self.assertEqual(transcribe(self.PCM), "Hey Teto open the door")
        self.assertEqual(speaker.not_me(), (1, 1))
        self.assertEqual(len(voice_core.load_profile(path)["others"]), 1)
        self.assertEqual(transcribe(self.PCM), "")  # the same voice again: refused now
        self.assertIn("ignored (not your voice): voice 0.81 (needs 1.05)", log.read_text(encoding="utf-8"))
        clips[0] = [1.0, 0.02] + [0.0] * 14  # Dawid
        self.assertEqual(transcribe(self.PCM), "Hey Teto open the door")

    def test_only_recent_accepted_clips_are_stored_and_a_refused_one_never(self):
        clips, now = [[0.0, 1.0] + [0.0] * 14], [100.0]  # not him at all: refused
        speaker, _ = self.speaker(clips, now)
        transcribe, _, _ = self.make("Hey Teto open the door", [("en", 0.99)], speaker=speaker)
        self.assertEqual(transcribe(self.PCM), "")
        self.assertEqual(speaker.not_me(), (0, 0))  # nothing got through: nothing to store
        clips[0] = [1.0, 0.0] + [0.0] * 14
        transcribe(self.PCM)
        now[0] += 500  # pressed much later: that call is too old to be the one he means
        self.assertEqual(speaker.not_me(), (0, 0))

    def test_the_notme_line_calls_back(self):
        called = []
        control = worker.Control(on_not_me=lambda: called.append(True))
        control.watch(["notme\n", "NOTME \n"])
        self.assertEqual(called, [True, True])
        worker.Control().watch(["notme\n"])  # no callback: ignored


class AskControlTests(unittest.TestCase):
    def test_ask_and_unask_lines_are_followed(self):
        control = worker.Control()
        control.watch(["ask\n"])
        self.assertTrue(control.asking)
        control = worker.Control()
        control.watch(["ask\n", " UNASK \n"])
        self.assertFalse(control.asking)


if __name__ == "__main__":
    unittest.main()

    def test_with_voice_id_his_voice_passes_whatever_the_language_guess(self):  # Dawid 2026-10-24
        mine = (lambda pcm: [1.0, 0.0], [1.0, 0.0], 0.4)
        transcribe, asked, log = self.make("Hey Teto open the door", [("vi", 0.93), ("en", 0.02)], speaker=mine)
        self.assertEqual(transcribe(self.PCM), "Hey Teto open the door")
        self.assertEqual(asked, [])  # no language guess needed
        self.assertIn("voice 1.00 (needs 0.40)", log.read_text(encoding="utf-8"))

    def test_with_voice_id_another_voice_is_dropped_in_any_language(self):
        theirs = (lambda pcm: [0.0, 1.0], [1.0, 0.0], 0.4)
        transcribe, _, log = self.make("Hey Teto open the door", [("en", 0.99)], speaker=theirs)
        self.assertEqual(transcribe(self.PCM), "")
        line = log.read_text(encoding="utf-8")
        self.assertIn("ignored (not your voice): voice 0.00", line)
        self.assertNotIn("door", line)

    def test_voice_id_works_with_english_only_off(self):
        theirs = (lambda pcm: [0.0, 1.0], [1.0, 0.0], 0.4)
        transcribe, _, _ = self.make("Hey Teto open the door", [("en", 0.99)], english_only=False, speaker=theirs)
        self.assertEqual(transcribe(self.PCM), "")


class EnrollTests(unittest.TestCase):
    """Learning Dawid's voice: one sentence per phrase, a retry when nothing was heard, then the voice print."""

    class Segments:
        def __init__(self, plan):
            self.plan = list(plan)  # per fed block: None (nothing yet) or the sentence bytes

        def feed(self, block):
            return self.plan.pop(0) if self.plan else None

    def blocks(self, count):
        return ((i * 0.1, b"\x00\x00" * 160) for i in range(count))

    def test_three_phrases_make_a_voice_print(self):
        import tempfile
        from pathlib import Path

        said, sentence = [], b"\x01\x00" * 16000  # 1 s
        vectors = iter([[1.0, 0.0, 0.1] * 6, [1.0, 0.1, 0.0] * 6, [0.9, 0.0, 0.0] * 6])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "voice_id.json"
            profile = worker.enroll(self.blocks(50), lambda pcm: next(vectors), path, count=3, model="m.onnx",
                                    say=said.append, segmenter=self.Segments([None, sentence, sentence, None, sentence]))  # fmt: skip
            self.assertEqual(profile["samples"], 3)
            self.assertEqual(core.load_profile(path)["model"], "m.onnx")
        text = "\n".join(said)
        self.assertIn('[1/3] Say: "Hey Teto"', text)
        self.assertIn("got it (1.0 s)", text)
        self.assertIn("a voice match of at least", text)

    def test_silence_is_retried_then_it_gives_up_without_saving(self):
        import tempfile
        from pathlib import Path

        clock_now = [0.0]

        def blocks():
            for i in range(400):
                clock_now[0] = i * 0.5
                yield clock_now[0], None

        said = []
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "voice_id.json"
            profile = worker.enroll(blocks(), lambda pcm: [1.0], path, count=3, say=said.append,
                                    segmenter=self.Segments([]), clock=lambda: clock_now[0], timeout=2.0)  # fmt: skip
            self.assertIsNone(profile)
            self.assertFalse(path.exists())
        self.assertEqual(sum("I heard nothing" in line for line in said), 3)
        self.assertIn("Nothing was saved", said[-1])
