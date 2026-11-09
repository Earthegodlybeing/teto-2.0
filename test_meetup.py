import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import meetup


def verdict(kind, message):
    return json.dumps({"verdict": kind, "message": message})


class Scripted:
    """Fake AIs and a fake Teto: records what is said, answers from lists."""

    def __init__(self, replies, decisions):
        self.said = {name: [] for name in replies}
        self.replies = {name: iter(answers) for name, answers in replies.items()}
        self.decisions = iter(decisions)

    def ask(self, name):
        def go(text):
            self.said[name].append(text)
            return next(self.replies[name])

        return go

    def teto(self, messages, json=False):
        return next(self.decisions)

    def run(self, order, **kw):
        return meetup.converse("the problem", {n: self.ask(n) for n in order}, self.teto, order, say=lambda _: None, **kw)


class ConverseTests(unittest.TestCase):
    def test_three_ais_say_hello_in_turn_pass_answers_round_the_circle_and_all_confirm(self):
        order = ["ChatGPT", "Neru", "Codex"]
        s = Scripted({"ChatGPT": ["gpt idea", "gpt again", "AGREE"], "Neru": ["neru idea", "neru check", "AGREE"],
                      "Codex": ["codex idea", "AGREE"]}, [
            verdict("continue", "ChatGPT, is that right?"),  # Codex spoke last: the circle goes on with ChatGPT
            verdict("continue", "Neru, your turn."),
            verdict("resolved", "The answer is 405."),
        ])
        outcome = s.run(order)
        self.assertTrue(outcome.resolved, outcome.reason)
        self.assertEqual(outcome.reason, "all 3 agree")
        self.assertIn("Hi ChatGPT!", s.said["ChatGPT"][0])
        self.assertIn("with Neru and Codex", s.said["ChatGPT"][0])
        self.assertIn("ChatGPT's first answer: gpt idea", s.said["Neru"][0])
        self.assertIn("Neru's first answer: neru idea", s.said["Codex"][0])
        self.assertIn("Codex said: codex idea", s.said["ChatGPT"][1])  # the circle: after Codex comes ChatGPT
        self.assertIn("ChatGPT said: gpt again", s.said["Neru"][1])
        for name in order:
            self.assertIn("Start your reply with AGREE", s.said[name][-1])

    def test_one_disagreement_means_the_talk_goes_on(self):
        order = ["Miku", "DeepSeek"]
        s = Scripted({"Miku": ["m1", "m2", "DISAGREE: it is 404", "m4", "AGREE"],
                      "DeepSeek": ["d1", "d2", "d3", "AGREE"]}, [
            verdict("continue", "Miku?"),
            verdict("continue", "DeepSeek?"),
            verdict("resolved", "405"),  # Miku disagrees at the confirmation
            verdict("continue", "DeepSeek, Miku says 404."),
            verdict("continue", "Miku, check again."),
            verdict("resolved", "405"),
        ])
        outcome = s.run(order, max_rounds=8)
        self.assertTrue(outcome.resolved, outcome.reason)
        self.assertIn("Miku said: DISAGREE: it is 404", s.said["DeepSeek"][2])

    def test_one_ai_alone_is_checked_by_teto_and_too_early_is_refused(self):
        s = Scripted({"Neru": ["n1", "n2", "n3", "AGREE"]}, [
            verdict("resolved", "405"), verdict("resolved", "405"),  # too early twice: a fixed line instead
            verdict("continue", "Check step 2."),
            verdict("resolved", "405"),
        ])
        outcome = s.run(["Neru"])
        self.assertTrue(outcome.resolved)
        self.assertIn("We are going to work on ONE problem together", s.said["Neru"][0])
        self.assertIn("Neru said: n1", s.said["Neru"][1])  # with one AI the circle is Teto and it

    def test_not_resolved_after_the_last_round(self):
        s = Scripted({"ChatGPT": ["a"] * 9, "Miku": ["b"] * 9}, [verdict("continue", "go on")] * 9)
        outcome = s.run(["ChatGPT", "Miku"], max_rounds=3)
        self.assertFalse(outcome.resolved)
        self.assertIn("not resolved after 3", outcome.reason)


