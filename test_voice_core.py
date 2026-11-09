"""test_voice_core.py - the wake phrase, the command flow, the sentence cutter and the chime (no microphone needed).

Run with:  python -m unittest -v
"""
import array
import math
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock

import voice_core as vc


def tone(seconds, level, rate=16000):
    """A loud block (a 300 Hz sine at about `level` rms) as 16-bit bytes."""
    count = int(seconds * rate)
    peak = level * math.sqrt(2)
    return array.array("h", (int(peak * math.sin(2 * math.pi * 300 * i / rate)) for i in range(count))).tobytes()


def quiet(seconds, level=40, rate=16000):
    count = int(seconds * rate)
    return array.array("h", ((level if i % 2 else -level) for i in range(count))).tobytes()


class WakeTests(unittest.TestCase):
    def test_hey_teto_with_a_command_in_one_go(self):
        for text in ("Hey Teto, open notepad", "hey teto open notepad", "Hey, Teto. Open notepad.",
                     "HEY TETO: open notepad", "hey Kasane Teto open notepad"):  # fmt: skip
            with self.subTest(text=text):
                wake = vc.find_wake(text)
                self.assertIsNotNone(wake)
                self.assertEqual(wake.command.lower().strip(".").replace("  ", " "), "open notepad")

    def test_spellings_a_speech_model_produces(self):
        for name in ("Teto", "Tetto", "Tito", "Tato", "Tetu", "Tedo"):
            with self.subTest(name=name):
                self.assertIsNotNone(vc.find_wake(f"Hey {name}, what time is it"))

    def test_other_greetings_and_small_fillers_work(self):
        for text in ("okay teto open youtube", "hi teto open youtube", "uh hey teto open youtube",
                     "So, hey teto open youtube"):  # fmt: skip
            with self.subTest(text=text):
                self.assertEqual(vc.find_wake(text).command, "open youtube")

    def test_a_lone_hey_teto_has_an_empty_command(self):
        self.assertEqual(vc.find_wake("Hey Teto.").command, "")
        self.assertEqual(vc.find_wake("hey, teto!").command, "")

    def test_talking_about_teto_is_not_calling_her(self):
        for text in ("teto is a cool character", "I told teto to open notepad", "hey tetris is fun", "hey there",
                     "what is the hey teto command", "play hey teto on youtube", ""):  # fmt: skip
            with self.subTest(text=text):
                self.assertIsNone(vc.find_wake(text))

    def test_vietnamese_everyday_words_are_not_a_greeting(self):
        # "hay" and "hãy" are common Vietnamese words: they must not start a call (Dawid 2026-10-20)
        for text in ("hay teto open notepad", "hay, tito", "hei teto open notepad", "hãy teto"):
            with self.subTest(text=text):
                self.assertIsNone(vc.find_wake(text))
        self.assertIsNotNone(vc.find_wake("Hey Teto"))

    def test_the_name_alone_counts_only_when_hey_is_not_needed(self):
        self.assertIsNone(vc.find_wake("Teto open notepad"))
        self.assertEqual(vc.find_wake("Teto open notepad", needs_hey=False).command, "open notepad")

    def test_stop_words_are_found_whatever_the_punctuation(self):
        for text in ("Stop.", "stop!", "Never mind", "cancel that", "Stop everything.", "HALT"):
            with self.subTest(text=text):
                self.assertTrue(vc.is_stop(text))
        for text in ("stop the music", "open notepad", "don't stop", ""):
            with self.subTest(text=text):
                self.assertFalse(vc.is_stop(text))

    def test_noise_a_speech_model_invents(self):
        for text in ("", "...", " Thank you. ", "you", "Thanks for watching!", "Hmm"):
            with self.subTest(text=text):
                self.assertTrue(vc.is_noise(text))
        self.assertFalse(vc.is_noise("open notepad"))


