"""test_kokoro_worker.py - the natural voice worker's decisions and file writing (a fake model: no install, no sound).

Run with:  python -m unittest -v
"""
import io
import json
import math
import random
import tempfile
import unittest
import wave
from contextlib import redirect_stdout
from pathlib import Path

import kokoro_worker


class FakeKokoro:
    """Stands in for kokoro_onnx.Kokoro: every piece becomes half a second of a quiet tone."""

    def __init__(self, voices=("af_heart", "af_bella", "bf_emma"), fail=None):
        self.voices = voices
        self.fail = fail
        self.calls = []

    def get_voices(self):
        return list(self.voices)

    def create(self, text, voice, speed, lang):
        self.calls.append({"text": text, "voice": voice, "speed": speed, "lang": lang})
        if self.fail:
            raise RuntimeError(self.fail)
        return [0.25, -0.25] * 6000, 24000  # 12000 samples at 24 kHz = half a second


class SplitTextTests(unittest.TestCase):
    def test_short_text_is_one_piece(self):
        self.assertEqual(kokoro_worker.split_text("Hello there."), ["Hello there."])

    def test_sentences_are_grouped_up_to_the_limit(self):
        text = "One two three. Four five six. Seven eight nine."
        self.assertEqual(kokoro_worker.split_text(text, limit=30), ["One two three. Four five six.", "Seven eight nine."])

    def test_an_endless_sentence_is_cut_at_a_comma_or_space(self):
        text = ", ".join(["word"] * 100)
        pieces = kokoro_worker.split_text(text, limit=50)
        self.assertGreater(len(pieces), 5)
        self.assertTrue(all(len(piece) <= 50 for piece in pieces), pieces)
        self.assertEqual(" ".join(pieces).replace(", ", " ").replace(",", ""), " ".join(["word"] * 100))

    def test_a_word_longer_than_the_limit_is_cut_hard(self):
        pieces = kokoro_worker.split_text("x" * 130, limit=50)
        self.assertEqual([len(p) for p in pieces], [50, 50, 30])

    def test_nothing_to_say_gives_no_pieces(self):
        self.assertEqual(kokoro_worker.split_text("   ... !!! "), [])
        self.assertEqual(kokoro_worker.split_text(""), [])


class FadeTests(unittest.TestCase):
    def test_the_fade_is_a_number_kept_in_range(self):
        self.assertEqual(kokoro_worker.clean_fade(None), kokoro_worker.KEEP_TAIL_SECONDS)
        self.assertEqual(kokoro_worker.clean_fade(0.2), 0.2)
        self.assertEqual(kokoro_worker.clean_fade(-1), 0.0)
        self.assertEqual(kokoro_worker.clean_fade(9), kokoro_worker.MAX_FADE)
        for bad in ("long", True, float("nan")):
            with self.assertRaises(kokoro_worker.SynthError):
                kokoro_worker.clean_fade(bad)


class SplitSentencesTests(unittest.TestCase):
    def test_every_sentence_is_its_own_piece(self):
        text = "Hi Dawid! This is how I sound now. Tell me if you like it."
        self.assertEqual(kokoro_worker.split_sentences(text),
                         ["Hi Dawid!", "This is how I sound now.", "Tell me if you like it."])  # fmt: skip

    def test_a_number_with_a_dot_is_not_a_sentence_end(self):
        self.assertEqual(kokoro_worker.split_sentences("It is 3.5 meters long."), ["It is 3.5 meters long."])

    def test_a_long_sentence_is_still_cut_to_the_limit(self):
        pieces = kokoro_worker.split_sentences(" ".join(["word"] * 100) + ".", limit=50)
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(piece) <= 50 for piece in pieces))

    def test_nothing_to_say_gives_no_pieces(self):
        self.assertEqual(kokoro_worker.split_sentences("  ... "), [])


