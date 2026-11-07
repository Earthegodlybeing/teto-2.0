"""test_intents.py - pure parsing logic.

Run with:  python -m unittest -v
"""
import unittest

import actions
import intents
from intents import Intent, parse, to_url
from router import route

SITES = {"youtube": "https://www.youtube.com", "soundcloud": "https://soundcloud.com"}


class NormalizeTests(unittest.TestCase):
    def test_politeness_and_filler_are_removed(self):
        cases = {
            "Hey Teto, can you please open File Explorer for me?": "open File Explorer",
            "could you click Start?": "click Start",
            "teto open discord now": "open discord",
            "  scroll down  ": "scroll down",
            "open spotify, please!": "open spotify",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(intents.normalize(raw), expected)


class ParseTests(unittest.TestCase):
    def test_open_variants(self):
        for text, target in {
            "open File Explorer": "File Explorer",
            "launch the Discord app": "Discord",
            "can you open my downloads?": "downloads",
            'open "LM Studio"': "LM Studio",
        }.items():
            with self.subTest(text=text):
                self.assertEqual(parse(text), Intent("open", target=target))

    def test_click_variants(self):
        self.assertEqual(parse("click on the Start button"), Intent("click", target="Start"))
        self.assertEqual(
            parse("double click Downloads"), Intent("click", target="Downloads", double=True)
        )
        self.assertEqual(
            parse("right-click 'Recycle Bin'"),
            Intent("click", target="Recycle Bin", button="right"),
        )

    def test_a_step_from_the_autopilot_types_exactly_what_was_written(self):
        from intents import parse_step

        for written in ("teto worked!", "i love you now", "really?", "wow!!!", "ok.", "see you, please"):
            with self.subTest(written=written):
                self.assertEqual(parse_step(f"type {written}"), Intent("type", text=written))
        self.assertEqual(parse_step('type "quoted!"'), Intent("type", text="quoted!"))
        self.assertEqual(parse_step("write [a?]"), Intent("type", text="a?"))
        self.assertEqual(parse_step("TYPE Hello World!"), Intent("type", text="Hello World!"))
        # a spoken request still loses its sentence punctuation, and other steps are unchanged
        self.assertEqual(parse("can you type hello now?"), Intent("type", text="hello"))
        self.assertEqual(parse_step("click the search box!"), parse("click the search box!"))
        self.assertEqual(parse_step("press enter").kind, "press")
        self.assertEqual(parse_step("type").kind, "unknown")

    def test_type_takes_quotes_and_brackets_or_the_rest(self):
        self.assertEqual(parse("type hello world"), Intent("type", text="hello world"))
        self.assertEqual(
            parse("can you type (33887318) on my pc?"), Intent("type", text="33887318")
        )
        self.assertEqual(parse('type "hello" in the search box'), Intent("type", text="hello"))
        self.assertEqual(parse("type").kind, "unknown")

    def test_press_a_key_or_click_a_thing(self):
        self.assertEqual(parse("press enter"), Intent("press", text="enter"))
        self.assertEqual(parse("hit ctrl+l"), Intent("press", text="ctrl+l"))
        self.assertEqual(parse("press the start button"), Intent("click", target="start"))
        self.assertEqual(parse("press alt+f4").kind, "click")  # not a key we allow

    def test_scroll(self):
        self.assertEqual(parse("scroll down"), Intent("scroll", amount=-5))
        self.assertEqual(parse("scroll up 3"), Intent("scroll", amount=3))
        self.assertEqual(
            parse("scroll down by 50"), Intent("scroll", amount=-actions.MAX_SCROLL)
        )
        for text in ("scroll", "scroll sideways", "scroll up 0"):
            with self.subTest(text=text):
                self.assertEqual(parse(text).kind, "unknown")

    def test_goto(self):
        self.assertEqual(parse("go to youtube"), Intent("goto", target="youtube"))
        self.assertEqual(parse("please visit github.com"), Intent("goto", target="github.com"))

    def test_unknown_keeps_the_text(self):
        self.assertEqual(
            parse("what is the weather?"), Intent("unknown", text="what is the weather")
        )
        self.assertEqual(parse("").kind, "unknown")
        self.assertEqual(parse("open").kind, "unknown")


class ListedNameTests(unittest.TestCase):
    """The model copies names the way its list shows them: "click Edit 'Message...'"."""

    def test_the_kind_word_and_quotes_are_not_part_of_the_name(self):
        cases = {
            "click Edit 'Message...'": "Message...", 'click Button "Send"': "Send",
            "click Hyperlink 'knoxy :3 You: hi \u00b7 2h'": "knoxy :3 You: hi \u00b7 2h", "click TabItem 'Videos'": "Videos",
            "click Edit": "Edit", "click the edit button": "edit", "click Edit 'Message": "Edit 'Message",
        }  # fmt: skip
        for step, target in cases.items():
            with self.subTest(step=step):
                self.assertEqual(parse(step).target, target)


class WindowScopeTests(unittest.TestCase):
    def test_in_window_prefix(self):
        self.assertEqual(
            parse("in opera, click the search box"),
            Intent("click", target="search box", window="opera"),
        )
        self.assertEqual(
            parse("hey teto, can you please in the browser: open youtube?"),
            Intent("open", target="youtube", window="browser"),
        )
        self.assertEqual(parse("on vs code, click source control").window, "vs code")

    def test_typing_and_keys_cannot_be_scoped(self):
        for text in ("in opera, type hello", "in opera, press enter", "in opera, go to youtube"):
            with self.subTest(text=text):
                self.assertEqual(parse(text).kind, "unknown")

    def test_my_pc_is_not_a_window(self):
        self.assertEqual(parse("on my pc, open file explorer"), Intent("open", target="file explorer"))

    def test_plain_requests_have_no_window(self):
        self.assertEqual(parse("click start").window, "")
        self.assertEqual(parse("in opera click start").kind, "unknown")  # needs the comma

    def test_the_goal_after_the_window_loses_its_greeting(self):
        # what the router makes of "hey teto, text knoxy on instagram, ...": the model must not read "hey teto,"
        text = "in teto browser, hey teto, text knoxy on instagram, message teto worked!, but don't press enter"
        self.assertEqual(
            intents.leading_window(text),
            ("teto browser", "text knoxy on instagram, message teto worked!, but don't press enter"),
        )
        self.assertEqual(intents.leading_window("in opera, can you please click the search box"), ("opera", "click the search box"))
        self.assertEqual(intents.leading_window("in notepad, save it"), ("notepad", "save it"))
        self.assertEqual(intents.leading_window("on my pc, open x"), ("", "open x"))
        self.assertEqual(intents.leading_window("hey teto, open x"), ("", "open x"))


class MessageTextTests(unittest.TestCase):
    """The exact words of a message are cut out of the request by code, not left to a small model."""

    def test_the_sentence_that_went_wrong(self):
        for text in (
            "hey teto, text knoxy on instagram, message teto worked!, but don't press enter",
            "in teto browser, hey teto, text knoxy on instagram, message teto worked!, but don't press enter",
            "text knoxy on instagram, message teto worked!,but don't press enter",
            "text knoxy on instagram, message teto worked! but don't press enter",
            "hey teto, text knoxy on instagram, message teto worked!",  # the very end: normalize would eat the "!"
        ):
            with self.subTest(text=text):
                self.assertEqual(intents.message_text(text), "teto worked!")

    def test_the_text_ends_where_the_instruction_to_teto_starts(self):
        cases = {
            "text sam on instagram, message see you at 5. and do not send it": "see you at 5",
            "text sam on instagram, message hi, don't press enter": "hi",
            "text sam on instagram, message hi, please": "hi",
            "text sam on instagram, message hi but never send it": "hi",
            "text sam on instagram, message I don't know, but ok": "I don't know, but ok",  # no instruction there
            "text sam on instagram, message are you free?": "are you free?",  # a "?" belongs to the message
            "text sam on instagram, message see you at 5.": "see you at 5",  # one full stop ends the sentence
            "text sam on instagram, message wait for me": "wait for me",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(intents.message_text(text), expected)

    def test_other_ways_to_say_it(self):
        cases = {
            "text knoxy on instagram and message hi there": "hi there",
            "text knoxy on instagram with the message hi there and don't press enter": "hi there",
            "text knoxy on instagram, message: hello there, how are you": "hello there, how are you",
            "text knoxy on instagram saying are you free tonight?": "are you free tonight?",
            "send a text to knoxy on instagram, message hi": "hi",
            'text knoxy on instagram, message "hello there, friend", but don\'t send it': "hello there, friend",
            "text knoxy on instagram, message “see you at 5”": "see you at 5",
            'message "hi" to knoxy on instagram': "hi",
            # speech-to-text: full stops instead of commas, or no punctuation at all
            "Text Knoxy on Instagram. Message: Teto worked. But don't press enter.": "Teto worked",
            "text knoxy on instagram message teto worked but don't press enter": "teto worked",
            "text knoxy on instagram.com message hi there": "hi there",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(intents.message_text(text), expected)

    def test_a_guess_would_put_wrong_words_in_a_chat_so_there_is_no_guess(self):
        for text in (
            "message knoxy on instagram, hi",  # "message" is the verb here: where does the name end?
            "message hi to knoxy, but don't press enter",
            "open instagram, message knoxy hi",
            "open instagram. message knoxy hi",
            "open instagram on opera message knoxy hi",
            "in opera, open instagram and message knoxy hi",
            "search youtube for lo-fi",
            "text knoxy on instagram",
            "text knoxy on instagram, messages are closed",
            "text knoxy on instagram, message ",
            "text a on instagram, message hi, then message bye",  # two messages
            'text a on instagram, message "hi" and "bye"',
            'search youtube for "lo-fi"',  # a quote, but nothing is being sent
            "text knoxy on instagram, message " + "x" * (intents.MAX_MESSAGE + 1),
            "",
        ):
            with self.subTest(text=text):
                self.assertIsNone(intents.message_text(text))


class UrlTests(unittest.TestCase):
    def test_known_sites_and_domains(self):
        self.assertEqual(to_url("YouTube", SITES), "https://www.youtube.com")
        self.assertEqual(to_url("github.com/foo", SITES), "https://github.com/foo")
        self.assertEqual(to_url("http://example.org", SITES), "http://example.org")

    def test_everything_else_is_refused(self):
        refused = ("javascript:alert(1)", "file:///c:/windows", "notasite", "two words.com")
        for target in (*refused, ""):
            with self.subTest(target=target):
                self.assertIsNone(to_url(target, SITES))


class RouterAgreementTests(unittest.TestCase):
    def test_requests_the_router_sends_to_control_are_understood(self):
        for text in (
            "open file explorer",
            "can you click start?",
            "hey teto, could you scroll down",
            "please go to youtube",
            "can you type (33887318) on my pc?",
            "visit github.com",
            "tap the search button",
        ):
            with self.subTest(text=text):
                self.assertEqual(route(text).mode, "control")
                self.assertNotEqual(parse(text).kind, "unknown")

    def test_chat_stays_chat(self):
        texts = ("can you explain recursion?", "how are you", "could you help me plan my week")
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(route(text).mode, "chat")


class SplitStepsTests(unittest.TestCase):
    def test_simple_chains(self):
        cases = {
            "go to youtube, click the search box, type lo-fi, press enter": [
                "go to youtube", "click the search box", "type lo-fi", "press enter"],
            "click the search box and type lo-fi and press enter": [
                "click the search box", "type lo-fi", "press enter"],
            "open settings then click wifi": ["open settings", "click wifi"],
            "scroll down 3; scroll up": ["scroll down 3", "scroll up"],
            "please open file explorer and then click downloads": [
                "open file explorer", "click downloads"],
        }  # fmt: skip
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(intents.split_steps(text), expected)

    def test_window_prefix_goes_on_click_and_open_steps_only(self):
        self.assertEqual(
            intents.split_steps("in opera, click the search box, then type lo-fi and press enter"),
            ["in opera, click the search box", "type lo-fi", "press enter"],
        )

    def test_my_pc_prefix_is_just_politeness(self):
        self.assertEqual(
            intents.split_steps("on my pc, open settings and click wifi"),
            ["open settings", "click wifi"],
        )

    def test_quoted_text_is_never_split(self):
        self.assertEqual(
            intents.split_steps('click search and type "rock, pop and jazz" then press enter'),
            ["click search", 'type "rock, pop and jazz"', "press enter"],
        )

    def test_not_a_chain_returns_none(self):
        for text in (
            "click save",                       # one step
            "click Save and Close",             # 'Close' is not a request: one click
            "type hello, world",                # the comma belongs to the text
            "type rock and roll",
            "click the Terms and Conditions link",
            "open youtube, soundcloud",
            "go to youtube and search for lo-fi",  # 'search for' is not understood
            "hello there",
        ):
            with self.subTest(text=text):
                self.assertIsNone(intents.split_steps(text))

    def test_every_step_parses(self):
        for step in intents.split_steps("in opera, click a, click b and press tab"):
            self.assertNotEqual(intents.parse(step).kind, "unknown")


class SpokenCorrectionTests(unittest.TestCase):
    """What Dawid said on 2026-11-07: "Can you open? I mean, click file in Visual Studio." became two steps."""

    def test_only_the_part_after_the_correction_counts(self):
        said = "Can you open? I mean, click file in Visual Studio."
        self.assertEqual(intents.parse(said), intents.Intent("click", target="file in Visual Studio"))
        self.assertIsNone(intents.split_steps(said))
        self.assertEqual(intents.parse("open notepad, actually open calculator").target, "calculator")
        self.assertEqual(intents.parse("sorry, can you open steam?").target, "steam")

    def test_text_to_type_is_never_cut(self):
        self.assertEqual(intents.parse("type sorry I'm late").text, "sorry I'm late")
        self.assertEqual(intents.parse("type I mean it").text, "I mean it")
        self.assertEqual(intents.parse("type hello, actually open notepad").kind, "type")

    def test_a_correction_without_a_request_after_it_changes_nothing(self):
        self.assertEqual(intents.parse("click I mean").target, "I mean")

    def test_leftover_punctuation_is_not_part_of_a_name(self):
        self.assertEqual(intents.parse("open ? steam").target, "steam")


class TrailingWindowTests(unittest.TestCase):
    def test_the_last_in_names_a_possible_window(self):
        self.assertEqual(intents.trailing_window("file in Visual Studio"), ("file", "Visual Studio"))
        self.assertEqual(intents.trailing_window("the Save button in the Notepad"), ("Save", "Notepad"))
        self.assertEqual(intents.trailing_window("Sign in in Chrome"), ("Sign in", "Chrome"))

    def test_no_window_at_the_end(self):
        self.assertIsNone(intents.trailing_window("Sign in"))
        self.assertIsNone(intents.trailing_window("play in my screen"))
        self.assertIsNone(intents.trailing_window("Start"))


if __name__ == "__main__":
    unittest.main()