class EnglishOnlyTests(unittest.TestCase):
    """Vietnamese talk must never wake her (Dawid 2026-10-20), like "Hey Google" only answers the English phrase."""

    VIETNAMESE = (("vi", 0.91), ("en", 0.04), ("th", 0.02))
    ENGLISH = (("en", 0.93), ("vi", 0.02))

    def gate(self, text, probs, logprob=-0.4, **options):
        asked = []

        def language():
            asked.append(True)
            return probs

        result = vc.gate(text, language, logprob, **options)
        return result, bool(asked)

    def test_a_vietnamese_sentence_that_looks_like_a_call_is_dropped(self):
        (text, why, detail), _ = self.gate("Hey Teto, open notepad", self.VIETNAMESE)
        self.assertEqual(text, "")
        self.assertIn("Vietnamese", why)
        self.assertIn("language vi 0.91", detail)
        self.assertNotIn("notepad", detail)  # the log line never carries the speech text

    def test_an_english_call_passes(self):
        (text, why, _), _ = self.gate("Hey Teto, open notepad", self.ENGLISH)
        self.assertEqual((text, why), ("Hey Teto, open notepad", ""))

    def test_a_close_call_between_vietnamese_and_english_is_not_dropped(self):
        for probs in ([("vi", 0.5), ("en", 0.45)], [("vi", 0.55), ("en", 0.40)]):
            with self.subTest(probs=probs):
                (text, why, _), _ = self.gate("hey teto", probs)
                self.assertEqual((text, why), ("hey teto", ""))

    def test_japanese_is_not_a_vietnamese_look_alike_so_the_name_Teto_survives(self):
        (text, why, _), _ = self.gate("hey teto", [("ja", 0.8), ("en", 0.1)])
        self.assertEqual((text, why), ("hey teto", ""))

    def test_look_alikes_of_vietnamese_are_dropped_too(self):
        for language in ("th", "zh", "km", "lo"):
            with self.subTest(language=language):
                (text, _, _), _ = self.gate("hey teto", [(language, 0.7), ("en", 0.1)])
                self.assertEqual(text, "")

    def test_an_unsure_call_is_dropped_and_a_sure_one_is_not(self):
        (text, why, detail), _ = self.gate("hey teto", self.ENGLISH, logprob=-1.4)
        self.assertEqual(text, "")
        self.assertIn("not sure", why)
        self.assertIn("confidence -1.40", detail)
        (text, _, _), _ = self.gate("hey teto", self.ENGLISH, logprob=-0.9)
        self.assertEqual(text, "hey teto")

    def test_ordinary_talk_is_not_checked_and_costs_no_language_guess(self):
        (text, why, _), asked = self.gate("did you see the game yesterday", self.VIETNAMESE, logprob=-3.0)
        self.assertEqual((text, why, asked), ("did you see the game yesterday", "", False))

    def test_while_she_waits_for_a_command_vietnamese_cannot_become_one(self):
        (text, _, _), asked = self.gate("open the door please", self.VIETNAMESE, waiting=True)
        self.assertEqual((text, asked), ("", True))
        (text, _, _), _ = self.gate("open the door please", self.ENGLISH, waiting=True)
        self.assertEqual(text, "open the door please")
        # a command is not a call: a shaky decode alone does not drop it
        (text, _, _), _ = self.gate("open the door please", self.ENGLISH, logprob=-2.0, waiting=True)
        self.assertEqual(text, "open the door please")

    def test_off_means_everything_passes_unchecked(self):
        (text, why, _), asked = self.gate("hey teto", self.VIETNAMESE, english_only=False)
        self.assertEqual((text, why, asked), ("hey teto", "", False))

    def test_no_language_guess_never_blocks_her(self):
        def broken():
            raise RuntimeError("model said no")

        self.assertEqual(vc.gate("hey teto", broken, -0.3)[:2], ("hey teto", ""))
        self.assertEqual(vc.gate("hey teto", list, -0.3)[:2], ("hey teto", ""))
        self.assertEqual(vc.gate("", broken, None)[:2], ("", ""))

    def test_sounds_foreign_reads_odd_data_as_not_foreign(self):
        self.assertFalse(vc.sounds_foreign([]))
        self.assertFalse(vc.sounds_foreign(None))
        self.assertFalse(vc.sounds_foreign([("vi", "high")]))