class CleanTests(unittest.TestCase):
    def test_voice_names(self):
        self.assertEqual(kokoro_worker.clean_voice("af_heart"), "af_heart")
        self.assertEqual(kokoro_worker.clean_voice(None), kokoro_worker.DEFAULT_VOICE)
        for bad in ("../af_heart", "af heart", "AF_HEART", "x", 5, "af_heart; rm"):
            with self.subTest(bad=bad), self.assertRaises(kokoro_worker.SynthError):
                kokoro_worker.clean_voice(bad)

    def test_speed_is_a_number_kept_in_range(self):
        self.assertEqual(kokoro_worker.clean_speed(1), 1.0)
        self.assertEqual(kokoro_worker.clean_speed(9), kokoro_worker.MAX_SPEED)
        self.assertEqual(kokoro_worker.clean_speed(0.01), kokoro_worker.MIN_SPEED)
        self.assertEqual(kokoro_worker.clean_speed(None), kokoro_worker.DEFAULT_SPEED)
        for bad in ("fast", True, float("nan"), [1]):
            with self.subTest(bad=bad), self.assertRaises(kokoro_worker.SynthError):
                kokoro_worker.clean_speed(bad)


class WaveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_samples_become_16_bit_pcm_and_are_clipped(self):
        data = kokoro_worker.to_pcm16([0.0, 0.5, -0.5, 2.0, -3.0])
        self.assertEqual(len(data), 10)
        values = [int.from_bytes(data[i : i + 2], "little", signed=True) for i in range(0, 10, 2)]
        self.assertEqual(values, [0, 16383, -16383, 32767, -32767])

    def test_pieces_are_written_with_a_pause_between_them(self):
        target = self.folder / "a.wav"
        kokoro_worker.write_wave(target, [[0.1] * 2400, [0.1] * 2400], 24000, pause=0.1, end_silence=0)
        with wave.open(str(target), "rb") as handle:
            self.assertEqual((handle.getnchannels(), handle.getsampwidth(), handle.getframerate()), (1, 2, 24000))
            self.assertEqual(handle.getnframes(), 2400 + 2400 + 2400)  # the pause is 0.1 s = 2400 frames

    def test_a_silence_is_added_after_the_last_piece(self):
        target = self.folder / "a.wav"
        kokoro_worker.write_wave(target, [[0.1] * 2400], 24000)
        with wave.open(str(target), "rb") as handle:
            self.assertEqual(handle.getnframes(), 2400 + int(24000 * kokoro_worker.END_SILENCE_SECONDS))

    def test_the_stats_of_a_file(self):
        target = self.folder / "a.wav"
        kokoro_worker.write_wave(target, [[0.5] * 24000], 24000, end_silence=0)
        stats = kokoro_worker.wav_stats(target)
        self.assertEqual((stats["seconds"], stats["sample_rate"]), (1.0, 24000))
        self.assertAlmostEqual(stats["peak"], 0.5, places=2)


def vowel(seconds, rate=24000, pitch=200.0, level=0.3):
    return [level * math.sin(2 * math.pi * pitch * n / rate) for n in range(int(seconds * rate))]


def breath(seconds, rate=24000, level=0.04):
    rng = random.Random(7)
    return [level * rng.uniform(-1, 1) for _ in range(int(seconds * rate))]


