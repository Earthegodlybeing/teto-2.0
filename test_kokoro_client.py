"""test_kokoro_client.py - how the window talks to the natural voice worker (a fake worker process, no model, no sound).

Run with:  python -m unittest -v
"""
import json
import queue
import tempfile
import threading
import unittest
from pathlib import Path

import kokoro_client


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
        for line in data.decode("utf-8").splitlines():
            if line.strip() == "quit":
                self.end(0)
                continue
            request = json.loads(line)
            self.requests.append(request)
            if self.auto == "done":
                self.say({"event": "done", "id": request["id"], "seconds": 0.1, "out": request["out"]})
            elif self.auto == "fail":
                self.say({"event": "error", "id": request["id"], "message": "no voice called af_nope"})

    def flush(self):
        pass

    def close(self):
        pass

    # stdout
    def read1(self, size):
        try:
            return self.lines.get(timeout=5)
        except queue.Empty:  # the test is over and nobody ended the fake: behave like a closed pipe
            return b""

    # the process
    def say(self, event):
        self.lines.put(("@kokoro " + json.dumps(event) + "\n").encode())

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


class RespellTests(unittest.TestCase):
    def test_whole_words_in_any_case_are_replaced(self):
        self.assertEqual(kokoro_client.respell("Hi Dawid, dawid. DAWID!", {"Dawid": "Dahvid"}),
                         "Hi Dahvid, Dahvid. Dahvid!")  # fmt: skip

    def test_parts_of_other_words_are_left_alone(self):
        self.assertEqual(kokoro_client.respell("Dawidek and Dawid_x", {"Dawid": "Dahvid"}), "Dawidek and Dawid_x")

    def test_an_empty_or_odd_list_changes_nothing(self):
        for table in (None, {}, {"": "x"}, {"Dawid": 5}, {3: "x"}):
            self.assertEqual(kokoro_client.respell("Hi Dawid", table), "Hi Dawid")

    def test_special_characters_in_a_word_are_taken_literally(self):
        self.assertEqual(kokoro_client.respell("C++ and Cxx", {"C++": "C plus plus"}), "C plus plus and Cxx")


class DecodeTests(unittest.TestCase):
    def test_events_are_decoded(self):
        self.assertEqual(kokoro_client.decode('@kokoro {"event": "ready", "voices": 54}\n'),
                         {"event": "ready", "voices": 54})  # fmt: skip

    def test_everything_else_is_a_log_line(self):
        for line in ("loading model", "@kokoro not json", '@kokoro {"no": "event"}', "@kokoro [1]", "", '@rvc {"event": "x"}'):
            self.assertIsNone(kokoro_client.decode(line), line)


class ClientTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / ".venv_kokoro" / "Scripts").mkdir(parents=True)
        (self.root / ".venv_kokoro" / "Scripts" / "python.exe").write_bytes(b"")
        (self.root / "kokoro_worker.py").write_text("")
        (self.root / "voice_models").mkdir()
        (self.root / "voice_models" / "kokoro-v1.0.onnx").write_bytes(b"")
        (self.root / "voice_models" / "voices-v1.0.bin").write_bytes(b"")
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
        options.setdefault("load_wait", 0.2)
        return kokoro_client.KokoroClient(self.emit, popen=self.popen, root=self.root, **options)

    def wait_for_events(self, count):
        with self.cond:
            self.assertTrue(self.cond.wait_for(lambda: len(self.events) >= count, 5), self.events)

    def ready(self, client):
        self.assertIsNone(client.start())
        self.workers[-1].say({"event": "ready", "voices": 54})
        self.wait_for_events(len(self.events) + 1)
        self.assertTrue(client.ready)

    def test_missing_pieces_are_named(self):
        (self.root / "voice_models" / "voices-v1.0.bin").unlink()
        self.assertIn("file is missing", self.client().missing())
        (self.root / ".venv_kokoro" / "Scripts" / "python.exe").unlink()
        self.assertIn("setup_kokoro.py", self.client().missing())
        self.assertIn("setup_kokoro.py", self.client().start())
        self.assertEqual(self.workers, [])

    def test_the_model_files_become_worker_arguments(self):
        self.client().start()
        argv = self.argv
        self.assertTrue(argv[argv.index("--model") + 1].endswith("kokoro-v1.0.onnx"))
        self.assertTrue(argv[argv.index("--voices") + 1].endswith("voices-v1.0.bin"))

    def test_it_is_not_ready_until_the_worker_says_so(self):
        client = self.client()
        client.start()
        self.assertFalse(client.ready)
        self.assertTrue(client.running())
        with self.assertRaises(kokoro_client.KokoroError) as caught:
            client.synthesize("Hello", "b.wav")
        self.assertIn("loading", str(caught.exception))
        self.assertEqual(self.workers[0].requests, [])

    def test_a_sentence_waits_for_the_loading_to_finish(self):
        client = self.client(load_wait=5)
        client.start()
        threading.Timer(0.2, lambda: self.workers[0].say({"event": "ready", "voices": 54})).start()
        client.synthesize("Hello", "b.wav")
        self.assertEqual(self.workers[0].requests[0]["text"], "Hello")

    def test_starting_twice_starts_one_worker(self):
        client = self.client()
        self.assertIsNone(client.start())
        self.assertIsNone(client.start())
        self.assertEqual(len(self.workers), 1)

    def test_a_sentence_is_asked_with_the_voice_and_speed_in_effect(self):
        client = self.client(voice="af_bella", speed=1.1)
        self.ready(client)
        client.synthesize("Hello there", "out.wav")
        request = self.workers[0].requests[0]
        self.assertEqual((request["text"], request["out"], request["voice"], request["speed"]),
                         ("Hello there", "out.wav", "af_bella", 1.1))  # fmt: skip
        client.voice, client.speed = "bf_emma", 0.9  # changed from the Settings page: no restart needed
        client.synthesize("Again", "out2.wav")
        again = self.workers[0].requests[1]
        self.assertEqual((again["voice"], again["speed"]), ("bf_emma", 0.9))
        self.assertNotEqual(request["id"], again["id"])

    def test_words_on_the_say_as_list_are_sent_respelled(self):
        client = self.client(say_as={"Dawid": "Dahvid"})
        self.ready(client)
        client.synthesize("Hi Dawid! DAWID?", "out.wav")
        self.assertEqual(self.workers[0].requests[0]["text"], "Hi Dahvid! Dahvid?")

    def test_the_end_fade_is_sent_with_every_request(self):
        client = self.client(fade=0.3)
        self.ready(client)
        client.synthesize("Hi", "out.wav")
        client.fade = 0.1  # changed from the Settings page: no restart needed
        client.synthesize("Again", "out2.wav")
        self.assertEqual([r["fade"] for r in self.workers[0].requests], [0.3, 0.1])

    def test_the_window_sees_the_events_but_not_the_answers(self):
        client = self.client()
        self.ready(client)
        client.synthesize("Hello", "out.wav")
        self.assertEqual([e["event"] for _, e in self.events], ["ready"])  # the done went to the waiting caller

    def test_a_failed_sentence_raises_with_the_reason(self):
        self.auto = "fail"
        client = self.client()
        self.ready(client)
        with self.assertRaises(kokoro_client.KokoroError) as caught:
            client.synthesize("Hello", "out.wav")
        self.assertEqual(str(caught.exception), "no voice called af_nope")

    def test_no_answer_in_time_raises(self):
        self.auto = None
        client = self.client()
        self.ready(client)
        with self.assertRaises(kokoro_client.KokoroError) as caught:
            client.synthesize("Hello", "out.wav", timeout=0.2)
        self.assertIn("too long", str(caught.exception))

    def test_a_dying_worker_releases_the_waiting_caller_and_reports_the_exit(self):
        self.auto = None
        client = self.client()
        self.ready(client)
        result = []

        def ask():
            try:
                client.synthesize("Hello", "out.wav", timeout=5)
            except kokoro_client.KokoroError as exc:
                result.append(str(exc))

        thread = threading.Thread(target=ask)
        thread.start()
        while not self.workers[0].requests:
            threading.Event().wait(0.01)
        self.workers[0].end(1)
        thread.join(5)
        self.assertEqual(result, ["the natural voice stopped"])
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
            with self.assertRaises(kokoro_client.KokoroError):
                client.synthesize("Hello", "out.wav")
            self.assertEqual(len(self.workers), expected)
            self.workers[-1].end(1)
            self.wait_for_events(len(self.events) + 1)
        with self.assertRaises(kokoro_client.KokoroError) as caught:
            client.synthesize("Hello", "out.wav")
        self.assertIn("not running", str(caught.exception))
        self.assertEqual(len(self.workers), 3)

    def test_a_worker_that_has_never_been_started_is_started_by_the_first_sentence(self):
        client = self.client()
        with self.assertRaises(kokoro_client.KokoroError):  # still loading: the Windows voice speaks this one
            client.synthesize("Hello", "out.wav")
        self.assertEqual(len(self.workers), 1)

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