class FlowTests(unittest.TestCase):
    def kinds(self, events):
        return [e["event"] for e in events]

    def test_wake_and_command_in_one_sentence(self):
        flow = vc.WakeFlow(wait=8)
        events = flow.hear("Hey Teto, open notepad", now=0)
        self.assertEqual(self.kinds(events), ["wake", "command"])
        self.assertEqual(events[1]["text"], "open notepad")
        self.assertFalse(flow.waiting)

    def test_a_lone_wake_takes_the_next_sentence_as_the_command(self):
        flow = vc.WakeFlow(wait=8)
        self.assertEqual(self.kinds(flow.hear("hey teto", now=0)), ["wake", "listening"])
        self.assertTrue(flow.waiting)
        events = flow.hear("what time is it", now=3)
        self.assertEqual(events, [{"event": "command", "text": "what time is it"}])
        self.assertFalse(flow.waiting)

    def test_speech_that_is_not_for_teto_is_ignored_and_its_words_are_not_passed_on(self):
        flow = vc.WakeFlow()
        events = flow.hear("did you see the game yesterday", now=0)
        self.assertEqual(events, [{"event": "ignored"}])

    def test_only_one_command_per_wake(self):
        flow = vc.WakeFlow()
        flow.hear("hey teto", now=0)
        flow.hear("open notepad", now=2)
        self.assertEqual(flow.hear("and now something else", now=3), [{"event": "ignored"}])

    def test_the_window_closes_after_the_wait(self):
        flow = vc.WakeFlow(wait=8)
        flow.hear("hey teto", now=0)
        self.assertEqual(flow.tick(now=5), [])
        self.assertEqual(flow.tick(now=9), [{"event": "timeout"}])
        self.assertEqual(flow.tick(now=10), [])  # said once
        self.assertEqual(flow.hear("open notepad", now=11), [{"event": "ignored"}])

    def test_a_late_sentence_does_not_become_a_command(self):
        flow = vc.WakeFlow(wait=8)
        flow.hear("hey teto", now=0)
        events = flow.hear("open notepad", now=20)
        self.assertEqual(self.kinds(events), ["timeout", "ignored"])

    def test_noise_while_waiting_keeps_the_window_open(self):
        flow = vc.WakeFlow(wait=8)
        flow.hear("hey teto", now=0)
        self.assertEqual(flow.hear("Thank you.", now=2), [])
        self.assertTrue(flow.waiting)

    def test_a_new_wake_while_waiting_starts_over(self):
        flow = vc.WakeFlow(wait=8)
        flow.hear("hey teto", now=0)
        events = flow.hear("hey teto open youtube", now=2)
        self.assertEqual(self.kinds(events), ["wake", "command"])


class ProtocolTests(unittest.TestCase):
    def test_round_trip(self):
        event = {"event": "command", "text": "open notepad, zażółć"}
        self.assertEqual(vc.decode(vc.encode(event)), event)

    def test_other_lines_are_not_events(self):
        for line in ("", "loading model...", "@voice not json", '@voice ["list"]', '@voice {"x": 1}', "UserWarning: x"):
            with self.subTest(line=line):
                self.assertIsNone(vc.decode(line))

    def test_a_trailing_newline_is_fine(self):
        self.assertEqual(vc.decode('@voice {"event": "ready"}\r\n'), {"event": "ready"})


