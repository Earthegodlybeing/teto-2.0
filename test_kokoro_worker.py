"""test_kokoro_worker.py - the natural voice worker's decisions and file writing (a fake model: no install, no sound).

Run with:  python -m unittest -v
"""
import io
import json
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
        kokoro_worker.write_wave(target, [[0.1] * 2400, [0.1] * 2400], 24000, pause=0.1)
        with wave.open(str(target), "rb") as handle:
            self.assertEqual((handle.getnchannels(), handle.getsampwidth(), handle.getframerate()), (1, 2, 24000))
            self.assertEqual(handle.getnframes(), 2400 + 2400 + 2400)  # the pause is 0.1 s = 2400 frames

    def test_the_stats_of_a_file(self):
        target = self.folder / "a.wav"
        kokoro_worker.write_wave(target, [[0.5] * 24000], 24000)
        stats = kokoro_worker.wav_stats(target)
        self.assertEqual((stats["seconds"], stats["sample_rate"]), (1.0, 24000))
        self.assertAlmostEqual(stats["peak"], 0.5, places=2)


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
