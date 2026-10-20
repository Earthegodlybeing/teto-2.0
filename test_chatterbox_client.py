"""test_chatterbox_client.py - how the window talks to the emotional voice worker (a fake worker, no model, no card).

Run with:  python -m unittest -v
"""
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import chatterbox_client
from test_kokoro_client import FakeWorker


class FakeChatterboxWorker(FakeWorker):
    def say(self, event):
        self.lines.put(("@chatterbox " + json.dumps(event) + "\n").encode())


class GraphicsFreeTests(unittest.TestCase):
    def test_nvidia_smi_answers_in_megabytes(self):
        def run(argv, **kwargs):
            self.assertEqual(argv[0], "nvidia-smi")
            return subprocess.CompletedProcess(argv, 0, stdout="6144\n", stderr="")

        self.assertEqual(chatterbox_client.graphics_free_gb(run), 6.0)

    def test_no_card_or_no_tool_is_none(self):
        def missing(argv, **kwargs):
            raise FileNotFoundError("nvidia-smi")

        self.assertIsNone(chatterbox_client.graphics_free_gb(missing))
        def failed(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 9, stdout="", stderr="no")

        def odd(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 0, stdout="[N/A]\n", stderr="")

        self.assertIsNone(chatterbox_client.graphics_free_gb(failed))
        self.assertIsNone(chatterbox_client.graphics_free_gb(odd))


class ClientTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.python = self.root / "cb" / "python.exe"
        self.python.parent.mkdir()
        self.python.write_bytes(b"")
        (self.root / "chatterbox_worker.py").write_text("")
        (self.root / "voice_models").mkdir()
        self.reference = self.root / "voice_models" / "emma_reference.wav"
        self.reference.write_bytes(b"")
        self.events = []
        self.cond = threading.Condition()
        self.workers = []
        self.auto = "done"
        self.argv = None
        self.env = None
        self.free = 7.0

    def emit(self, kind, event):
        with self.cond:
            self.events.append((kind, event))
            self.cond.notify_all()

    def popen(self, argv, **kwargs):
        self.argv, self.env = argv, kwargs.get("env")
        worker = FakeChatterboxWorker(self.auto)
        self.workers.append(worker)
        return worker

    def client(self, **options):
        options.setdefault("load_wait", 0.2)
        return chatterbox_client.ChatterboxClient(
            self.emit, popen=self.popen, root=self.root, python=self.python, reference=self.reference,
            hf_home=self.root / "hf", free_memory=lambda: self.free, **options,
        )  # fmt: skip

    def ready_client(self, **options):
        client = self.client(**options)
        self.assertIsNone(client.start_if_room())
        self.workers[-1].say({"event": "ready", "device": "cuda", "seconds": 9.0})
        with self.cond:
            self.assertTrue(self.cond.wait_for(lambda: client.ready, 5))
        return client

    def test_it_starts_with_room_and_its_options(self):
        client = self.client(exaggeration=0.9, cfg=0.4, min_free_gb=4.5, idle_minutes=7)
        self.assertIsNone(client.start_if_room())
        self.assertEqual(Path(self.argv[0]), self.python)
        self.assertTrue(self.argv[2].endswith("chatterbox_worker.py"))
        self.assertEqual(self.argv[self.argv.index("--reference") + 1], str(self.reference))
        self.assertEqual(self.argv[self.argv.index("--min-free-gb") + 1], "4.5")
        self.assertEqual(self.argv[self.argv.index("--idle-minutes") + 1], "7.0")
        self.assertEqual(self.env["HF_HOME"], str(self.root / "hf"))
        self.assertEqual(self.env["HF_HUB_OFFLINE"], "1")  # nothing goes online
        self.assertIsNone(client.start_if_room())  # running: not started twice
        self.assertEqual(len(self.workers), 1)
        client.stop()

    def test_without_room_it_does_not_start_and_says_why(self):
        self.free = 2.1
        client = self.client()
        problem = client.start_if_room()
        self.assertIn("only 2.1 GB free", problem)
        self.assertEqual(self.workers, [])

    def test_a_card_that_cannot_be_asked_counts_as_no_room(self):
        self.free = None
        self.assertIn("cannot be asked", self.client().start_if_room())

    def test_missing_parts_are_said(self):
        self.reference.unlink()
        self.assertIn("reference voice clip", self.client().room_problem())
        self.python.unlink()
        self.assertIn("not installed", self.client().room_problem())

    def test_the_request_carries_emotion_and_pace_and_the_respelled_text(self):
        client = self.ready_client(exaggeration=0.8, cfg=0.25, say_as={"Dawid": "Dahvid"})
        client.synthesize("Hi Dawid!", self.root / "a.wav")
        request = self.workers[0].requests[0]
        self.assertEqual(request["text"], "Hi Dahvid!")
        self.assertEqual((request["exaggeration"], request["cfg"]), (0.8, 0.25))
        self.assertNotIn("voice", request)
        client.exaggeration = 1.0  # sent with the next request, no restart
        client.synthesize("Again.", self.root / "b.wav")
        self.assertEqual(self.workers[0].requests[1]["exaggeration"], 1.0)
        client.stop()

    def test_when_not_running_it_starts_and_lets_kokoro_speak_this_one(self):
        client = self.client()
        with self.assertRaises(chatterbox_client.ChatterboxError) as caught:
            client.synthesize("Hello.", self.root / "a.wav")
        self.assertIn("loading", str(caught.exception))
        self.assertEqual(len(self.workers), 1)  # started in the background for the next sentence
        client.stop()

    def test_without_room_a_sentence_fails_at_once_and_nothing_starts(self):
        self.free = 1.0
        with self.assertRaises(chatterbox_client.ChatterboxError) as caught:
            self.client().synthesize("Hello.", self.root / "a.wav")
        self.assertIn("GB free", str(caught.exception))
        self.assertEqual(self.workers, [])

    def test_a_worker_error_reaches_the_caller(self):
        self.auto = "fail"
        client = self.ready_client()
        with self.assertRaises(chatterbox_client.ChatterboxError):
            client.synthesize("Hello.", self.root / "a.wav")
        client.stop()

    def test_its_events_go_out_as_chatterbox(self):
        client = self.client()
        client.start_if_room()
        self.workers[0].say({"event": "loading", "device": "cuda"})
        with self.cond:
            self.assertTrue(self.cond.wait_for(lambda: self.events, 5))
        self.assertEqual(self.events[0], ("chatterbox", {"event": "loading", "device": "cuda"}))
        client.stop()

    def test_after_two_real_failures_it_stays_off_but_idle_and_no_room_do_not_count(self):
        client = self.client()
        for number, code in enumerate((0, 4, 1, 1), start=1):
            self.assertIsNone(client.start_if_room())
            self.workers[-1].end(code)

            def ended(number=number):
                return len([e for _, e in self.events if e.get("event") == "exit"]) >= number

            with self.cond:
                self.assertTrue(self.cond.wait_for(ended, 5))
        self.assertIn("failed 2 times", client.start_if_room())


if __name__ == "__main__":
    unittest.main()