class SegmenterTests(unittest.TestCase):
    def block(self, loud, seconds=0.064):
        return tone(seconds, 3000) if loud else quiet(seconds)

    def run_blocks(self, segmenter, pattern):
        """pattern: a string, "." = a quiet block and "#" = a loud one. Returns the finished utterances."""
        done = []
        for mark in pattern:
            result = segmenter.feed(self.block(mark == "#"))
            if result is not None:
                done.append(result)
        return done

    def test_a_sentence_is_cut_out_after_the_silence(self):
        seg = vc.Segmenter()
        done = self.run_blocks(seg, "." * 10 + "#" * 20 + "." * 20)
        self.assertEqual(len(done), 1)
        seconds = len(done[0]) / 2 / 16000
        self.assertGreater(seconds, 20 * 0.064)  # the speech is in it
        self.assertLess(seconds, 3.0)

    def test_two_sentences_make_two_utterances(self):
        seg = vc.Segmenter()
        done = self.run_blocks(seg, "." * 10 + "#" * 15 + "." * 20 + "#" * 15 + "." * 20)
        self.assertEqual(len(done), 2)

    def test_a_click_is_dropped(self):
        seg = vc.Segmenter()
        self.assertEqual(self.run_blocks(seg, "." * 10 + "#" + "." * 20), [])

    def test_pre_roll_keeps_a_little_sound_from_before_the_start(self):
        seg = vc.Segmenter()
        done = self.run_blocks(seg, "." * 20 + "#" * 10 + "." * 20)[0]
        speech_only = 10 * 0.064
        seconds = len(done) / 2 / 16000
        self.assertGreater(seconds, speech_only + 0.8 + 0.2)  # speech + silence + pre-roll

    def test_endless_loud_sound_is_not_a_sentence_and_raises_the_bar(self):
        seg = vc.Segmenter(max_seconds=2.0)
        done = self.run_blocks(seg, "." * 10 + "#" * 60)
        self.assertEqual(done, [])  # a fan or music: thrown away at the limit
        self.assertGreater(seg.threshold, 3000 * 2)  # and the room level now matches it
        self.assertFalse(seg.speaking)

    def test_the_first_moments_only_measure_the_room(self):
        seg = vc.Segmenter(calibrate=0.5)
        self.assertIsNone(seg.feed(tone(0.064, 3000)))
        self.assertFalse(seg.speaking)

    def test_quiet_room_noise_never_starts_a_sentence(self):
        seg = vc.Segmenter()
        self.assertEqual(self.run_blocks(seg, "." * 200), [])
        self.assertFalse(seg.speaking)

    def test_a_noisy_room_raises_the_bar(self):
        seg = vc.Segmenter(min_level=100, factor=3.0)
        noisy = quiet(0.064, level=800)
        for _ in range(100):
            seg.feed(noisy)
        self.assertGreater(seg.threshold, 2000)  # about 3x the room
        self.assertIsNone(seg.feed(tone(0.064, 1500)))  # speech no louder than the room: not a sentence
        self.assertFalse(seg.speaking)

    def test_reset_forgets_a_half_finished_sentence(self):
        seg = vc.Segmenter()
        self.run_blocks(seg, "." * 10 + "#" * 5)
        self.assertTrue(seg.speaking)
        seg.reset()
        self.assertFalse(seg.speaking)

    def test_rms_of_nothing_is_zero(self):
        self.assertEqual(vc.rms(array.array("h")), 0.0)


