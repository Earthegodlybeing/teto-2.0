"""test_rvc_client.py - how the window talks to the Teto voice worker (a fake worker process, no model, no sound).

Run with:  python -m unittest -v
"""
import json
import queue
import tempfile
import threading
import unittest
from pathlib import Path

import rvc_client


class FakeWorker:
    """Looks like a subprocess.Popen: lines the test puts in come out of stdout, requests written to stdin are kept."""

    def __init__(self, auto=None):
        self.lines = queue.Queue()
        self.requests = []
        self.returncode = None
        self.killed = False
        self.auto = auto  # None: answer nothing; "done": answer every request with done; "fail": with an error
        self.stdin = self
        self.stdout = self

    # stdin
    def write(self, data):
        text = data.decode("utf-8")
        for line in text.splitlines():
            if line.strip() == "quit":
                self.end(0)
                continue
            request = json.loads(line)
            self.requests.append(request)
            if self.auto == "done":
                self.say({"event": "done", "id": request["id"], "seconds": 0.1, "out": request["out"]})
            elif self.auto == "fail":
                self.say({"event": "error", "id": request["id"], "message": "bad audio"})

    def flush(self):
        pass

    def close(self):
        pass

    # stdout
    def read1(self, size):
        try:
            return self.lines.get(timeout=5)
        except queue.Empty:  # the test is over and nobody ended the fake: behave like a closed pipe
            return b""  # (raising here printed a scary traceback from the reader thread in every test run)

    # the process
    def say(self, event):
        self.lines.put(("@rvc " + json.dumps(event) + "\n").encode())

    def end(self, code):
        self.returncode = code
        self.lines.put(b"")

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.killed = True
        self.end(-9)


class DecodeTests(unittest.TestCase):
    def test_events_are_decoded(self):
        self.assertEqual(rvc_client.decode('@rvc {"event": "ready", "device": "cuda:0"}\n'),
                         {"event": "ready", "device": "cuda:0"})  # fmt: skip

    def test_everything_else_is_a_log_line(self):
        for line in ("loading model", "@rvc not json", '@rvc {"no": "event"}', '@rvc [1]', ""):
            self.assertIsNone(rvc_client.decode(line), line)


class ClientTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / ".venv_rvc" / "Scripts").mkdir(parents=True)
        (self.root / ".venv_rvc" / "Scripts" / "python.exe").write_bytes(b"")
        (self.root / "rvc_worker.py").write_text("")
        (self.root / "voice_models").mkdir()
        (self.root / "voice_models" / "teto.pth").write_bytes(b"")
        self.events = []
        self.cond = threading.Condition()
        self.workers = []
        self.auto = "done"
        self.argv = None

    def emit(self, kind, event):
        with self.cond:
            self.events.append((kind, event))
            self.cond.notify_all()

    def popen(self, argv, **kwargs):
        self.argv = argv
        worker = FakeWorker(self.auto)
        self.workers.append(worker)
        return worker

    def client(self, **options):
        return rvc_client.RvcClient(self.emit, popen=self.popen, root=self.root, **options)

    def wait_for_events(self, count):
        with self.cond:
            self.assertTrue(self.cond.wait_for(lambda: len(self.events) >= count, 5), self.events)

    def ready(self, client):
        self.assertIsNone(client.start())
        self.workers[-1].say({"event": "ready", "device": "cuda:0"})
        self.wait_for_events(len(self.events) + 1)
        self.assertTrue(client.ready)

    def test_missing_pieces_are_named(self):
        (self.root / "voice_models" / "teto.pth").unlink()
        self.assertIn("voice model is missing", self.client().missing())
        (self.root / ".venv_rvc" / "Scripts" / "python.exe").unlink()
        self.assertIn("setup_rvc.py", self.client().missing())
        self.assertIn("setup_rvc.py", self.client().start())
        self.assertEqual(self.workers, [])

    def test_the_options_become_worker_arguments(self):
        client = self.client(device="cpu", pitch=2, f0="harvest", index_rate=0.7, rms_mix_rate=0.0, protect=0.5)
        client.start()
        argv = self.argv
        self.assertEqual(argv[argv.index("--device") + 1], "cpu")
        self.assertEqual(argv[argv.index("--pitch") + 1], "2")
        self.assertEqual(argv[argv.index("--f0") + 1], "harvest")
        self.assertEqual(argv[argv.index("--index-rate") + 1], "0.7")
        self.assertEqual(argv[argv.index("--rms-mix-rate") + 1], "0.0")
        self.assertEqual(argv[argv.index("--protect") + 1], "0.5")
        self.assertTrue(argv[argv.index("--model") + 1].endswith("teto.pth"))
        self.assertNotIn("--no-steady-pitch", argv)  # the pitch repair is on unless switched off
        self.assertNotIn("--no-fix-squeaks", argv)  # so is the squeak repair

    def test_the_pitch_repair_can_be_switched_off(self):
        self.client(steady_pitch=False).start()
        self.assertIn("--no-steady-pitch", self.argv)

    def test_the_squeak_repair_can_be_switched_off(self):
        self.client(fix_squeaks=False).start()
        self.assertIn("--no-fix-squeaks", self.argv)

    def test_a_pitch_ceiling_is_passed_only_when_set(self):
        self.client().start()
        self.assertNotIn("--pitch-ceiling", self.argv)
        self.client(pitch_ceiling=380).start()
        self.assertEqual(self.argv[self.argv.index("--pitch-ceiling") + 1], "380.0")

    def test_it_is_not_ready_until_the_worker_says_so(self):
        client = self.client()
        client.start()
        self.assertFalse(client.ready)
        self.assertTrue(client.running())
        with self.assertRaises(rvc_client.RvcError) as caught:
            client.convert("a.wav", "b.wav")
        self.assertIn("loading", str(caught.exception))
        self.assertEqual(self.workers[0].requests, [])

    def test_starting_twice_starts_one_worker(self):
        client = self.client()
        self.assertIsNone(client.start())
        self.assertIsNone(client.start())
        self.assertEqual(len(self.workers), 1)

    def test_a_conversion_is_asked_and_answered(self):
        client = self.client()
        self.ready(client)
        client.convert("in.wav", "out.wav")
        request = self.workers[0].requests[0]
        self.assertEqual((request["in"], request["out"]), ("in.wav", "out.wav"))
        client.convert("in2.wav", "out2.wav")
        self.assertNotEqual(self.workers[0].requests[0]["id"], self.workers[0].requests[1]["id"])

    def test_the_worker_sees_its_events_but_not_the_answers(self):
        client = self.client()
        self.ready(client)
        client.convert("in.wav", "out.wav")
        self.assertEqual([e["event"] for _, e in self.events], ["ready"])  # the done went to the waiting caller

    def test_a_failed_conversion_raises_with_the_reason(self):
        self.auto = "fail"
        client = self.client()
        self.ready(client)
        with self.assertRaises(rvc_client.RvcError) as caught:
            client.convert("in.wav", "out.wav")
        self.assertEqual(str(caught.exception), "bad audio")

    def test_no_answer_in_time_raises(self):
        self.auto = None
        client = self.client()
        self.ready(client)
        with self.assertRaises(rvc_client.RvcError) as caught:
            client.convert("in.wav", "out.wav", timeout=0.2)
        self.assertIn("too long", str(caught.exception))

    def test_a_dying_worker_releases_the_waiting_caller_and_reports_the_exit(self):
        self.auto = None
        client = self.client()
        self.ready(client)
        result = []

        def ask():
            try:
                client.convert("in.wav", "out.wav", timeout=5)
            except rvc_client.RvcError as exc:
                result.append(str(exc))

        thread = threading.Thread(target=ask)
        thread.start()
        while not self.workers[0].requests:
            threading.Event().wait(0.01)
        self.workers[0].end(1)
        thread.join(5)
        self.assertEqual(result, ["the real voice stopped"])
        self.wait_for_events(2)
        exit_event = self.events[-1][1]
        self.assertEqual((exit_event["event"], exit_event["code"], exit_event["current"]), ("exit", 1, True))
        self.assertFalse(client.ready)

    def test_a_dead_worker_is_restarted_by_the_next_sentence_but_not_forever(self):
        client = self.client()
        self.ready(client)
        self.workers[0].end(1)
        self.wait_for_events(2)
        for expected in (2, 3):
            with self.assertRaises(rvc_client.RvcError):
                client.convert("in.wav", "out.wav")
            self.assertEqual(len(self.workers), expected)
            self.workers[-1].end(1)
            self.wait_for_events(len(self.events) + 1)
        with self.assertRaises(rvc_client.RvcError) as caught:
            client.convert("in.wav", "out.wav")
        self.assertIn("not running", str(caught.exception))
        self.assertEqual(len(self.workers), 3)

    def test_stop_asks_politely_and_reports_nothing_as_current(self):
        client = self.client()
        self.ready(client)
        self.assertTrue(client.stop())
        self.wait_for_events(2)
        self.assertFalse(self.events[-1][1]["current"])
        self.assertFalse(client.ready)
        self.assertFalse(client.stop())


if __name__ == "__main__":
    unittest.main()
