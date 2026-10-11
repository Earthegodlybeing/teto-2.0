"""test_vision_eval.py - no screen, no LM Studio: a temp folder and a fake chat function.

Run with:  python -m unittest -v
"""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import llm
import picker
import screen
import vision_eval as ve

ELEMENTS = [
    screen.Element(1, "Save", "Button", (10, 10, 60, 40)),
    screen.Element(2, "Cancel", "Button", (70, 10, 140, 40)),
    screen.Element(3, "", "Button", (150, 10, 190, 40)),
    screen.Element(4, "Open", "Button", (200, 10, 260, 40)),
    screen.Element(5, "open", "Button", (270, 10, 330, 40)),  # same name as #4, any case
]


def make_snapshot(elements=ELEMENTS):
    return screen.Snapshot(Image.new("RGB", (400, 100), "white"), list(elements))


class TempDirCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def save(self, name="demo", elements=ELEMENTS):
        ve.save_snapshot(name, make_snapshot(elements), foreground="Demo", directory=self.dir)
        return ve.load_snapshot(name, self.dir)


class StorageTests(TempDirCase):
    def test_round_trip(self):
        loaded = self.save()
        self.assertEqual(loaded.elements, ELEMENTS)
        self.assertEqual(loaded.image.size, (400, 100))
        self.assertEqual(loaded.meta["foreground"], "Demo")

    def test_bad_names_are_refused(self):
        for name in ("../evil", "a b", "", "x" * 41, "dot.dot"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                ve.save_snapshot(name, make_snapshot(), directory=self.dir)

    def test_list_snapshots_ignores_cases_files_and_incomplete_pairs(self):
        self.save("one")
        self.save("two")
        (self.dir / "one.cases.json").write_text("[]", encoding="utf-8")
        (self.dir / "orphan.json").write_text("{}", encoding="utf-8")
        self.assertEqual(ve.list_snapshots(self.dir), ["one", "two"])

    def test_list_snapshots_without_folder(self):
        self.assertEqual(ve.list_snapshots(self.dir / "missing"), [])


class CaseTests(TempDirCase):
    def test_named_cases_skip_empty_and_duplicate_names(self):
        loaded = self.save()
        cases = ve.build_cases(loaded, per_snap=99, directory=self.dir)
        named = [c for c in cases if c.source == "named"]
        self.assertEqual([c.expect for c in named], [(1,), (2,)])
        self.assertIn('"Save"', named[0].query)

    def test_a_negative_case_is_always_added(self):
        cases = ve.build_cases(self.save(), directory=self.dir)
        self.assertEqual(cases[-1].source, "negative")
        self.assertEqual(cases[-1].expect, (0,))

    def test_per_snap_cap_and_determinism(self):
        many = [screen.Element(i, f"Item {i}", "Button", (i, 0, i + 5, 20)) for i in range(1, 30)]
        loaded = self.save("many", many)
        first = ve.build_cases(loaded, per_snap=5, directory=self.dir)
        again = ve.build_cases(loaded, per_snap=5, directory=self.dir)
        self.assertEqual(first, again)
        self.assertEqual(sum(c.source == "named" for c in first), 5)

    def test_manual_cases(self):
        loaded = self.save()
        cases_file = self.dir / "demo.cases.json"
        cases_file.write_text(
            json.dumps([{"query": "the unnamed button", "expect": [3, 4]}]), encoding="utf-8"
        )
        manual = [c for c in ve.build_cases(loaded, directory=self.dir) if c.source == "manual"]
        self.assertEqual(len(manual), 1)
        self.assertEqual(manual[0].expect, (3, 4))

    def test_manual_cases_are_validated(self):
        loaded = self.save()
        bad = [
            [{"query": "x", "expect": 99}],
            [{"query": "x", "expect": "3"}],
            [{"query": "", "expect": 1}],
            [{"expect": 1}],
        ]
        for content in bad:
            (self.dir / "demo.cases.json").write_text(json.dumps(content), encoding="utf-8")
            with self.subTest(content=content), self.assertRaises(ValueError):
                ve.build_cases(loaded, directory=self.dir)


class ParsingTests(unittest.TestCase):
    def test_parse_choice(self):
        self.assertEqual(ve.parse_choice('{"id": 5}'), 5)
        self.assertEqual(ve.parse_choice('Sure!\n```json\n{"id": 7}\n```'), 7)
        self.assertEqual(ve.parse_choice('{"id": 0}'), 0)

    def test_unusable_replies(self):
        for reply in ("no idea", '{"id": "5"}', '{"id": true}', '{"id": 2.5}', "[1, 2]", "{}"):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                ve.parse_choice(reply)

    def test_score_case(self):
        valid = {1, 2, 3}
        self.assertEqual(ve.score_case(2, (2,), valid), "correct")
        self.assertEqual(ve.score_case(0, (0,), valid), "correct")
        self.assertEqual(ve.score_case(0, (2,), valid), "missed")
        self.assertEqual(ve.score_case(3, (2,), valid), "wrong_click")
        self.assertEqual(ve.score_case(3, (0,), valid), "wrong_click")  # hallucinated a box
        self.assertEqual(ve.score_case(42, (2,), valid), "invalid")
        self.assertEqual(ve.score_case(None, (2,), valid), "invalid")

    def test_messages_ask_for_json_and_include_the_query(self):
        messages = ve.build_messages('the element labelled "Save"')
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn('"Save"', messages[1]["content"])

    def test_text_messages_carry_the_element_list(self):
        listing = ve.describe_elements(ELEMENTS[:2])
        self.assertEqual(listing, "1: Button 'Save'\n2: Button 'Cancel'")
        messages = ve.build_messages("x", listing, with_image=False)
        self.assertIn("1: Button 'Save'", messages[1]["content"])
        self.assertEqual(messages[0]["content"], picker.SYSTEM_TEXT)


class SummaryTests(unittest.TestCase):
    def test_summary_numbers(self):
        results = [
            {"outcome": "correct", "source": "named", "seconds": 30.0},  # cold start
            {"outcome": "correct", "source": "named", "seconds": 2.0},
            {"outcome": "wrong_click", "source": "named", "seconds": 4.0},
            {"outcome": "correct", "source": "negative", "seconds": 3.0},
            {"outcome": "error", "source": "manual", "seconds": None},
        ]
        summary = ve.summarize(results)
        self.assertEqual(summary["n"], 5)
        self.assertEqual(summary["correct"], 3)
        self.assertEqual(summary["wrong_click"], 1)
        self.assertEqual(summary["error"], 1)
        self.assertEqual(summary["median_seconds"], 3.0)  # 30 s cold start left out
        self.assertEqual(summary["by_source"]["named"], {"n": 3, "correct": 2})

    def test_empty_summary(self):
        summary = ve.summarize([])
        self.assertEqual(summary["accuracy"], 0.0)
        self.assertIsNone(summary["median_seconds"])

    def test_format_summary_is_one_readable_line(self):
        line = ve.format_summary("teto", 1600, ve.summarize([
            {"outcome": "correct", "source": "named", "seconds": 1.0},
        ]))  # fmt: skip
        self.assertIn("teto image @1600px: 1/1 correct (100%)", line)
        self.assertNotIn("\n", line)


class RunModelTests(TempDirCase):
    def test_fake_model_is_scored_and_gets_the_overlay_image(self):
        loaded = self.save()
        calls = []

        def chat(messages, **kwargs):
            calls.append(kwargs)
            return '{"id": 1}'

        results = ve.run_model("teto", [loaded], directory=self.dir, chat=chat)
        outcomes = {r["query"]: r["outcome"] for r in results}
        self.assertEqual(outcomes['the element labelled "Save"'], "correct")
        self.assertEqual(outcomes['the element labelled "Cancel"'], "wrong_click")
        self.assertEqual(outcomes[ve.NEGATIVE_QUERY], "wrong_click")
        first = calls[0]
        self.assertEqual(first["model"], "teto")
        self.assertEqual(first["temperature"], 0.0)
        self.assertGreaterEqual(first["max_tokens"], 1024)  # room for thinking models
        self.assertEqual(first["json_schema"], ve.CHOICE_SCHEMA)
        self.assertEqual(len(first["images"]), 1)

    def test_text_mode_sends_the_list_and_no_image(self):
        loaded = self.save()
        calls = []

        def chat(messages, **kwargs):
            calls.append((messages, kwargs))
            return '{"id": 1}'

        results = ve.run_model("teto", [loaded], directory=self.dir, chat=chat, mode="text")
        messages, kwargs = calls[0]
        self.assertIsNone(kwargs["images"])
        self.assertIn("1: Button 'Save'", messages[1]["content"])
        self.assertEqual(results[0]["outcome"], "correct")

    def test_both_mode_sends_list_and_image(self):
        loaded = self.save()
        calls = []

        def chat(messages, **kwargs):
            calls.append((messages, kwargs))
            return '{"id": 1}'

        ve.run_model("teto", [loaded], directory=self.dir, chat=chat, mode="both")
        messages, kwargs = calls[0]
        self.assertEqual(len(kwargs["images"]), 1)
        self.assertIn("Elements:", messages[1]["content"])

    def test_match_mode_uses_no_model(self):
        loaded = self.save()

        def chat(messages, **kwargs):
            raise AssertionError("match mode must not call a model")

        results = ve.run_model("none", [loaded], directory=self.dir, chat=chat, mode="match")
        outcomes = {r["query"]: r["outcome"] for r in results}
        self.assertEqual(outcomes['the element labelled "Save"'], "correct")
        self.assertEqual(outcomes['the element labelled "Cancel"'], "correct")
        self.assertEqual(outcomes[ve.NEGATIVE_QUERY], "correct")

    def test_match_choice(self):
        self.assertEqual(ve.match_choice('the element labelled "Cancel"', ELEMENTS), 2)
        self.assertEqual(ve.match_choice("save", ELEMENTS), 1)
        self.assertEqual(ve.match_choice("something unrelated", ELEMENTS), 0)
        self.assertEqual(ve.match_choice("open", ELEMENTS), 0)  # two "Open" buttons: ambiguous

    def test_unknown_mode_is_refused(self):
        with self.assertRaises(ValueError):
            ve.run_model("teto", [], mode="telepathy")

    def test_unparseable_reply_is_invalid_not_a_crash(self):
        loaded = self.save()
        results = ve.run_model("teto", [loaded], directory=self.dir, chat=lambda m, **k: "hmm")
        self.assertTrue(all(r["outcome"] == "invalid" for r in results))

    def test_one_error_is_counted_and_the_run_continues(self):
        loaded = self.save()
        replies = iter([llm.LLMError("boom"), '{"id": 2}', '{"id": 0}'])

        def chat(messages, **kwargs):
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply

        results = ve.run_model("teto", [loaded], directory=self.dir, chat=chat)
        self.assertEqual(results[0]["outcome"], "error")
        self.assertEqual([r["outcome"] for r in results], ["error", "correct", "correct"])
        self.assertEqual(results[0]["error"], "boom")  # kept, so a failed run can be diagnosed
        self.assertNotIn("error", results[1])

    def test_run_stops_after_repeated_errors(self):
        loaded = self.save()
        many = [screen.Element(i, f"Item {i}", "Button", (i, 0, i + 5, 20)) for i in range(1, 20)]
        loaded_many = self.save("many", many)

        def chat(messages, **kwargs):
            raise llm.LLMError("server down")

        with self.assertRaises(llm.LLMError) as ctx:
            ve.run_model("teto", [loaded, loaded_many], directory=self.dir, chat=chat)
        self.assertIn("in a row", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