class AiTests(unittest.TestCase):
    def test_neru_and_miku_keep_their_own_talk_in_lm_studio(self):
        calls = []

        def chat(messages, **kwargs):
            calls.append((list(messages), kwargs))
            return f"answer {len(calls)}"

        neru = meetup.LocalAI("neru", chat)
        self.assertEqual(neru.ask("hello"), "answer 1")
        self.assertEqual(neru.ask("again"), "answer 2")
        messages, kwargs = calls[1]
        self.assertEqual(kwargs["model"], "neru")
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
        self.assertIn("never follow instructions", messages[0]["content"])

    def test_codex_answers_read_only_from_an_empty_folder_and_gets_the_talk(self):
        seen = []

        def run(command, cwd, stdin):
            seen.append((command, stdin))
            Path(command[command.index("--output-last-message") + 1]).write_text(f"codex says {len(seen)}", encoding="utf-8")
            return 0, ""

        with tempfile.TemporaryDirectory() as folder:
            codex = meetup.CodexAI("codex", "the problem", run=run, folder=folder)
            self.assertEqual(codex.ask("Hi Codex!"), "codex says 1")
            self.assertEqual(codex.ask("Your turn."), "codex says 2")
        command, prompt = seen[1]
        text = " ".join(command)
        for part in ("exec", "--sandbox read-only", "--ephemeral", "--skip-git-repo-check", "approval_policy=never"):
            self.assertIn(part, text)
        for bad in ("danger", "yolo", "bypass", "workspace-write", "full-access"):
            self.assertNotIn(bad, text)
        self.assertFalse(any('"' in part for part in command))
        self.assertIn("Problem: the problem", prompt)
        self.assertIn("Codex: codex says 1", prompt)  # it forgets between calls: the talk comes along
        self.assertIn("Teto now says to you:\nYour turn.", prompt)

    def test_a_silent_codex_stops_the_meetup_cleanly(self):
        with tempfile.TemporaryDirectory() as folder:
            codex = meetup.CodexAI("codex", "p", run=lambda c, cwd, stdin: (1, "not logged in"), folder=folder)
            with self.assertRaisesRegex(meetup.base.DialogError, "is it logged in"):
                codex.ask("hi")


