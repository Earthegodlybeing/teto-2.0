"""test_llm.py - runs against a local mock server, not your real LM Studio.

Run with:  python -m unittest -v   (or: pytest -v)
"""
import contextlib
import json
import logging
import socket
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler
from typing import ClassVar
from unittest import mock

import config
import llm
import testbrowser

MODELS = ["neru", "qwen-miku", "google/gemma-4-e4b"]


class Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list] = []
    status: ClassVar[int] = 200
    delay: ClassVar[float] = 0.0
    reply: ClassVar[dict] = {}
    native: ClassVar[dict] = {}
    lists: ClassVar[int] = 0  # GET /models calls  # path -> (status, body) for LM Studio's own API

    def log_message(self, *args):
        pass

    def _send(self, status, body):
        raw = json.dumps(body).encode("utf-8")
        # The timeout test makes the client hang up before we reply; ignore that.
        with contextlib.suppress(ConnectionError):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    def do_GET(self):
        if self.path.startswith("/api/"):
            status, body = type(self).native.get(self.path, (404, {"error": "nope"}))
            self._send(status, body)
            return
        type(self).lists += 1
        self._send(200, {"data": [{"id": m} for m in MODELS]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append(body)
        time.sleep(type(self).delay)
        self._send(type(self).status, type(self).reply)


def answer(content, finish="stop"):
    return {"choices": [{"message": {"content": content}, "finish_reason": finish}]}


class LLMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = testbrowser.QuietServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.old_url = config.BASE_URL
        config.BASE_URL = f"http://127.0.0.1:{cls.server.server_port}/v1"
        # Keep expected warnings out of the test output (assertLogs still captures them).
        cls.old_level = logging.getLogger("llm").level
        logging.getLogger("llm").setLevel(logging.ERROR)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()  # release the listening socket
        config.BASE_URL = cls.old_url
        logging.getLogger("llm").setLevel(cls.old_level)

    def setUp(self):
        llm._warned.clear()
        llm.forget_models()  # each test starts without a remembered model list
        Handler.lists = 0
        Handler.seen = []
        Handler.status = 200
        Handler.delay = 0.0
        Handler.reply = answer("hello")
        Handler.native = {}

    def test_the_model_list_is_asked_for_once_not_on_every_call(self):
        for _ in range(3):
            llm.chat([{"role": "user", "content": "x"}], model="teto")
        self.assertEqual(Handler.lists, 1)
        self.assertEqual(llm.cached_models(max_age=0), MODELS)  # max_age 0: asks again
        self.assertEqual(Handler.lists, 2)

    def test_an_unknown_name_is_looked_up_fresh_once_before_it_fails(self):
        llm._listing[config.BASE_URL] = (time.monotonic(), ["old-model"])  # a stale list without teto
        self.assertEqual(llm.chat([{"role": "user", "content": "x"}], model="teto"), "hello")
        self.assertEqual(Handler.lists, 1)

    def test_list_models(self):
        self.assertEqual(llm.list_models(), MODELS)

    def test_loaded_models_from_the_v1_api(self):
        Handler.native = {"/api/v1/models": (200, {"models": [
            {"type": "llm", "key": "qwen-miku", "loaded_instances": [{"id": "qwen-miku"}]},
            {"type": "llm", "key": "neru", "loaded_instances": []},
            {"type": "embedding", "key": "embed", "loaded_instances": [{"id": "embed"}]},
        ]})}  # fmt: skip
        self.assertEqual(llm.loaded_models(), {"qwen-miku"})

    def test_loaded_models_nothing_loaded_is_an_empty_set_not_none(self):
        Handler.native = {"/api/v1/models": (200, {"models": []})}
        self.assertEqual(llm.loaded_models(), set())

    def test_loaded_models_falls_back_to_v0(self):
        Handler.native = {"/api/v0/models": (200, {"data": [
            {"id": "neru", "type": "llm", "state": "loaded"},
            {"id": "qwen-miku", "type": "llm", "state": "not-loaded"},
        ]})}  # fmt: skip
        self.assertEqual(llm.loaded_models(), {"neru"})

    def test_loaded_models_unknown_when_the_server_cannot_say(self):
        self.assertIsNone(llm.loaded_models())  # both endpoints answer 404
        Handler.native = {"/api/v1/models": (200, {"surprise": 1})}
        self.assertIsNone(llm.loaded_models())

    def test_alias_resolution(self):
        self.assertEqual(llm.resolve_model("teto"), "google/gemma-4-e4b")
        self.assertEqual(llm.resolve_model("miku"), "qwen-miku")
        self.assertEqual(llm.resolve_model("neru"), "neru")
        self.assertEqual(llm.resolve_model("ese-ai", ["qwen-miku", "neru", "ese-gf"]), "ese-gf")
        self.assertEqual(llm.resolve_model("qwen-miku"), "qwen-miku")
        with self.assertRaises(llm.LLMError):
            llm.resolve_model("diablo")

    def test_ambiguous_alias_warns_and_uses_the_first_match(self):
        available = ["gemma-4-e4b-it-q5_k_m", "gemma-4-e4b-uncensored-q6", "neru"]
        with self.assertLogs("llm", level="WARNING") as logs:
            chosen = llm.resolve_model("teto", available)
        self.assertEqual(chosen, "gemma-4-e4b-it-q5_k_m")
        self.assertIn("matches several", logs.output[0])

    def test_ambiguity_warning_is_logged_only_once(self):
        available = ["gemma-4-e4b-it-q5_k_m", "gemma-4-e4b-uncensored-q6", "neru"]
        with self.assertLogs("llm", level="WARNING") as logs:
            llm.resolve_model("teto", available)
            llm.resolve_model("teto", available)
        self.assertEqual(len(logs.output), 1)

    def test_exact_id_first_in_config_removes_the_ambiguity(self):
        available = ["gemma-4-e4b-it-q5_k_m", "gemma-4-e4b-uncensored-q6", "neru"]
        pinned = {"teto": ["gemma-4-e4b-it-q5_k_m", "gemma"]}
        with (
            mock.patch.dict(config.MODEL_ALIASES, pinned),
            self.assertNoLogs("llm", level="WARNING"),
        ):
            chosen = llm.resolve_model("teto", available)
        self.assertEqual(chosen, "gemma-4-e4b-it-q5_k_m")

    def test_chat_payload_and_reply(self):
        out = llm.chat(
            [{"role": "user", "content": "hi"}], model="teto", temperature=0.2
        )
        self.assertEqual(out, "hello")
        sent = Handler.seen[0]
        self.assertEqual(sent["model"], "google/gemma-4-e4b")
        self.assertEqual(sent["temperature"], 0.2)

    def test_usage_is_reported_when_asked_for(self):
        Handler.reply = {**answer("hello"), "usage": {"prompt_tokens": 2310, "completion_tokens": 71, "total_tokens": 2381}}
        usage = {}
        llm.chat([{"role": "user", "content": "hi"}], model="teto", usage=usage)
        self.assertEqual((usage["prompt_tokens"], usage["completion_tokens"]), (2310, 71))
        self.assertGreaterEqual(usage["seconds"], 0.0)
        self.assertNotIn("total_tokens", usage)
        self.assertNotIn("usage", Handler.seen[0])  # nothing extra is sent to the server

    def test_hidden_thinking_is_counted_so_a_slow_step_can_be_explained(self):
        message = {"content": "ok", "reasoning_content": "x" * 1800}
        Handler.reply = {"choices": [{"message": message, "finish_reason": "stop"}]}
        usage = {}
        self.assertEqual(llm.chat([{"role": "user", "content": "hi"}], model="teto", usage=usage), "ok")
        self.assertEqual(usage["thought_chars"], 1800)
        Handler.reply = answer("<think>hmm</think>ok")
        usage = {}
        self.assertEqual(llm.chat([{"role": "user", "content": "hi"}], model="teto", usage=usage), "ok")
        self.assertEqual(usage["thought_chars"], len("<think>hmm</think>"))

    def test_a_server_that_reports_no_usage_still_gives_the_request_time(self):
        for odd in ({}, {"usage": None}, {"usage": {"prompt_tokens": "many", "completion_tokens": True}}):
            Handler.reply = {**answer("hello"), **odd}
            usage = {}
            self.assertEqual(llm.chat([{"role": "user", "content": "hi"}], model="teto", usage=usage), "hello")
            self.assertEqual(list(usage), ["seconds"])

    def test_think_is_sent_as_reasoning_effort_only_when_asked(self):
        llm.chat([{"role": "user", "content": "hi"}], model="teto")
        self.assertNotIn("reasoning_effort", Handler.seen[-1])  # the model's own setting in LM Studio
        llm.chat([{"role": "user", "content": "hi"}], model="teto", think=True)
        self.assertEqual(Handler.seen[-1]["reasoning_effort"], "medium")
        llm.chat([{"role": "user", "content": "hi"}], model="teto", think=False)
        self.assertEqual(Handler.seen[-1]["reasoning_effort"], "none")

    def test_images_attach_to_last_user_message(self):
        llm.chat([{"role": "user", "content": "look"}], model="miku", images=["QUJD"])
        content = Handler.seen[0]["messages"][-1]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "look"})
        self.assertEqual(content[1]["image_url"]["url"], "data:image/jpeg;base64,QUJD")

    def test_images_without_user_message_rejected(self):
        with self.assertRaises(llm.LLMError):
            llm.chat([{"role": "system", "content": "x"}], model="miku", images=["QUJD"])

    def test_json_schema_sets_response_format(self):
        schema = {"type": "object", "properties": {"a": {"type": "string"}}}
        llm.chat([{"role": "user", "content": "x"}], model="teto", json_schema=schema)
        fmt = Handler.seen[0]["response_format"]
        self.assertEqual(fmt["type"], "json_schema")
        self.assertEqual(fmt["json_schema"]["schema"], schema)

    def test_think_blocks_are_stripped(self):
        cases = {
            "<think>hmm</think>ok": "ok",
            "plan</think>ok": "ok",
            "ok<think>never finished": "ok",
        }
        for raw, expected in cases.items():
            Handler.reply = answer(raw)
            out = llm.chat([{"role": "user", "content": "x"}], model="neru")
            self.assertEqual(out, expected, raw)

    def test_length_cutoff_is_logged(self):
        Handler.reply = answer("partial answer", finish="length")
        with self.assertLogs("llm", level="WARNING") as logs:
            out = llm.chat([{"role": "user", "content": "x"}], model="teto")
        self.assertEqual(out, "partial answer")
        self.assertIn("max_tokens", logs.output[0])

    def test_unclosed_think_is_logged(self):
        Handler.reply = answer("ok<think>never finished")
        with self.assertLogs("llm", level="WARNING") as logs:
            out = llm.chat([{"role": "user", "content": "x"}], model="teto")
        self.assertEqual(out, "ok")
        self.assertIn("unclosed", logs.output[0])

    def test_empty_answer_after_length_mentions_max_tokens(self):
        Handler.reply = answer("<think>still thinking", finish="length")
        with self.assertRaises(llm.LLMError) as ctx:
            llm.chat([{"role": "user", "content": "x"}], model="neru")
        self.assertIn("max_tokens", str(ctx.exception))

    def test_http_error_becomes_llmerror(self):
        Handler.status = 400
        Handler.reply = {"error": "model not loaded"}
        with self.assertRaises(llm.LLMError) as ctx:
            llm.chat([{"role": "user", "content": "x"}], model="teto")
        self.assertIn("400", str(ctx.exception))
        self.assertIn("model not loaded", str(ctx.exception))

    def test_timeout_becomes_llmerror(self):
        Handler.delay = 0.6
        with self.assertRaises(llm.LLMError) as ctx:
            llm.chat([{"role": "user", "content": "x"}], model="teto", timeout=0.2)
        self.assertIn("Timed out", str(ctx.exception))

    def test_unreachable_server_becomes_llmerror(self):
        old = config.BASE_URL
        config.BASE_URL = "http://127.0.0.1:9/v1"
        try:
            with self.assertRaises(llm.LLMError):
                llm.list_models(timeout=1)
        finally:
            config.BASE_URL = old

    def test_garbage_response_shape(self):
        Handler.reply = {"nope": 1}
        with self.assertRaises(llm.LLMError):
            llm.chat([{"role": "user", "content": "x"}], model="teto")

    def test_a_server_that_hangs_up_mid_answer_is_an_llmerror_not_a_crash(self):
        # LM Studio crashing or unloading the model while it answers: urllib does NOT wrap this
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        port = listener.getsockname()[1]

        def hang_up(half_answer):
            for _ in range(2):
                conn, _ = listener.accept()
                with conn:
                    conn.recv(65536)
                    if half_answer:  # headers promise 1000 bytes, only a few arrive
                        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n{\"choi")
                half_answer = True

        threading.Thread(target=hang_up, args=(False,), daemon=True).start()
        with mock.patch.object(config, "BASE_URL", f"http://127.0.0.1:{port}/v1"):
            for case in ("no answer at all", "half an answer"):
                with self.subTest(case=case), self.assertRaises(llm.LLMError) as ctx:
                    llm._request("/chat/completions", {"x": 1}, timeout=5)
                self.assertIn("broke during the answer", str(ctx.exception))

    def test_the_local_server_is_never_reached_through_a_proxy(self):
        # a VPN or system proxy must not sit between Teto and LM Studio on the same PC
        dead_proxy = {"http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}
        with mock.patch.dict("os.environ", dead_proxy), mock.patch.object(urllib.request, "_opener", None):
            self.assertEqual(llm.list_models(), MODELS)

if __name__ == "__main__":
    unittest.main()