class TrimTailTests(unittest.TestCase):
    RATE = 24000

    def loud_at_end(self, samples, seconds=0.05):
        part = samples[-int(seconds * self.RATE) :]
        return max(abs(v) for v in part)

    def test_a_breath_after_the_last_vowel_is_cut_to_a_short_faded_rest(self):
        samples = vowel(0.5) + breath(0.5)
        trimmed = kokoro_worker.trim_tail(samples, self.RATE)
        self.assertLess(len(trimmed), len(samples))
        self.assertLessEqual(len(trimmed), int((0.5 + kokoro_worker.KEEP_TAIL_SECONDS + 0.03) * self.RATE))
        self.assertGreaterEqual(len(trimmed), int(0.48 * self.RATE))
        self.assertLess(abs(trimmed[-1]), 0.01)  # faded to silence, no click

    def test_the_fade_length_can_be_chosen(self):
        samples = vowel(0.5) + breath(0.3)
        short = kokoro_worker.trim_tail(samples, self.RATE, keep=0.05)
        long = kokoro_worker.trim_tail(samples, self.RATE, keep=0.25)
        self.assertLess(len(short), len(long))
        self.assertAlmostEqual(len(long) - len(short), int(0.2 * self.RATE), delta=int(0.03 * self.RATE))

    def test_the_vowel_itself_is_kept_whole(self):
        samples = vowel(0.5) + breath(0.2)
        trimmed = kokoro_worker.trim_tail(samples, self.RATE)
        self.assertEqual(trimmed[: int(0.4 * self.RATE)], samples[: int(0.4 * self.RATE)])

    def test_a_piece_that_ends_on_a_vowel_is_left_alone(self):
        samples = vowel(0.5)
        self.assertEqual(kokoro_worker.trim_tail(samples, self.RATE), samples)

    def test_a_croak_after_the_last_vowel_is_cut_too(self):
        rng = random.Random(3)
        croak = []  # irregular low pulses (about 70 Hz), softer than the vowel: Kokoro's croaky end
        while len(croak) < int(0.18 * self.RATE):
            gap = int(self.RATE / rng.uniform(55, 90))
            croak.extend([0.12] + [0.12 * rng.uniform(-0.3, 0.3) for _ in range(gap - 1)])
        samples = vowel(0.4) + croak
        trimmed = kokoro_worker.trim_tail(samples, self.RATE)
        self.assertLessEqual(len(trimmed), int((0.4 + kokoro_worker.KEEP_TAIL_SECONDS + 0.03) * self.RATE))
        self.assertGreaterEqual(len(trimmed), int(0.38 * self.RATE))

    def test_quiet_silence_after_the_vowel_is_cut_too(self):
        samples = vowel(0.3) + [0.0] * int(0.3 * self.RATE)
        trimmed = kokoro_worker.trim_tail(samples, self.RATE)
        self.assertLess(len(trimmed), int((0.3 + kokoro_worker.KEEP_TAIL_SECONDS + 0.03) * self.RATE))

    def test_no_pitch_anywhere_means_nothing_is_cut(self):
        samples = breath(0.6)  # a whisper: better whole than gone
        self.assertEqual(kokoro_worker.trim_tail(samples, self.RATE), samples)

    def test_empty_and_tiny_inputs_do_not_crash(self):
        self.assertEqual(kokoro_worker.trim_tail([], self.RATE), [])
        self.assertEqual(kokoro_worker.trim_tail([0.1, -0.1], self.RATE), [0.1, -0.1])

    def test_it_also_works_on_a_different_sample_rate(self):
        samples = vowel(0.5, rate=16000) + breath(0.5, rate=16000)
        self.assertLess(len(kokoro_worker.trim_tail(samples, 16000)), len(samples))


class EngineTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.model = FakeKokoro()
        self.engine = kokoro_worker.Engine(self.model)

    def test_speak_writes_one_wave_from_all_the_pieces(self):
        target = self.folder / "a.wav"
        self.engine.speak("First sentence. " + "Second one that is long enough to be its own piece. " * 6, target,
                          "af_bella", 1.2)  # fmt: skip
        self.assertGreater(len(self.model.calls), 1)
        self.assertEqual({(c["voice"], c["speed"], c["lang"]) for c in self.model.calls},
                         {("af_bella", 1.2, "en-us")})  # fmt: skip
        self.assertGreater(kokoro_worker.wav_stats(target)["seconds"], 1.0)

    def test_an_unknown_voice_names_the_ones_that_exist(self):
        with self.assertRaises(kokoro_worker.SynthError) as caught:
            self.engine.speak("Hi", self.folder / "a.wav", "af_nope", 1.0)
        self.assertIn("af_heart", str(caught.exception))
        self.assertEqual(self.model.calls, [])

    def test_a_model_without_a_voice_list_is_still_used(self):
        class Plain:
            def create(self, text, voice, speed, lang):
                return [0.1] * 100, 24000

        kokoro_worker.Engine(Plain()).speak("Hi", self.folder / "a.wav")
        self.assertTrue((self.folder / "a.wav").is_file())


class HandleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.model = FakeKokoro()
        self.engine = kokoro_worker.Engine(self.model)

    def ask(self, **request):
        request.setdefault("id", 7)
        request.setdefault("out", str(self.folder / "a.wav"))
        return kokoro_worker.handle(self.engine, json.dumps(request))

    def test_a_good_request_is_done(self):
        event, fields = self.ask(text="Hello there.", voice="af_bella", speed=1.1)
        self.assertEqual((event, fields["id"]), ("done", 7))
        self.assertTrue((self.folder / "a.wav").is_file())
        self.assertEqual(self.model.calls[0]["voice"], "af_bella")

    def test_voice_and_speed_are_optional(self):
        event, _ = self.ask(text="Hello.")
        self.assertEqual(event, "done")
        self.assertEqual((self.model.calls[0]["voice"], self.model.calls[0]["speed"]), ("af_heart", 1.0))

    def test_bad_requests_are_errors_not_crashes(self):
        cases = [
            ("not json", "a request is"),
            (json.dumps({"id": 1}), "a request is"),
            (json.dumps({"id": 1, "text": "  ", "out": str(self.folder / "a.wav")}), "no text"),
            (json.dumps({"id": 1, "text": "x" * 4000, "out": str(self.folder / "a.wav")}), "too long"),
            (json.dumps({"id": 1, "text": "Hi", "out": str(self.folder / "nowhere" / "a.wav")}), "cannot write"),
            (json.dumps({"id": 1, "text": "Hi", "out": str(self.folder / "a.wav"), "voice": "../x"}), "not a voice"),
            (json.dumps({"id": 1, "text": "Hi", "out": str(self.folder / "a.wav"), "speed": "fast"}), "not a speed"),
        ]
        for line, expected in cases:
            with self.subTest(line=line[:40]):
                event, fields = kokoro_worker.handle(self.engine, line)
                self.assertEqual(event, "error")
                self.assertIn(expected, fields["message"])

    def test_a_failing_model_is_an_error_and_the_worker_goes_on(self):
        self.model.fail = "onnx broke"
        event, fields = self.ask(text="Hello.")
        self.assertEqual(event, "error")
        self.assertIn("onnx broke", fields["message"])
        self.model.fail = None
        self.assertEqual(self.ask(text="Hello.")[0], "done")


class ServeTests(unittest.TestCase):
    def test_requests_are_answered_until_quit(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        sent = []
        engine = kokoro_worker.Engine(FakeKokoro())
        lines = [
            json.dumps({"id": 1, "text": "One.", "out": str(Path(folder.name) / "1.wav")}) + "\n",
            "\n",
            json.dumps({"id": 2, "text": "", "out": str(Path(folder.name) / "2.wav")}) + "\n",
            "quit\n",
            json.dumps({"id": 3, "text": "Never.", "out": str(Path(folder.name) / "3.wav")}) + "\n",
        ]
        code = kokoro_worker.serve(engine, lines, send=lambda event, **fields: sent.append((event, fields["id"])))
        self.assertEqual((code, sent), (0, [("done", 1), ("error", 2)]))


class MainTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.model, self.voices = self.folder / "m.onnx", self.folder / "v.bin"
        self.model.write_bytes(b"x")
        self.voices.write_bytes(b"x")

    def run_main(self, args, load):
        out = io.StringIO()
        with redirect_stdout(out):
            code = kokoro_worker.main(["--model", str(self.model), "--voices", str(self.voices), *args], load=load)
        events = [json.loads(line[len(kokoro_worker.PREFIX) :]) for line in out.getvalue().splitlines()
                  if line.startswith(kokoro_worker.PREFIX)]  # fmt: skip
        return code, events

    def test_prepare_loads_and_says_ready(self):
        code, events = self.run_main(["--prepare"], lambda model, voices: kokoro_worker.Engine(FakeKokoro()))
        self.assertEqual(code, 0)
        self.assertEqual([e["event"] for e in events], ["loading", "ready"])
        self.assertEqual(events[1]["voices"], 3)

    def test_a_missing_model_file_is_named(self):
        self.model.unlink()
        code, events = self.run_main(["--prepare"], lambda *a: self.fail("must not load"))
        self.assertEqual(code, 2)
        self.assertIn("setup_kokoro.py", events[0]["message"])

    def test_a_load_failure_is_an_error_event(self):
        def broken(model, voices):
            raise ImportError("No module named 'kokoro_onnx'")

        code, events = self.run_main(["--prepare"], broken)
        self.assertEqual(code, 1)
        self.assertIn("kokoro_onnx", events[-1]["message"])

    def test_the_selftest_reports_timings_and_stats(self):
        code, events = self.run_main(["--selftest", "--voice", "af_bella"],
                                     lambda model, voices: kokoro_worker.Engine(FakeKokoro()))  # fmt: skip
        self.assertEqual(code, 0)
        result = events[-1]
        self.assertEqual((result["event"], result["voice"]), ("selftest", "af_bella"))
        self.assertGreater(result["stats"]["seconds"], 0.4)
        self.assertGreater(result["stats"]["peak"], 0.1)


if __name__ == "__main__":
    unittest.main()
