"""test_agents.py - llm.chat is mocked, so no server is needed.

Run with:  python -m unittest -v
"""
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agents
import llm


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = agents.get_agent("teto")

    def test_system_prompt_loaded_and_clean(self):
        prompt = self.agent.system_prompt
        self.assertIn("Teto", prompt)
        self.assertIsNone(re.search(r"ngrok|twilio", prompt, re.IGNORECASE))

    def test_miku_is_a_candid_chat_companion_with_privacy_guardrails(self):
        prompt = agents.get_agent("miku").system_prompt.lower()
        for trait in ("soft, cute, warm, sweet, playful", "swearing, profanity", "adult themes", "do not bleep"):
            self.assertIn(trait, prompt)
        for guardrail in ("private account names or ids", "phone numbers", "long identifying numbers", "passwords",
                          "tokens", "verification or recovery codes", "financial details", "ordinary numbers"):
            self.assertIn(guardrail, prompt)

    def test_all_personas_load_and_are_clean(self):
        for name in agents.PERSONAS:
            with self.subTest(persona=name):
                prompt = agents.get_agent(name).system_prompt
                self.assertTrue(prompt)
                self.assertIsNone(re.search(r"ngrok|twilio", prompt, re.IGNORECASE))

    def test_first_call_shape(self):
        with mock.patch("llm.chat", return_value="hey") as chat:
            self.assertEqual(self.agent.say("  hi  "), "hey")
        messages = chat.call_args.args[0]
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[-1], {"role": "user", "content": "hi"})
        self.assertEqual(chat.call_args.kwargs["model"], "teto")

    def test_history_is_sent_on_next_call(self):
        with mock.patch("llm.chat", return_value="one") as chat:
            self.agent.say("first")
            chat.return_value = "two"
            self.agent.say("second")
        sent = chat.call_args.args[0]
        self.assertEqual([m["content"] for m in sent[1:]], ["first", "one", "second"])

    def test_context_is_added_to_the_message_and_remembered(self):
        with mock.patch("llm.chat", return_value="ok") as chat:
            self.agent.say("did it work?", context="Desktop control log: opened x")
        sent = chat.call_args.args[0][-1]["content"]
        self.assertEqual(sent, "[Desktop control log: opened x]\ndid it work?")
        self.assertEqual(self.agent.history[0]["content"], sent)

    def test_long_term_memory_goes_into_one_call_but_never_into_the_history(self):
        with mock.patch("llm.chat", return_value="ok") as chat:
            self.agent.say("what music do I like?", memory="Long-term memory:\n- #1 I like zebra-step")
            first = chat.call_args.args[0]
            self.agent.say("thanks")
            second = chat.call_args.args[0]
        self.assertEqual([m["role"] for m in first], ["system", "user"])  # still ONE system message
        self.assertTrue(first[0]["content"].endswith("Long-term memory:\n- #1 I like zebra-step"))
        self.assertNotIn("zebra-step", second[0]["content"])
        self.assertNotIn("zebra-step", " ".join(m["content"] for m in self.agent.history))

    def test_failed_call_leaves_history_untouched(self):
        with (
            mock.patch("llm.chat", side_effect=llm.LLMError("boom")),
            self.assertRaises(llm.LLMError),
        ):
            self.agent.say("hi")
        self.assertEqual(self.agent.history, [])

    def test_history_is_trimmed(self):
        small = agents.Agent(agents.PERSONAS["teto"], max_turns=2)
        with mock.patch("llm.chat", return_value="r"):
            for i in range(5):
                small.say(f"m{i}")
        self.assertEqual(len(small.history), 4)
        self.assertEqual(small.history[0]["content"], "m3")

    def test_images_are_passed_but_not_stored(self):
        with mock.patch("llm.chat", return_value="seen") as chat:
            self.agent.say("look", images=["QUJD"])
        self.assertEqual(chat.call_args.kwargs["images"], ["QUJD"])
        self.assertNotIn("QUJD", str(self.agent.history))

    def test_missing_prompt_file_has_clear_error(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(agents, "PROMPT_DIR", Path(tmp)),
            self.assertRaises(FileNotFoundError) as ctx,
        ):
            agents.get_agent("teto")
        self.assertIn("Prompt file missing", str(ctx.exception))

    def write_prompts(self, folder, with_profile):
        for name in ("teto.md", "miku.md", "neru.md"):
            (Path(folder) / name).write_text(f"prompt for {name}", encoding="utf-8")
        if with_profile:
            (Path(folder) / "profile.local.md").write_text("PRIVATE FACTS", encoding="utf-8")

    def test_private_profile_is_appended_for_teto_only(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            agents, "PROMPT_DIR", Path(tmp)
        ):
            self.write_prompts(tmp, with_profile=True)
            teto = agents.get_agent("teto").system_prompt
            miku = agents.get_agent("miku").system_prompt
            neru = agents.get_agent("neru").system_prompt
        self.assertTrue(teto.startswith("prompt for teto.md"))
        self.assertTrue(teto.endswith("PRIVATE FACTS"))
        self.assertNotIn("PRIVATE FACTS", miku)
        self.assertNotIn("PRIVATE FACTS", neru)

    def test_missing_profile_file_is_fine(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            agents, "PROMPT_DIR", Path(tmp)
        ):
            self.write_prompts(tmp, with_profile=False)
            prompt = agents.get_agent("teto").system_prompt
        self.assertEqual(prompt, "prompt for teto.md")

    def test_empty_message_rejected(self):
        with self.assertRaises(ValueError):
            self.agent.say("   ")

    def test_unknown_persona(self):
        with self.assertRaises(ValueError):
            agents.get_agent("diablo")

    def test_reset(self):
        with mock.patch("llm.chat", return_value="r"):
            self.agent.say("hi")
        self.agent.reset()
        self.assertEqual(self.agent.history, [])


class ThinkTests(unittest.TestCase):
    def test_think_asks_the_model_to_think_with_room_and_time_for_it(self):
        agent = agents.get_agent("teto")
        with mock.patch("llm.chat", return_value="36") as chat:
            self.assertEqual(agent.say("27 pens at 3 for 4 zloty?", think=True), "36")
        kwargs = chat.call_args.kwargs
        self.assertIs(kwargs["think"], True)
        self.assertEqual(kwargs["max_tokens"], agents.THINK_MAX_TOKENS)
        self.assertEqual(kwargs["timeout"], agents.THINK_TIMEOUT)
        self.assertEqual(agent.history[-1], {"role": "assistant", "content": "36"})  # the answer only

    def test_without_think_nothing_about_it_is_sent(self):
        agent = agents.get_agent("teto")
        with mock.patch("llm.chat", return_value="hi") as chat:
            agent.say("hey")
        self.assertNotIn("think", chat.call_args.kwargs)
        self.assertNotIn("timeout", chat.call_args.kwargs)
        self.assertEqual(chat.call_args.kwargs["max_tokens"], agents.PERSONAS["teto"].max_tokens)


class CustomChatTests(unittest.TestCase):
    def test_agent_uses_the_chat_function_it_was_given(self):
        calls = []

        def chat(messages, **kwargs):
            calls.append(kwargs["model"])
            return "via manager"

        agent = agents.get_agent("miku", chat=chat)
        self.assertEqual(agent.say("hi"), "via manager")
        self.assertEqual(calls, ["miku"])


if __name__ == "__main__":
    unittest.main()
