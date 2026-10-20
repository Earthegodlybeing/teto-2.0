"""test_chatterbox_worker.py - the protocol and the decisions of the emotional voice worker (no model, no card).

Run with:  python -m unittest -v
"""
import contextlib
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path

import chatterbox_worker


class FakeModel:
    """Stands in for chatterbox.tts.ChatterboxTTS: generate() returns a list of float samples."""

    sr = 24000

    def __init__(self, fail=None):
        self.fail = fail
        self.calls = []

    def generate(self, text, exaggeration, cfg_weight):
        self.calls.append((text, exaggeration, cfg_weight))
        if self.fail:
            raise RuntimeError(self.fail)
        return [0.1] * 2400  # 0.1 s


def run_main(argv, **options):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = chatterbox_worker.main(argv, **options)
    events = [json.loads(line[len("@chatterbox ") :]) for line in out.getvalue().splitlines()
              if line.startswith("@chatterbox ")]  # fmt: skip
    return code, events


class DeviceTests(unittest.TestCase):
    def test_the_graphics_card_only_with_room(self):
        self.assertEqual(chatterbox_worker.choose_device("auto", 6.0, 4.5), "cuda")
        self.assertIsNone(chatterbox_worker.choose_device("auto", 3.0, 4.5))
        self.assertIsNone(chatterbox_worker.choose_device("auto", None, 4.5))  # no card: not the slow processor

    def test_the_processor_only_when_asked(self):
        self.assertEqual(chatterbox_worker.choose_device("cpu", None, 4.5), "cpu")


class HandleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.model = FakeModel()
        self.engine = chatterbox_worker.Engine(self.model)

    def request(self, **fields):
        base = {"id": 3, "text": "Hello there. How are you?", "out": str(self.folder / "a.wav")}
        return json.dumps({**base, **fields})

    def test_a_request_writes_a_wave_file_with_its_emotion(self):
        event, fields = chatterbox_worker.handle(self.engine, self.request(exaggeration=0.9, cfg=0.4))
        self.assertEqual((event, fields["id"]), ("done", 3))
        self.assertEqual(self.model.calls[0][1:], (0.9, 0.4))
        with wave.open(str(self.folder / "a.wav"), "rb") as handle:
            self.assertEqual(handle.getframerate(), 24000)
            self.assertGreater(handle.getnframes(), 2400)

    def test_defaults_and_limits_for_emotion_and_pace(self):
        chatterbox_worker.handle(self.engine, self.request())
        self.assertEqual(self.model.calls[0][1:], (0.7, 0.3))
        chatterbox_worker.handle(self.engine, self.request(exaggeration=9, cfg=-1))
        self.assertEqual(self.model.calls[-1][1:], (1.5, 0.0))
        event, fields = chatterbox_worker.handle(self.engine, self.request(exaggeration="lots"))
        self.assertEqual(event, "error")
        self.assertIn("emotion", fields["message"])

    def test_long_text_is_spoken_in_pieces(self):
        text = " ".join(["This sentence has a few words in it."] * 20)
        event, _ = chatterbox_worker.handle(self.engine, self.request(text=text))
        self.assertEqual(event, "done")
        self.assertGreater(len(self.model.calls), 1)
        self.assertTrue(all(len(call[0]) <= chatterbox_worker.MAX_PIECE for call in self.model.calls))

    def test_bad_requests_are_errors_and_the_worker_stays(self):
        for line, words in (("nope", "a request is"), (self.request(text=" "), "no text"),
                            (self.request(out=str(self.folder / "x" / "a.wav")), "cannot write")):  # fmt: skip
            event, fields = chatterbox_worker.handle(self.engine, line)
            self.assertEqual(event, "error")
            self.assertIn(words, fields["message"])
        self.model.fail = "CUDA error"
        event, fields = chatterbox_worker.handle(self.engine, self.request())
        self.assertEqual((event, fields["message"]), ("error", "RuntimeError: CUDA error"))

    def test_serve_stops_at_quit(self):
        sent = []
        lines = [self.request(), "", "quit", self.request(id=9)]
        chatterbox_worker.serve(self.engine, lines, send=lambda event, **fields: sent.append((event, fields["id"])))
        self.assertEqual(sent, [("done", 3)])


class IdleTests(unittest.TestCase):
    def test_lines_come_through_and_the_end_ends_it(self):
        self.assertEqual(list(chatterbox_worker.timed_lines(io.StringIO("a\nb\n"), 5)), ["a\n", "b\n"])

    def test_no_request_for_a_while_ends_it_with_an_idle_event(self):
        class Silent:
            def __iter__(self):
                threading_event = __import__("threading").Event()
                threading_event.wait(5)
                return iter(())

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(list(chatterbox_worker.timed_lines(Silent(), 0.1)), [])
        self.assertIn('"idle"', out.getvalue())


class MainTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.reference = Path(folder.name) / "emma.wav"
        self.reference.write_bytes(b"")

    def test_no_room_ends_it_with_code_4_before_loading(self):
        loads = []
        code, events = run_main(["--reference", str(self.reference)], load=lambda *a: loads.append(a),
                                free=lambda: 2.0)  # fmt: skip
        self.assertEqual(code, 4)
        self.assertEqual(loads, [])
        self.assertTrue(events[0]["no_room"])
        self.assertIn("only 2.0 GB free", events[0]["message"])

    def test_a_missing_reference_clip_is_code_2(self):
        code, events = run_main(["--reference", str(self.reference) + "x"], free=lambda: 8.0)
        self.assertEqual(code, 2)
        self.assertIn("reference voice clip", events[0]["message"])

    def test_with_room_it_loads_warms_up_and_serves(self):
        model = FakeModel()
        code, events = run_main(["--reference", str(self.reference), "--idle-minutes", "0"],
                                load=lambda device, reference: chatterbox_worker.Engine(model), free=lambda: 8.0,
                                stdin=io.StringIO("quit\n"))  # fmt: skip
        self.assertEqual(code, 0)
        self.assertEqual([e["event"] for e in events], ["loading", "ready"])
        self.assertEqual(events[0]["device"], "cuda")
        self.assertEqual(model.calls[0][0], "Hi.")  # the warm-up

    def test_a_load_failure_is_reported(self):
        def broken(device, reference):
            raise RuntimeError("no model files")

        code, events = run_main(["--reference", str(self.reference)], load=broken, free=lambda: 8.0)
        self.assertEqual(code, 1)
        self.assertIn("no model files", events[-1]["message"])


if __name__ == "__main__":
    unittest.main()