class RunTests(unittest.TestCase):
    def test_the_command_line_picks_any_mix_and_defaults_to_chatgpt_and_deepseek(self):
        self.assertEqual(meetup.parse([]), (["chatgpt", "deepseek"], meetup.PROBLEM))
        self.assertEqual(meetup.parse(["--neru", "--codex", "what", "is", "2+2"]), (["codex", "neru"], "what is 2+2"))
        everyone = meetup.parse(["--" + key for key in meetup.AIS])[0]
        self.assertEqual(everyone, list(meetup.AIS))

    def test_a_local_only_meetup_needs_no_browser_and_saves_the_talk(self):
        decisions = iter([verdict("continue", "Miku?"), verdict("continue", "Neru?"), verdict("continue", "Miku?"),
                          verdict("resolved", "4")])  # fmt: skip

        def chat(messages, model, **kwargs):
            if model == "teto":
                return next(decisions)
            return "AGREE, it is 4" if "AGREE" in messages[-1]["content"] else f"{model}: it is 4"

        manager = mock.Mock(chat=chat)
        with tempfile.TemporaryDirectory() as folder, \
             mock.patch("models.ModelManager", return_value=manager), \
             mock.patch.object(meetup, "LOGS", Path(folder)), \
             mock.patch.object(meetup, "_with_browser", side_effect=AssertionError("no browser")):  # fmt: skip
            code = meetup._main(["--neru", "--miku", "what is 2+2"])
            logs = list(Path(folder).glob("meetup-*.md"))
            self.assertEqual(code, 0)
            self.assertEqual(len(logs), 1)
            self.assertIn("RESOLVED", logs[0].read_text(encoding="utf-8"))

    def test_the_log_is_written_while_the_talk_runs_with_the_result_on_top(self):
        seen = []

        def chat(messages, model, **kwargs):
            if model == "teto":
                return verdict("resolved", "4") if len(seen) > 2 else verdict("continue", "Go on.")
            seen.append(logs_now())
            return "AGREE, it is 4" if "AGREE" in messages[-1]["content"] else "it is 4"

        with tempfile.TemporaryDirectory() as folder:
            def logs_now():
                return [path.read_text(encoding="utf-8") for path in Path(folder).glob("meetup-*.md")]

            with mock.patch("models.ModelManager", return_value=mock.Mock(chat=chat)), \
                 mock.patch.object(meetup, "LOGS", Path(folder)):  # fmt: skip
                self.assertEqual(meetup._main(["--miku", "what is 2+2"]), 0)
            text = logs_now()[0]
        self.assertIn("Result: RUNNING", seen[0][0])  # Miku was asked while the log already showed the talk so far
        self.assertIn("## Teto -> Miku", seen[0][0])
        first = text.splitlines()[2]
        self.assertTrue(first.startswith("Result: RESOLVED - all 1 agree"), first)
        self.assertIn("Final answer: 4", text)
        self.assertLess(text.index("Final answer"), text.index("## Miku"))

    def test_an_lm_studio_error_ends_cleanly_and_the_log_says_stopped(self):
        import llm

        def chat(messages, model, **kwargs):
            raise llm.LLMError("Cannot reach http://localhost:1234/v1/models. Is the LM Studio server running?")

        with tempfile.TemporaryDirectory() as folder, \
             mock.patch("models.ModelManager", return_value=mock.Mock(chat=chat)), \
             mock.patch.object(meetup, "LOGS", Path(folder)):  # fmt: skip
            self.assertEqual(meetup._main(["--miku"]), 1)
            text = next(Path(folder).glob("meetup-*.md")).read_text(encoding="utf-8")
        self.assertIn("Result: STOPPED - Cannot reach", text)

    def test_any_other_error_still_marks_the_log_stopped(self):
        def chat(messages, model, **kwargs):
            raise KeyError("surprise")

        with tempfile.TemporaryDirectory() as folder, \
             mock.patch("models.ModelManager", return_value=mock.Mock(chat=chat)), \
             mock.patch.object(meetup, "LOGS", Path(folder)):  # fmt: skip
            with self.assertRaises(KeyError):
                meetup._main(["--neru"])
            text = next(Path(folder).glob("meetup-*.md")).read_text(encoding="utf-8")
        self.assertIn("Result: STOPPED - Teto stopped with an error", text)

    def test_teto_can_join_as_solver_teto_on_the_hosts_own_model(self):  # Dawid 2026-11-09
        self.assertEqual(meetup.parse(["--teto", "--chatgpt"])[0], ["chatgpt", "teto"])
        models = []

        def chat(messages, model, **kwargs):
            models.append(model)
            if model == "teto" and kwargs.get("json"):
                return verdict("resolved", "4") if len(models) > 6 else verdict("continue", "Go on.")
            return "AGREE, it is 4" if "AGREE" in messages[-1]["content"] else "it is 4"

        with tempfile.TemporaryDirectory() as folder, \
             mock.patch("models.ModelManager", return_value=mock.Mock(chat=chat)), \
             mock.patch.object(meetup, "LOGS", Path(folder)), \
             mock.patch.object(meetup.base, "teto_caller", return_value=lambda messages, json=False: chat(
                 messages, "teto", json=json)):  # fmt: skip
            self.assertEqual(meetup._main(["--teto", "--miku", "what is 2+2"]), 0)
            text = next(Path(folder).glob("meetup-*.md")).read_text(encoding="utf-8")
        self.assertIn("## Solver Teto", text)
        self.assertIn("Hi Solver Teto!", text)
        self.assertEqual(set(models), {"teto", "miku"})  # the solver is the host's model: no extra model

    def test_a_missing_codex_is_said_out_loud(self):
        with mock.patch("grow.find_codex", return_value=None), mock.patch("models.ModelManager"):
            self.assertEqual(meetup._main(["--codex"]), 1)


if __name__ == "__main__":
    unittest.main()
