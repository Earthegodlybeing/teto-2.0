"""test_rvc_worker.py - the protocol and the decisions of the Teto voice worker (no model, no sound, no graphics card).

Run with:  python -m unittest -v
"""
import json
import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

import rvc_worker

try:
    import numpy as np
except ImportError:  # the main environment may have no numpy; the worker's own environment always has it
    np = None


class FakeEngine:
    device = "cpu"
    version = "v2"

    def __init__(self, fail=None):
        self.fail = fail
        self.calls = []

    def convert(self, source, target):
        self.calls.append((source, target))
        if self.fail:
            raise self.fail
        Path(target).write_bytes(b"x")


class ChooseDeviceTests(unittest.TestCase):
    def test_auto_takes_the_card_when_it_has_room(self):
        self.assertEqual(rvc_worker.choose_device("auto", 3 * 2**30), "cuda:0")

    def test_auto_takes_the_processor_when_the_card_is_nearly_full(self):
        self.assertEqual(rvc_worker.choose_device("auto", 1 * 2**30), "cpu")

    def test_auto_without_a_card_is_the_processor(self):
        self.assertEqual(rvc_worker.choose_device("auto", None), "cpu")
        self.assertEqual(rvc_worker.choose_device("", None), "cpu")

    def test_a_named_device_is_respected(self):
        self.assertEqual(rvc_worker.choose_device("cpu", 8 * 2**30), "cpu")
        self.assertEqual(rvc_worker.choose_device("cuda", 0), "cuda:0")
        self.assertEqual(rvc_worker.choose_device("cuda:1", 0), "cuda:1")


class HandleTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.source = Path(self.dir.name) / "in.wav"
        self.source.write_bytes(b"data")
        self.target = Path(self.dir.name) / "out.wav"

    def request(self, **fields):
        return json.dumps({"id": 7, "in": str(self.source), "out": str(self.target), **fields})

    def test_a_request_is_converted_and_answered(self):
        engine = FakeEngine()
        event, fields = rvc_worker.handle(engine, self.request())
        self.assertEqual(event, "done")
        self.assertEqual(fields["id"], 7)
        self.assertEqual(fields["out"], str(self.target))
        self.assertTrue(self.target.is_file())

    def test_garbage_is_an_error_not_a_crash(self):
        for line in ("hello", "[1]", '{"id": 1}', "null"):
            event, fields = rvc_worker.handle(FakeEngine(), line)
            self.assertEqual(event, "error", line)
            self.assertIsNone(fields["id"])

    def test_a_missing_input_file_is_named(self):
        self.source.unlink()
        event, fields = rvc_worker.handle(FakeEngine(), self.request())
        self.assertEqual(event, "error")
        self.assertIn("no such file", fields["message"])
        self.assertEqual(fields["id"], 7)

    def test_a_failed_conversion_is_reported_with_its_message(self):
        event, fields = rvc_worker.handle(FakeEngine(fail=rvc_worker.ConvertError("bad audio")), self.request())
        self.assertEqual((event, fields["message"]), ("error", "bad audio"))

    def test_any_other_failure_is_reported_with_its_type(self):
        event, fields = rvc_worker.handle(FakeEngine(fail=ValueError("nope")), self.request())
        self.assertEqual((event, fields["message"]), ("error", "ValueError: nope"))

    def test_running_out_of_memory_is_not_swallowed(self):
        with self.assertRaises(RuntimeError):
            rvc_worker.handle(FakeEngine(fail=RuntimeError("CUDA out of memory. Tried to allocate")), self.request())


class ServeTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.source = Path(self.dir.name) / "in.wav"
        self.source.write_bytes(b"data")
        self.sent = []

    def send(self, event, **fields):
        self.sent.append((event, fields))

    def line(self, ident):
        return json.dumps({"id": ident, "in": str(self.source), "out": str(Path(self.dir.name) / f"{ident}.wav")})

    def test_requests_are_answered_in_order_until_quit(self):
        lines = [self.line(1), "\n", self.line(2), "quit\n", self.line(3)]
        self.assertEqual(rvc_worker.serve(FakeEngine(), lines, self.send), 0)
        self.assertEqual([(e, f["id"]) for e, f in self.sent], [("done", 1), ("done", 2)])

    def test_the_end_of_input_ends_it(self):
        self.assertEqual(rvc_worker.serve(FakeEngine(), [self.line(1)], self.send), 0)
        self.assertEqual(len(self.sent), 1)

    def test_one_bad_request_does_not_stop_the_next(self):
        rvc_worker.serve(FakeEngine(), ["nonsense", self.line(2)], self.send)
        self.assertEqual([e for e, _ in self.sent], ["error", "done"])

    def test_out_of_memory_asks_for_a_restart_on_the_processor(self):
        engine = FakeEngine(fail=RuntimeError("CUDA out of memory"))
        self.assertEqual(rvc_worker.serve(engine, [self.line(1), self.line(2)], self.send), 3)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("out of memory", self.sent[0][1]["message"])


