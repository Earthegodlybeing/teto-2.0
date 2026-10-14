"""test_wiki_eval.py - the success-rate script with fake models, a fake Wikipedia and a fake autopilot.

Run with:  python -m unittest -v
"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import autopilot
import config
import control
import intents
import llm
import wiki_eval

EIFFEL = wiki_eval.Question(1, "In which year was the Eiffel Tower completed?", ("1889",), "Eiffel Tower")


def wiki(text="The tower was completed in 1889."):
    calls = []

    def fetch(url):
        calls.append(url)
        return {"query": {"pages": {"123": {"title": "Eiffel Tower", "extract": text}}}}

    fetch.calls = calls
    return fetch


def model(*answers):
    calls = []

    def chat(messages, **kwargs):
        calls.append((messages, kwargs))
        item = answers[min(len(calls), len(answers)) - 1]
        if isinstance(item, Exception):
            raise item
        return item

    chat.calls = calls
    return chat


class FakePilot:
    def __init__(self, answer="1889", grounded=True):
        self.answer = answer
        self.grounded = grounded
        self.goals = []
        self.last_stats = autopilot.RunStats()

    def run(self, goal):
        self.goals.append(goal)
        self.last_stats = autopilot.RunStats(steps=4, model_seconds=20.0, reads=1, answer=self.answer,
                                             grounded=self.grounded)  # fmt: skip
        return control.Report(True, f"Autopilot finished: answered {self.answer!r}", answer=self.answer)


class QuestionFileTests(unittest.TestCase):
    def test_the_shipped_questions_load(self):
        questions = wiki_eval.load_questions()
        self.assertGreaterEqual(len(questions), 10)
        self.assertEqual([q.number for q in questions], list(range(1, len(questions) + 1)))
        for q in questions:
            self.assertTrue(q.article, q.question)  # the baseline needs it
            for answer in q.answers:  # the prompt's examples must not give an answer away
                self.assertNotIn(answer.casefold(), autopilot.SYSTEM.casefold(), q.question)

    def test_a_broken_file_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "q.json"
            for content in ("not json", '{"questions": [{"question": "x"}]}', '{"questions": [{"question": "x", "answers": []}]}'):
                path.write_text(content, encoding="utf-8")
                with self.subTest(content=content), self.assertRaises(wiki_eval.EvalError):
                    wiki_eval.load_questions(path)

    def test_only_picks_by_number(self):
        questions = wiki_eval.load_questions()
        self.assertEqual([q.number for q in wiki_eval._pick(questions, "2,4")], [2, 4])
        self.assertEqual(wiki_eval._pick(questions, ""), questions)
        with self.assertRaises(wiki_eval.EvalError):
            wiki_eval._pick(questions, "two")


class ScoringTests(unittest.TestCase):
    def test_case_accents_punctuation_and_extra_words_do_not_matter(self):
        right = [
            ("1889", ["1889"]), ("It was completed in 1889.", ["1889"]), ("Ha Noi", ["Hà Nội"]),
            ("Hanoi", ["Hà Nội"]), ("8,848.86 m", ["8848"]), ("guido VAN rossum", ["Guido van Rossum"]),
        ]  # fmt: skip
        for answer, accepted in right:
            with self.subTest(answer=answer):
                self.assertTrue(wiki_eval.is_correct(answer, accepted))
        for answer, accepted in (("1887", ["1889"]), ("", ["1889"]), ("unknown", ["Warsaw"]), ("x", [""])):
            with self.subTest(answer=answer):
                self.assertFalse(wiki_eval.is_correct(answer, accepted))


class BaselineTests(unittest.TestCase):
    def test_the_article_text_is_asked_for_by_title_and_cut_like_read_page(self):
        fetch = wiki("x" * 5000)
        text = wiki_eval.article_text("Eiffel Tower", fetch)
        self.assertEqual(len(text), wiki_eval.webpage.TEXT_LIMIT)
        self.assertIn("titles=Eiffel+Tower", fetch.calls[0])
        self.assertIn("explaintext=1", fetch.calls[0])

    def test_a_missing_article_is_an_error(self):
        with self.assertRaises(wiki_eval.EvalError):
            wiki_eval.article_text("Nope", lambda url: {"query": {"pages": {"-1": {"missing": ""}}}})
        with self.assertRaises(wiki_eval.EvalError):
            wiki_eval.article_text("Nope", lambda url: {"error": "x"})

    def test_the_model_answers_from_the_text_only(self):
        chat = model('{"answer": "1889"}')
        result = wiki_eval.run_baseline(EIFFEL, chat, wiki())
        self.assertTrue(result.correct)
        self.assertEqual((result.mode, result.answer, result.note), ("baseline", "1889", "ok"))
        messages, kwargs = chat.calls[0]
        self.assertIn("ONLY the article text", messages[0]["content"])
        self.assertIn("completed in 1889", messages[1]["content"])
        self.assertEqual(kwargs["model"], config.AGENT_MODEL)  # the same model as the screen runs
        self.assertEqual(kwargs["json_schema"], wiki_eval.BASELINE_SCHEMA)

    def test_hidden_thinking_and_model_time_are_recorded(self):
        def thinking_chat(messages, **kwargs):
            kwargs["usage"].update(thought_chars=1800, seconds=21.0)
            return '{"answer": "1889"}'

        result = wiki_eval.run_baseline(EIFFEL, thinking_chat, wiki())
        self.assertEqual((result.thought, result.model_seconds, result.correct), (1800, 21.0, True))
        self.assertIn("hidden thinking in 1/1 answers", wiki_eval.summary([result])[0])
        plain = wiki_eval.run_baseline(EIFFEL, model('{"answer": "1889"}'), wiki())
        self.assertNotIn("thinking", wiki_eval.summary([plain])[0])

    def test_failures_are_recorded_not_raised(self):
        for chat, fetch, why in (
            (model(llm.LLMError("server down")), wiki(), "server down"),
            (model("no json"), wiki(), "not usable"),
            (model('{"answer": "1889"}'), lambda url: (_ for _ in ()).throw(wiki_eval.EvalError("offline")), "offline"),
        ):
            with self.subTest(why=why):
                result = wiki_eval.run_baseline(EIFFEL, chat, fetch)
                self.assertFalse(result.correct)
                self.assertIn(why, result.note)
        no_article = wiki_eval.Question(2, "q", ("a",), "")
        self.assertIn("no article", wiki_eval.run_baseline(no_article, model(), wiki()).note)


class ScreenTests(unittest.TestCase):
    def test_the_goal_goes_to_the_teto_browser_and_is_not_read_as_a_message(self):
        goal = wiki_eval.goal_for(EIFFEL)
        window, rest = intents.leading_window(goal)
        self.assertIn(window, config.BROWSER_WINDOW_NAMES)
        self.assertIn("wikipedia", rest)
        self.assertIsNone(intents.message_text(goal))
        self.assertIn("wikipedia", config.SITES)  # "go to wikipedia" opens without a popup

    def test_a_screen_run_records_answer_steps_time_and_grounding(self):
        pilot = FakePilot("1889", grounded=True)
        result = wiki_eval.run_screen(pilot, EIFFEL)
        self.assertEqual(pilot.goals, [wiki_eval.goal_for(EIFFEL)])
        self.assertTrue(result.correct)
        self.assertEqual((result.steps, result.model_seconds, result.grounded), (4, 20.0, True))


class RunTests(unittest.TestCase):
    def test_both_modes_repeated_with_one_json_line_per_run(self):
        out, notes = io.StringIO(), []
        results = wiki_eval.run_eval([EIFFEL], ["baseline", "screen"], 2, pilot=FakePilot(),
                                     chat=model('{"answer": "1889"}'), fetch=wiki(), out=out, notify=notes.append)  # fmt: skip
        self.assertEqual([r.mode for r in results], ["baseline", "screen", "baseline", "screen"])
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[1]["mode"], "screen")
        self.assertTrue(all(row["correct"] for row in rows))
        self.assertTrue(any("RIGHT: '1889'" in n for n in notes))

    def test_abort_stops_between_runs(self):
        results = wiki_eval.run_eval([EIFFEL] * 3, ["screen"], pilot=FakePilot(), notify=lambda t: None,
                                     aborted=iter([False, True, True]).__next__)  # fmt: skip
        self.assertEqual(len(results), 1)

    def test_the_summary_tells_browsing_failures_from_reading_failures(self):
        results = [
            wiki_eval.Result(1, "baseline", "q1", "1889", True, 2.0),
            wiki_eval.Result(1, "screen", "q1", "1887", False, 80.0, False, 6, 60.0),
            wiki_eval.Result(2, "baseline", "q2", "x", False, 2.0),
            wiki_eval.Result(2, "screen", "q2", "Warsaw", True, 60.0, True, 4, 40.0),
        ]
        lines = wiki_eval.summary(results)
        self.assertEqual(lines[0], "baseline: 1/2 correct (50%), average 2.0 s per question")
        self.assertEqual(
            lines[1],
            "screen  : 1/2 correct (50%), average 70.0 s per question, 5.0 steps, answer found in the page text 1/2, model time 50.0 s",
        )
        self.assertEqual(lines[2:], ["question 1: the API run got it, the screen run did not -> the browsing failed"])

    def test_the_eval_says_no_to_every_question_instead_of_waiting_at_a_prompt(self):
        with redirect_stdout(io.StringIO()) as printed:
            self.assertFalse(wiki_eval.decline("open https://en.wikipedia.org/wiki/Eiffel_Tower in the Teto browser"))
        self.assertIn("the eval says NO to: open https://en.wikipedia.org/wiki/Eiffel_Tower", printed.getvalue())

    def test_another_model_is_used_for_the_agent_and_the_picker(self):
        before = config.AGENT_MODEL, config.PICKER_MODEL
        self.addCleanup(lambda: (setattr(config, "AGENT_MODEL", before[0]), setattr(config, "PICKER_MODEL", before[1])))
        wiki_eval.use_model("miku")
        self.assertEqual((config.AGENT_MODEL, config.PICKER_MODEL), ("miku", "miku"))

    def test_no_mode_prints_the_help(self):
        with redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(wiki_eval._main([]), 2)
        self.assertIn("--baseline", printed.getvalue())


if __name__ == "__main__":
    unittest.main()