class ChimeTests(unittest.TestCase):
    def test_the_chime_is_a_short_valid_wav(self):
        with tempfile.TemporaryDirectory() as folder:
            path = vc.make_chime(Path(folder) / "sub" / "chime.wav")
            with wave.open(str(path)) as wav:
                seconds = wav.getnframes() / wav.getframerate()
                self.assertEqual((wav.getnchannels(), wav.getsampwidth()), (1, 2))
            self.assertTrue(0.2 < seconds < 0.5)

    def test_wake_sound_uses_dawids_own_file_first(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            generated = vc.wake_sound(root)
            self.assertEqual(generated, root / "logs" / "teto_chime.wav")
            self.assertTrue(generated.is_file())
            (root / "sounds").mkdir()
            own = root / "sounds" / "teto.wav"
            own.write_bytes(generated.read_bytes())
            self.assertEqual(vc.wake_sound(root), own)


if __name__ == "__main__":
    unittest.main()


class HintEchoTests(unittest.TestCase):
    """2026-10-24 bug: while she waited for his command, the "Hey Teto" hint was echoed in front of it, the gate took
    it for a new call, did not hear "Hey Teto" again without the hint, and dropped HIS command."""

    def test_an_echoed_hey_teto_is_taken_off_the_command(self):
        text, why, _ = vc.gate("Hey Teto, open notepad.", lambda: [("en", 0.2), ("ja", 0.3)], -0.4, waiting=True,
                               seconds=2.2, confirm=lambda: "Open notepad.")  # fmt: skip
        self.assertEqual((text, why), ("Open notepad.", ""))

    def test_outside_the_wait_an_echo_is_still_dropped(self):
        text, why, _ = vc.gate("Hey Teto, open notepad.", lambda: [("en", 0.6)], -0.4, waiting=False, seconds=2.2,
                               confirm=lambda: "Open notepad.")  # fmt: skip
        self.assertEqual((text, why), ("", "not heard again without the hint"))


class VoiceIdTests(unittest.TestCase):
    """Only Dawid's voice wakes her (2026-10-24), whatever language the model guesses."""

    def test_his_voice_passes_even_when_it_sounds_vietnamese_to_the_model(self):
        text, why, detail = vc.gate("Hey Teto.", lambda: [("vi", 0.93), ("en", 0.02)], -1.5, seconds=1.6,
                                    confirm=lambda: "Hey Tito.", speaker=lambda: (0.71, 0.4))  # fmt: skip
        self.assertEqual((text, why), ("Hey Teto.", ""))
        self.assertIn("voice 0.71 (needs 0.40)", detail)

    def test_another_voice_is_dropped_even_in_perfect_english(self):
        text, why, detail = vc.gate("Hey Teto, open notepad.", lambda: [("en", 0.99)], -0.1, seconds=2.0,
                                    speaker=lambda: (0.12, 0.4))  # fmt: skip
        self.assertEqual((text, why), ("", "not your voice"))
        self.assertIn("voice 0.12", detail)
        self.assertEqual(vc.gate("open the door", list, None, waiting=True, speaker=lambda: (0.1, 0.4))[1],
                         "not your voice")  # fmt: skip

    def test_ordinary_talk_is_never_checked(self):
        called = []
        text, why, _ = vc.gate("what's for dinner", lambda: called.append(1) or [], None,
                               speaker=lambda: called.append(2) or (0.0, 0.4))  # fmt: skip
        self.assertEqual((text, why, called), ("what's for dinner", "", []))

    def test_a_failed_voice_check_falls_back_to_the_old_checks(self):
        def broken():
            raise RuntimeError("model gone")

        _, why, _ = vc.gate("Hey Teto.", lambda: [("vi", 0.9)], -0.3, speaker=broken)
        self.assertEqual(why, "sounds like Vietnamese, not English")
        self.assertEqual(vc.gate("Hey Teto.", lambda: [("en", 0.9)], -0.3, speaker=lambda: None)[0], "Hey Teto.")

    def test_voice_id_works_without_english_only(self):
        self.assertEqual(vc.gate("Hey Teto.", list, None, english_only=False, speaker=lambda: (0.1, 0.4))[1],
                         "not your voice")  # fmt: skip

    def test_profile_maths(self):
        self.assertAlmostEqual(vc.cosine([1, 0], [2, 0]), 1.0)
        self.assertAlmostEqual(vc.cosine([1, 0], [0, 3]), 0.0)
        self.assertEqual(vc.cosine([1, 0], [1, 0, 0]), 0.0)
        vector, scores = vc.make_profile([[1, 0.1], [1, -0.1], [0.9, 0.0]])
        self.assertAlmostEqual(math.hypot(*vector), 1.0)
        self.assertTrue(all(s > 0.95 for s in scores))
        with self.assertRaises(ValueError):
            vc.make_profile([[1, 0]])
        self.assertEqual(vc.pick_minimum([0.8, 0.6, 0.7]), 0.45)
        self.assertEqual(vc.pick_minimum([0.95]), vc.VOICE_MIN_CEILING)
        self.assertEqual(vc.pick_minimum([0.2]), vc.VOICE_MIN_FLOOR)

    def test_the_profile_file_holds_numbers_only_and_round_trips(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data" / "voice_id.json"
            samples = [[math.sin(i + k) for i in range(32)] for k in (0.0, 0.05, 0.1, 0.12)]
            made = vc.save_profile(path, samples, model="wespeaker", now="2026-10-24 20:00:00")
            loaded = vc.load_profile(path)
            self.assertEqual(loaded["samples"], 4)
            self.assertEqual(loaded["minimum"], made["minimum"])
            self.assertEqual(len(loaded["vector"]), 32)
            self.assertEqual(set(made), {"kind", "version", "model", "samples", "made", "self_scores", "minimum",
                                         "vector"})  # fmt: skip
            self.assertEqual(set(loaded), {*made, "others"})  # loading adds the "not me" voices: none yet
            self.assertEqual(loaded["others"], [])
            path.write_text('{"kind": "other"}', encoding="utf-8")
            self.assertIsNone(vc.load_profile(path))
        self.assertIsNone(vc.load_profile("/no/such/file.json"))


class NotMeTests(unittest.TestCase):
    """Dawid 2026-11-07: "sometimes my family still trigger the voice cmd"."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "voice_id.json"
        self.him = [math.sin(i) for i in range(32)]
        vc.save_profile(self.path, [[v + 0.01 * k for v in self.him] for k in range(4)])

    def test_with_no_not_me_voices_his_minimum_is_all_a_clip_needs(self):
        self.assertEqual(vc.needed_match(self.him, 0.55, []), (0.55, None))

    def test_a_clip_close_to_a_stored_family_voice_needs_more_than_that(self):
        family = [math.sin(i) + 0.6 * math.cos(3 * i) for i in range(32)]
        profile = vc.add_not_me(self.path, [family])
        self.assertEqual(len(profile["others"]), 1)
        loaded = vc.load_profile(self.path)
        print_ = loaded["vector"]
        clip = [v + 0.05 * math.cos(5 * i) for i, v in enumerate(family)]  # the family member again
        needed, closest = vc.needed_match(clip, 0.55, loaded["others"])
        self.assertGreater(closest, 0.9)
        self.assertLess(vc.cosine(clip, print_), needed)  # similar to him, but closer to the family voice: refused
        needed, closest = vc.needed_match(self.him, 0.55, loaded["others"])
        self.assertGreaterEqual(vc.cosine(self.him, print_), needed)  # he still passes

    def test_only_the_newest_are_kept_bad_entries_are_skipped_and_a_new_voice_print_starts_fresh(self):
        clips = [[math.cos(i * k) for i in range(32)] for k in range(1, 6)]
        profile = vc.add_not_me(self.path, [*clips, [1.0, 2.0], []], keep=3)
        self.assertEqual(len(profile["others"]), 3)
        self.assertEqual(len(vc.load_profile(self.path)["others"]), 3)
        vc.save_profile(self.path, [self.him, [v * 1.01 for v in self.him]])
        self.assertEqual(vc.load_profile(self.path)["others"], [])

    def test_no_voice_print_no_not_me(self):
        with self.assertRaises(ValueError):
            vc.add_not_me(self.path.with_name("missing.json"), [self.him])


class MadeUpLineTests(unittest.TestCase):
    """Lines the speech model invents out of noise (Dawid 2026-11-09)."""

    def test_real_sentences_pass(self):
        for text, seconds in (("Hey Teto, open notepad", 2.5), ("hey teto hey teto", 2.0), ("so then he said no", 2.0),
                              ("Chào bạn, hôm nay thế nào", 2.5), ("Teto, search YouTube for lo-fi", 3.0), ("", 1.0)):
            self.assertEqual(vc.invented(text, seconds), "", text)

    def test_more_words_than_the_clip_can_hold(self):
        why = vc.invented("the quick brown fox jumps over the lazy dog and runs away fast today", 1.2)
        self.assertIn("more than anyone can say", why)
        self.assertEqual(vc.invented("the quick brown fox jumps over the lazy dog and runs away fast today", None), "")

    def test_one_word_over_and_over(self):
        self.assertIn("5 times in a row", vc.invented("you you you you you", 3.0))
        self.assertIn("in a row", vc.invented("thank thank thank thank thank you", 3.0))

    def test_a_short_loop(self):
        self.assertIn("looping", vc.invented("hey teto hey teto hey teto hey teto", 4.0))
        self.assertIn("looping", vc.invented("la di la di la di la di", 4.0))


class AnswerTests(unittest.TestCase):
    """Dawid 2026-10-26: "i'm tired of clicking yes, can i say yes instead?" - a lone yes / no in his voice."""

    def test_a_bare_yes_or_no_is_an_answer_and_nothing_else_is(self):
        for text in ("Yes.", "yeah", "Yes, please!", "Teto, yes", "hey Teto yes", "go ahead", "Do it."):
            self.assertIs(vc.parse_answer(text), True, text)
        for text in ("No.", "nope", "No thanks", "don't", "Don't do it!", "cancel", "never mind"):
            self.assertIs(vc.parse_answer(text), False, text)
        for text in ("", "ok", "okay", "sure", "yes and open notepad", "so yeah he said no", "no no no wait", "thank you"):
            self.assertIsNone(vc.parse_answer(text), text)  # "ok" and "sure" are what he says to himself

    def test_only_his_voice_answers(self):
        mine, theirs = (lambda: (0.9, 0.55)), (lambda: (0.2, 0.55))
        self.assertEqual(vc.answer_gate("Yes.", mine, 1.5)[:2], (True, ""))
        self.assertEqual(vc.answer_gate("No.", mine, 1.5)[:2], (False, ""))
        answer, why, detail = vc.answer_gate("Yes.", theirs, 1.5)
        self.assertEqual((answer, why), (None, "not your voice"))
        self.assertIn("voice 0.20 (needs 0.55)", detail)

    def test_without_a_working_voice_check_nothing_is_accepted(self):
        self.assertEqual(vc.answer_gate("Yes.", None, 1.0)[:2], (None, "voice ID is off"))
        broken = Mock(side_effect=RuntimeError("boom"))
        self.assertEqual(vc.answer_gate("Yes.", broken, 1.0)[:2], (None, "voice could not be checked"))
        self.assertEqual(vc.answer_gate("Yes.", lambda: None, 1.0)[:2], (None, "voice could not be checked"))

    def test_a_long_clip_is_talk_not_an_answer(self):
        self.assertEqual(vc.answer_gate("Yes.", lambda: (0.9, 0.5), 9.0)[:2], (None, "too long for an answer"))
        self.assertEqual(vc.answer_gate("so I said yes", lambda: (0.9, 0.5), 1.0)[:2], (None, "not a yes or a no"))

    def test_a_yes_to_something_that_could_send_delete_or_spend_must_be_a_click(self):
        for text in ("click 'Send'", "click 'Delete all'", "click 'Pay now'", "click 'Buy'",
                     "install the update", "type your password", "click 'Submit'", "click 'Sign out'"):  # fmt: skip
            self.assertTrue(vc.risky_for_voice(text), text)
        for text in ("press Enter", "press the key Return", "click 'Save'", "click 'File'", "start the app 'Notepad'", "scroll down", "click 'Close Tab'"):
            self.assertFalse(vc.risky_for_voice(text), text)