class WarmUpTests(unittest.TestCase):
    def test_a_tone_is_converted_and_cleaned_up(self):
        seen = {}

        class Engine:
            def convert(self, source, target):
                seen["source"] = Path(source)
                seen["stats"] = rvc_worker.wav_stats(source)

        rvc_worker.warm_up(Engine())
        self.assertEqual(seen["stats"]["seconds"], 1.0)
        self.assertGreater(seen["stats"]["peak"], 0.1)
        self.assertFalse(seen["source"].exists())


class StatsTests(unittest.TestCase):
    def test_length_and_loudness_of_a_wave_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.wav"
            with wave.open(str(path), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(1000)
                handle.writeframes(struct.pack("<4h", 16384, -16384, 16384, -16384) * 250)
            stats = rvc_worker.wav_stats(path)
        self.assertEqual(stats["seconds"], 1.0)
        self.assertEqual(stats["sample_rate"], 1000)
        self.assertEqual(stats["peak"], 0.5)
        self.assertEqual(stats["rms"], 0.5)

    def test_silence_is_silent(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.wav"
            with wave.open(str(path), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(8000)
                handle.writeframes(b"\x00\x00" * 8000)
            self.assertEqual(rvc_worker.wav_stats(path)["peak"], 0.0)


class CleanPitchTests(unittest.TestCase):
    def test_a_steady_track_is_left_alone(self):
        track = [0, 0] + [220.0 + n for n in range(40)] + [0, 0]
        self.assertEqual(rvc_worker.clean_pitch(track), ([float(v) for v in track], 0))

    def test_a_short_blip_of_pitch_on_a_breath_loses_its_pitch(self):
        track = [300.0] * 30 + [0.0] * 5 + [760.0, 780.0, 790.0] + [0.0] * 10
        cleaned, changed = rvc_worker.clean_pitch(track)
        self.assertEqual(cleaned[35:38], [0.0, 0.0, 0.0])
        self.assertEqual(cleaned[:30], [300.0] * 30)
        self.assertEqual(changed, 3)

    def test_jumps_far_up_or_down_get_the_local_middle_pitch(self):
        track = [300.0] * 20 + [900.0, 600.0, 70.0] + [300.0] * 20
        cleaned, changed = rvc_worker.clean_pitch(track)
        self.assertEqual(cleaned[20:23], [300.0, 300.0, 300.0])
        self.assertEqual(changed, 3)

    def test_a_normal_rise_of_the_voice_stays(self):
        track = [250.0 + 3 * n for n in range(40)]  # 250 Hz up to 367 Hz: a question, not a mistake
        self.assertEqual(rvc_worker.clean_pitch(track)[1], 0)

    def test_empty_and_silent_tracks(self):
        self.assertEqual(rvc_worker.clean_pitch([]), ([], 0))
        self.assertEqual(rvc_worker.clean_pitch([0, 0, -1]), ([0.0, 0.0, 0.0], 0))

    def test_the_coarse_pitch_matches_the_librarys_formula(self):
        self.assertEqual(rvc_worker.coarse_pitch([0.0, 50.0, 1100.0, 5000.0]), [1, 1, 255, 255])
        middle = rvc_worker.coarse_pitch([300.0])[0]
        mel = 1127 * math.log(1 + 300 / 700)
        low, high = 1127 * math.log(1 + 50 / 700), 1127 * math.log(1 + 1100 / 700)
        self.assertEqual(middle, round((mel - low) * 254 / (high - low) + 1))


class SoftCeilingTests(unittest.TestCase):
    def test_notes_above_the_knee_are_held_softly_and_keep_their_order(self):
        track = [0.0, 300.0, 380.0, 500.0, 700.0, 0.0]
        held, changed = rvc_worker.soft_ceiling(track, 380)
        self.assertEqual(held[:3], [0.0, 300.0, 380.0])  # at or below the knee: untouched, silence stays silence
        self.assertEqual(changed, 2)
        self.assertAlmostEqual(held[3], 380 * (500 / 380) ** 0.3, places=6)
        self.assertTrue(380 < held[3] < held[4] < 460)  # still rising, but only a little

    def test_off_changes_nothing(self):
        self.assertEqual(rvc_worker.soft_ceiling([200, 900], 0), ([200.0, 900.0], 0))


@unittest.skipIf(np is None, "numpy is not installed here")
class FixSqueaksTests(unittest.TestCase):
    RATE, SOURCE_RATE = 40000, 24000

    def tone(self, hz, seconds, rate, loud=0.4):
        t = np.arange(int(seconds * rate)) / rate
        return loud * np.sin(2 * np.pi * hz * t)

    def noise(self, seconds, rate, loud=0.05):
        return loud * np.random.default_rng(1).standard_normal(int(seconds * rate))

    def test_a_whistle_over_a_breath_gets_the_breath_back(self):
        # the spoken source: a vowel, a breath, a vowel; the converted voice whistles 900 Hz over the breath
        source = np.concatenate([self.tone(200, 0.5, self.SOURCE_RATE), self.noise(0.3, self.SOURCE_RATE),
                                 self.tone(200, 0.5, self.SOURCE_RATE)])  # fmt: skip
        converted = np.concatenate([self.tone(283, 0.5, self.RATE), self.tone(900, 0.3, self.RATE),
                                    self.tone(283, 0.5, self.RATE)])  # fmt: skip
        fixed, found = rvc_worker.fix_squeaks(converted, self.RATE, source, self.SOURCE_RATE, 6)
        self.assertGreater(found, 20)
        pitch, steady = rvc_worker.frame_pitches(fixed[int(0.56 * self.RATE) : int(0.74 * self.RATE)], self.RATE)
        self.assertFalse(((pitch > 450) & (steady > 0.55)).any())  # the whistle is gone
        middle = slice(int(0.1 * self.RATE), int(0.4 * self.RATE))
        np.testing.assert_allclose(fixed[middle], converted[middle], atol=1e-6)  # her vowels are untouched
        self.assertEqual(len(fixed), len(converted))

    def test_a_squeak_far_above_a_sung_note_is_turned_down(self):
        source = self.tone(200, 1.0, self.SOURCE_RATE)
        converted = np.concatenate([self.tone(283, 0.4, self.RATE), self.tone(950, 0.2, self.RATE),
                                    self.tone(283, 0.4, self.RATE)])  # fmt: skip
        fixed, found = rvc_worker.fix_squeaks(converted, self.RATE, source, self.SOURCE_RATE, 6)
        self.assertGreater(found, 10)
        squeak = slice(int(0.45 * self.RATE), int(0.55 * self.RATE))
        self.assertLess(np.abs(fixed[squeak]).max(), 0.1 * np.abs(converted[squeak]).max() + 1e-3)

    def test_clean_speech_and_its_high_notes_stay_as_they_are(self):
        source = np.concatenate([self.tone(200, 0.5, self.SOURCE_RATE), self.tone(330, 0.5, self.SOURCE_RATE)])
        converted = np.concatenate([self.tone(283, 0.5, self.RATE), self.tone(466, 0.5, self.RATE)])  # +6 of both
        fixed, found = rvc_worker.fix_squeaks(converted, self.RATE, source, self.SOURCE_RATE, 6)
        self.assertEqual(found, 0)
        np.testing.assert_allclose(fixed, converted, atol=1e-6)

    def test_silence_and_tiny_files(self):
        fixed, found = rvc_worker.fix_squeaks(np.zeros(100), self.RATE, np.zeros(60), self.SOURCE_RATE, 0)
        self.assertEqual((len(fixed), found), (100, 0))


class ArgumentTests(unittest.TestCase):
    def test_defaults_point_at_the_voice_models_folder(self):
        args = rvc_worker.parse([])
        self.assertTrue(args.model.endswith("teto.pth"))
        self.assertTrue(args.index.endswith("teto.index"))
        self.assertEqual((args.device, args.f0, args.pitch), ("auto", "rmvpe", 0))
        self.assertEqual((args.rms_mix_rate, args.protect), (0.25, 0.33))  # the library's own defaults
        self.assertTrue(args.steady_pitch)
        self.assertFalse(rvc_worker.parse(["--no-steady-pitch"]).steady_pitch)
        self.assertTrue(args.fix_squeaks)
        self.assertFalse(rvc_worker.parse(["--no-fix-squeaks"]).fix_squeaks)
        self.assertEqual(args.pitch_ceiling, 0.0)
        self.assertEqual(rvc_worker.parse(["--pitch-ceiling", "380"]).pitch_ceiling, 380.0)

    def test_loudness_and_protection_can_be_set(self):
        args = rvc_worker.parse(["--rms-mix-rate", "0", "--protect", "0.5"])
        self.assertEqual((args.rms_mix_rate, args.protect), (0.0, 0.5))

    def test_out_of_memory_detection(self):
        self.assertTrue(rvc_worker.is_out_of_memory(RuntimeError("CUDA out of memory. Tried")))
        self.assertFalse(rvc_worker.is_out_of_memory(ValueError("bad")))


if __name__ == "__main__":
    unittest.main()
