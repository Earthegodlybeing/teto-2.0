"""test_models.py - fake loaded/available/resolve/chat functions, a fake clock; no server.

Run with:  python -m unittest -v
"""
import unittest

import llm
import models

AVAILABLE = ["gemma-teto", "qwen-miku", "neru", "ese-gf"]


def resolve(alias, available=None):
    ids = {"teto": "gemma-teto", "miku": "qwen-miku", "neru": "neru", "ese-ai": "ese-gf"}
    if alias in ids:
        return ids[alias]
    raise llm.LLMError(f"No model matching '{alias}'")


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def build(loaded, chat=None):
    notes = []
    clock = Clock()
    state = {"loaded": loaded}

    def fake_chat(messages, *, model, **kwargs):
        clock.now += 20.0  # every call "takes" 20 s
        return "reply"

    manager = models.ModelManager(
        notify=notes.append,
        loaded=lambda: state["loaded"],
        available=lambda: AVAILABLE,
        resolve=resolve,
        chat=chat or fake_chat,
        clock=clock,
    )
    return manager, notes, state


class BeforeSwapTests(unittest.TestCase):
    def test_it_is_called_before_a_swap_only(self):
        manager, _, _ = build({"gemma-teto"})
        calls = []
        manager.before_swap = lambda: calls.append("free")
        manager.chat([], model="teto")  # loaded: no swap
        self.assertEqual(calls, [])
        manager.chat([], model="miku")  # a swap: the graphics memory is freed first
        self.assertEqual(calls, ["free"])

    def test_its_failure_is_noted_and_the_chat_goes_on(self):
        manager, notes, _ = build({"gemma-teto"})

        def broken():
            raise RuntimeError("busy")

        manager.before_swap = broken
        self.assertEqual(manager.chat([], model="miku"), "reply")
        self.assertIn("could not free graphics memory first: busy", notes[-1])


class PlanTests(unittest.TestCase):
    def test_already_loaded_means_no_swap(self):
        manager, _, _ = build({"gemma-teto"})
        plan = manager.plan("teto")
        self.assertEqual((plan.state, plan.certain, plan.seconds), ("loaded", True, 0.0))

    def test_other_model_loaded_means_swap_with_default_estimate(self):
        manager, _, _ = build({"gemma-teto"})
        plan = manager.plan("miku")
        self.assertEqual((plan.state, plan.certain, plan.seconds), ("swap", True, 20))
        self.assertEqual(manager.plan("neru").seconds, 90)  # per-alias guess

    def test_nothing_loaded_is_a_swap_too(self):
        manager, _, _ = build(set())
        self.assertEqual(manager.plan("teto").state, "swap")

    def test_unknown_server_state_falls_back_to_our_last_call(self):
        manager, _, _ = build(None)
        self.assertEqual(manager.plan("teto").state, "unknown")
        manager.chat([], model="teto")
        self.assertEqual(manager.plan("teto").state, "loaded")
        plan = manager.plan("miku")
        self.assertEqual((plan.state, plan.certain), ("swap", False))

    def test_unknown_alias_raises(self):
        manager, _, _ = build(set())
        with self.assertRaises(llm.LLMError):
            manager.plan("diablo")


class ChatTests(unittest.TestCase):
    def test_no_notice_when_loaded(self):
        manager, notes, _ = build({"gemma-teto"})
        self.assertEqual(manager.chat([], model="teto"), "reply")
        self.assertEqual(notes, [])
        self.assertEqual(manager.measured, {})

    def test_notice_before_the_call_and_swap_time_is_learned(self):
        order = []

        def chat(messages, *, model, **kwargs):
            order.append("chat")
            return "ok"

        manager, _, _ = build({"gemma-teto"}, chat=chat)
        manager._notify = lambda text: order.append(text)
        manager.chat([], model="miku")
        self.assertEqual(order[1], "chat")  # the warning came first
        self.assertIn("loading miku", order[0])
        self.assertIn("about 20 s", order[0])

    def test_measured_time_replaces_the_guess(self):
        manager, notes, state = build({"gemma-teto"})
        manager.chat([], model="miku")  # fake clock: 20 s
        self.assertEqual(manager.measured["qwen-miku"], 20.0)
        state["loaded"] = {"gemma-teto"}
        manager.chat([], model="miku")
        self.assertIn("about 20 s", notes[-1])

    def test_uncertain_swap_says_probably(self):
        manager, notes, _ = build(None)
        manager.chat([], model="teto")
        manager.chat([], model="miku")
        self.assertIn("probably", notes[-1])

    def test_kwargs_are_passed_through(self):
        seen = {}

        def chat(messages, *, model, **kwargs):
            seen.update(kwargs, model=model)
            return "x"

        manager, _, _ = build({"gemma-teto"}, chat=chat)
        manager.chat([], model="teto", temperature=0.1, max_tokens=7)
        self.assertEqual(seen, {"model": "teto", "temperature": 0.1, "max_tokens": 7})

    def test_failed_call_is_not_recorded_and_the_error_propagates(self):
        def chat(messages, *, model, **kwargs):
            raise llm.LLMError("boom")

        manager, _, _ = build({"gemma-teto"}, chat=chat)
        with self.assertRaises(llm.LLMError):
            manager.chat([], model="miku")
        self.assertEqual(manager.measured, {})
        self.assertIsNone(manager._last_id)

    def test_status_check_failure_never_blocks_the_chat(self):
        manager, notes, _ = build({"gemma-teto"})
        manager._available = lambda: (_ for _ in ()).throw(llm.LLMError("server down"))
        self.assertEqual(manager.chat([], model="teto"), "reply")
        self.assertEqual(notes, [])


class StatusTests(unittest.TestCase):
    def test_lines_show_loaded_and_not_loaded(self):
        manager, _, _ = build({"qwen-miku"})
        lines = manager.status_lines()
        self.assertEqual(len(lines), 4)
        self.assertIn("miku  qwen-miku: LOADED", lines[1])
        self.assertIn("not loaded (swap ~20 s)", lines[0])
        self.assertIn("~90 s", lines[2])
        self.assertIn("ese-ai ese-gf: not loaded", lines[3])

    def test_unknown_state_is_said_plainly(self):
        manager, _, _ = build(None)
        self.assertIn("cannot say", manager.status_lines()[0])

    def test_missing_model_and_server_down(self):
        manager, _, _ = build(set())
        manager._resolve = lambda alias, available=None: (_ for _ in ()).throw(
            llm.LLMError("nope")
        )
        self.assertIn("not found in LM Studio", manager.status_lines()[0])
        manager._available = lambda: (_ for _ in ()).throw(llm.LLMError("down"))
        self.assertTrue(manager.status_lines()[0].startswith("[error]"))


class SummaryTests(unittest.TestCase):
    def test_summary_names_the_loaded_personas(self):
        self.assertEqual(build({"qwen-miku"})[0].loaded_summary(), "miku")
        self.assertEqual(build({"qwen-miku", "neru"})[0].loaded_summary(), "miku, neru")

    def test_summary_nothing_unknown_and_offline(self):
        self.assertEqual(build(set())[0].loaded_summary(), "none loaded")
        self.assertEqual(build(None)[0].loaded_summary(), "unknown")
        manager = build(set())[0]
        manager._available = lambda: (_ for _ in ()).throw(llm.LLMError("down"))
        self.assertEqual(manager.loaded_summary(), "LM Studio offline")


if __name__ == "__main__":
    unittest.main()
