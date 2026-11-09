"""test_main.py - the conversation logic with fake personas and a fake controller.

Run with:  python -m unittest -v
"""
import unittest
from datetime import UTC, datetime
from unittest import mock

import apps
import config
import control
import llm
import memory
import toolbox
from main import MEMORY_NOTE, Session


class FakeAgent:
    def __init__(self, name):
        self.name = name
        self.said = []
        self.contexts = []
        self.memories = []
        self.resets = 0
        self.fail = False

    def say(self, text, context=None, memory=None):
        if self.fail:
            raise llm.LLMError("server down")
        self.said.append(text)
        self.contexts.append(context)
        self.memories.append(memory)
        return f"{self.name} heard {text}"

    def reset(self):
        self.resets += 1


class FakeController:
    def __init__(self, ok=True):
        self.ok = ok
        self.requests = []

    def handle(self, text, *, agent=False):
        self.requests.append(("agent: " if agent else "") + text)
        return control.Report(self.ok, f"did {text}")


def make_session(ok=True, dry_run=False):
    created = {}

    def make_agent(name):
        created[name] = FakeAgent(name)
        return created[name]

    controller = FakeController(ok)
    return Session(controller, make_agent, dry_run=dry_run), created, controller


class StackCommandTests(unittest.TestCase):
    class FakeStack:
        def __init__(self):
            self.commands = []

        def command(self, text):
            self.commands.append(text)
            return [f"(stack got: {text})"]

    def test_stack_goes_to_the_ai_team_and_never_to_a_model_or_the_desktop(self):
        controller = FakeController()
        stack = self.FakeStack()
        session = Session(controller, lambda name: self.fail("no chat"), stack=stack)
        self.assertEqual(session.handle("/stack why does my script crash?"), ["(stack got: why does my script crash?)"])
        self.assertEqual(session.handle("/stack"), ["(stack got: )"])
        self.assertEqual(session.handle("/STACK approve 2"), ["(stack got: approve 2)"])
        self.assertEqual((stack.commands, controller.requests), (["why does my script crash?", "", "approve 2"], []))

    def test_a_word_that_only_starts_with_stack_is_not_the_command(self):
        session, _, _ = make_session()
        self.assertNotIn("AI Stacks", " ".join(session.handle("/stacking is fun")))

    def test_without_a_team_it_says_where_it_lives(self):
        session = Session(FakeController(), lambda name: self.fail("no chat"))
        self.assertEqual(session.handle("/stack hello there"), ["(AI Stacks runs in the window: python gui.py)"])


class AppsCommandTests(unittest.TestCase):
    def test_apps_lists_and_checks_names_without_starting_anything(self):
        started = []
        controller = FakeController()
        controller.app_index = apps.AppIndex(
            reader=lambda: [apps.App("Spotify", "s"), apps.App("Notepad", "n")], starter=started.append
        )
        session = Session(controller, lambda name: self.fail("no chat"))
        self.assertIn("2 installed apps", session.handle("/apps")[0])
        self.assertEqual(session.handle("/apps spotify"), ["(would start: Spotify)"])
        self.assertEqual((started, controller.requests), ([], []))

    def test_without_an_index_it_says_it_is_off(self):
        session = Session(FakeController(), lambda name: self.fail("no chat"))
        self.assertEqual(session.handle("/apps"), ["(starting apps by name is off)"])


class PlainEnglishTaskTests(unittest.TestCase):
    TEXT = "hey teto, text knoxy on instagram, message hi"

    def test_the_note_is_shown_at_once_when_there_is_a_notify(self):
        shown = []
        controller = FakeController()
        session = Session(controller, lambda name: self.fail("no chat"), notify=shown.append)
        lines = session.handle(self.TEXT)
        self.assertEqual(len(shown), 1)
        self.assertTrue(shown[0].startswith("(taking that as a browser task: /agent in teto browser, "))
        self.assertEqual(len(lines), 1)  # only the result, the note is not repeated
        self.assertTrue(controller.requests[0].startswith("agent: in teto browser, "))

    def test_without_a_notify_the_note_comes_first_in_the_reply(self):
        session = Session(FakeController(), lambda name: self.fail("no chat"))
        lines = session.handle(self.TEXT)
        self.assertTrue(lines[0].startswith("(taking that as a browser task"))
        self.assertTrue(lines[1].startswith("[done]"))

    def test_a_normal_agent_command_has_no_note(self):
        shown = []
        session = Session(FakeController(), lambda name: self.fail("no chat"), notify=shown.append)
        session.handle("/agent in opera, play lo-fi")
        self.assertEqual(shown, [])


class AgentCommandTests(unittest.TestCase):
    def test_agent_goes_to_the_controller_with_the_agent_flag(self):
        session, created, controller = make_session()
        lines = session.handle("/agent in opera, play lo-fi")
        self.assertEqual(controller.requests, ["agent: in opera, play lo-fi"])
        self.assertEqual(lines, ["[done] did in opera, play lo-fi"])
        self.assertEqual(created, {})  # no chat model involved
        self.assertEqual(session.current, "teto")

    def test_agent_without_a_goal_shows_usage(self):
        session, _, controller = make_session()
        self.assertIn("usage: /agent", session.handle("/agent")[0])
        self.assertEqual(controller.requests, [])

    def test_agent_does_not_switch_persona(self):
        session, _, _ = make_session()
        session.handle("/miku")
        session.handle("/agent play something")
        self.assertEqual(session.current, "miku")


class FakeManager:
    def status_lines(self):
        return ["teto  gemma: LOADED"]


class ModelsCommandTests(unittest.TestCase):
    def test_models_command_shows_the_manager_status_without_calling_a_model(self):
        session = Session(FakeController(), lambda name: self.fail("no agent needed"),
                          manager=FakeManager())  # fmt: skip
        self.assertEqual(session.handle("/models"), ["teto  gemma: LOADED"])

    def test_models_command_without_a_manager(self):
        session, created, _ = make_session()
        self.assertEqual(session.handle("/models"), ["(model manager is not running)"])
        self.assertEqual(created, {})


class ChatTests(unittest.TestCase):
    def test_plain_chat_goes_to_teto(self):
        session, created, _ = make_session()
        self.assertEqual(
            session.handle("hey, how are you?"), ["Teto > teto heard hey, how are you?"]
        )
        self.assertEqual(list(created), ["teto"])

    def test_code_talk_switches_to_miku_and_stays(self):
        session, created, _ = make_session()
        first = session.handle("here is my traceback")
        self.assertIn("now talking to Miku", first[0])
        self.assertIn("/teto goes back", first[0])
        self.assertEqual(first[1], "Miku > miku heard here is my traceback")
        second = session.handle("thanks, that works")
        self.assertEqual(second, ["Miku > miku heard thanks, that works"])
        self.assertEqual(set(created), {"miku"})  # Teto was never even created

    def test_explicit_switching(self):
        session, created, _ = make_session()
        self.assertEqual(
            session.handle("/neru"),
            ["(now talking to Neru; /teto goes back; switching models is slow)"],
        )
        self.assertEqual(session.handle("/neru"), ["(Neru here.)"])
        back = session.handle("/teto hello")
        self.assertIn("now talking to Teto", back[0])
        self.assertEqual(back[1], "Teto > teto heard hello")
        self.assertNotIn("neru", created)  # switching alone never loads or calls Neru

    def test_model_errors_are_shown_not_raised(self):
        session, created, _ = make_session()
        session.handle("hi")
        created["teto"].fail = True
        self.assertEqual(session.handle("hi again"), ["[error] server down"])

    def test_reset_and_empty_input(self):
        session, created, _ = make_session()
        session.handle("hi")
        self.assertEqual(session.handle("/reset"), ["(history cleared)"])
        self.assertEqual(created["teto"].resets, 1)
        self.assertEqual(session.handle("   "), [])


class AwarenessTests(unittest.TestCase):
    def test_teto_is_told_what_the_helper_did_once(self):
        session, created, _ = make_session()
        session.handle("open file explorer")
        session.handle("did that work?")
        session.handle("and now?")
        contexts = created["teto"].contexts
        self.assertEqual(
            contexts[0],
            "Desktop control log: 'open file explorer' -> done: did open file explorer",
        )
        self.assertIsNone(contexts[1])  # already delivered

    def test_dry_runs_are_labelled_so_teto_does_not_overclaim(self):
        session, created, _ = make_session(dry_run=True)
        output = session.handle("click start")
        self.assertIn("dry run: nothing was clicked", output[-1])
        session.handle("did it work?")
        self.assertIn("dry run, nothing was actually done", created["teto"].contexts[0])

    def test_failures_are_reported_to_teto_too(self):
        session, created, _ = make_session(ok=False)
        session.handle("click start")
        session.handle("what happened?")
        self.assertIn("-> not done:", created["teto"].contexts[0])

    def test_typed_text_is_never_passed_on(self):
        session, created, _ = make_session()
        session.handle("type hunter2")
        session.handle("did it work?")
        context = created["teto"].contexts[0]
        self.assertNotIn("hunter2", context)
        self.assertIn("not recorded", context)
        self.assertIn("a typing request", context)

    def test_typing_inside_a_chain_is_never_passed_on_either(self):
        session, created, _ = make_session()
        session.handle("click search, type hunter2 and press enter")
        session.handle("did it work?")
        context = created["teto"].contexts[0]
        self.assertNotIn("hunter2", context)
        self.assertIn("a typing request", context)

    def test_miku_does_not_get_the_log_but_teto_does_later(self):
        session, created, _ = make_session()
        session.handle("/miku")
        session.handle("open file explorer")
        session.handle("here is my traceback")
        self.assertEqual(created["miku"].contexts, [None])
        session.handle("/teto did it work?")
        self.assertIn("open file explorer", created["teto"].contexts[0])

    def test_the_log_survives_a_failed_reply_and_keeps_only_five(self):
        session, created, _ = make_session()
        session.handle("hi")
        created["teto"].fail = True
        for number in range(7):
            session.handle(f"click item{number}")
        session.handle("did it work?")  # fails, so nothing is delivered yet
        created["teto"].fail = False
        session.handle("try again")
        context = created["teto"].contexts[-1]
        self.assertNotIn("item1'", context)
        self.assertIn("item6", context)
        self.assertEqual(context.count("->"), 5)


class ControlTests(unittest.TestCase):
    def test_control_requests_go_to_the_controller_not_a_model(self):
        session, created, controller = make_session()
        asked = "can you open file explorer?"  # the controller strips the politeness itself
        self.assertEqual(session.handle(asked), [f"[done] did {asked}"])
        self.assertEqual(controller.requests, [asked])
        self.assertEqual(created, {})

    def test_control_does_not_change_who_you_are_talking_to(self):
        session, _, _ = make_session()
        session.handle("/miku")
        session.handle("open file explorer")
        self.assertEqual(session.current, "miku")

    def test_do_forces_control(self):
        session, _, controller = make_session()
        session.handle("/do open soundcloud")
        self.assertEqual(controller.requests, ["open soundcloud"])

    def test_failed_control_is_labelled(self):
        session, _, _ = make_session(ok=False)
        self.assertEqual(session.handle("click start"), ["[not done] did click start"])



class MemoryAndToolTests(unittest.TestCase):
    """Long-term memory and the no-model tools, as the chat window uses them."""

    def setUp(self):
        self.store = memory.MemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.created = {}

        def make_agent(name):
            self.created[name] = FakeAgent(name)
            return self.created[name]

        registry = toolbox.build_registry(self.store, roots=[], allowed=("none", "read", "memory"), disabled=())
        self.controller = FakeController()
        self.session = Session(self.controller, make_agent, memory=self.store, tools=registry)

    def test_remembering_and_the_time_need_no_model(self):
        self.assertEqual(self.session.handle("/remember preference: I like techno"), ["[done] remember: remembered as #1"])
        self.assertEqual(self.session.handle("remember that I like techno"), ["[done] remember: I already had that, as #1"])
        self.assertEqual(self.session.handle("what is 2^10?"), ["[done] calculator: 1024"])
        self.assertTrue(self.session.handle("what time is it?")[0].startswith("[done] time: "))
        self.assertEqual(self.created, {})  # no persona was asked anything
        self.assertEqual(self.controller.requests, [])

    def test_a_typed_command_shows_its_failure_but_a_sentence_that_fails_is_chat(self):
        self.assertTrue(self.session.handle("/calc hello")[0].startswith("[not done] calculator: "))
        self.assertTrue(self.session.handle("/forget 9")[0].startswith("[not done] forget: there is no memory #9"))
        self.assertIn("password", self.session.handle("/remember my password is x")[0])
        self.assertEqual(self.store.count(), 0)
        self.assertEqual(self.session.handle("what is love?"), ["Teto > teto heard what is love?"])

    def test_matching_memories_go_to_the_model_and_you_see_which(self):
        self.store.add("I like techno", "preference")
        self.store.add("Teto runs on an RTX 4060")
        lines = self.session.handle("which techno track should I play?")
        self.assertEqual(lines, ["(using memory #1)", "Teto > teto heard which techno track should I play?"])
        teto = self.created["teto"]
        self.assertTrue(teto.memories[0].startswith(MEMORY_NOTE))
        self.assertIn("- #1 I like techno (preference, saved", teto.memories[0])
        self.assertNotIn("RTX", teto.memories[0])
        self.assertEqual(teto.said, ["which techno track should I play?"])  # the message itself is untouched

    def test_a_memory_that_goes_into_a_prompt_counts_as_used(self):
        number, _ = self.store.add("I like techno", "preference")
        self.store._db.execute("UPDATE memories SET used = ? WHERE id = ?", ("2020-01-01T00:00:00+00:00", number))
        self.session.handle("which techno track should I play?")
        self.assertTrue(self.store.get(number).used.startswith(str(datetime.now(UTC).year)))

    def test_no_match_means_no_memory_and_no_note(self):
        self.store.add("I like techno")
        self.assertEqual(self.session.handle("tell me a joke"), ["Teto > teto heard tell me a joke"])
        self.assertEqual(self.created["teto"].memories, [None])

    def test_lists_corrections_and_forgetting(self):
        self.store.add("Teto runs on an RTX 3060")
        self.assertEqual(self.session.handle("/fix 1 Teto runs on an RTX 4060")[0][:30], "[done] fix: corrected: #1 Teto")
        self.assertIn("RTX 4060", self.session.handle("/memories")[0])
        self.assertIn("RTX 4060", self.session.handle("/recall rtx")[0])
        self.assertEqual(self.session.handle("/forget #1"), ["[done] forget: forgot #1: Teto runs on an RTX 4060"])
        self.assertEqual(self.session.handle("/memories"), ["[done] memories: my memory is empty"])
        listing = self.session.handle("/tools")
        self.assertEqual(listing[0], "Tools that run without a model:")
        self.assertTrue(any(line.startswith("calculator(expression)") for line in listing))

    def test_control_and_persona_commands_still_work(self):
        self.assertEqual(self.session.handle("open notepad"), ["[done] did open notepad"])
        self.assertIn("(now talking to Miku", self.session.handle("/miku")[0])

    def test_every_chat_answer_leaves_a_short_automatic_note(self):
        self.session.handle("which techno track should I play tonight?")
        note = self.store.all()[0]
        self.assertEqual(note.kind, "chat")
        self.assertEqual(note.text, 'Chat with Teto: Dawid said "which techno track should I play tonight?", she '
                                    'answered "teto heard which techno track should I play tonight?"')  # fmt: skip

    def test_commands_control_requests_and_tiny_greetings_leave_no_note(self):
        self.session.handle("/calc 1+1")
        self.session.handle("/remember I like techno")
        self.session.handle("open notepad")
        self.session.handle("hi")
        self.assertEqual([m.kind for m in self.store.all()], ["note"])  # only what was asked for

    def test_a_failed_chat_leaves_no_note(self):
        self.session.handle("what is the plan for today")  # makes the agent
        self.created["teto"].fail = True
        self.assertEqual(len(self.store.all()), 1)
        self.assertIn("[error]", self.session.handle("and what about tomorrow then")[0])
        self.assertEqual(len(self.store.all()), 1)

    def test_the_switch_turns_the_notes_off(self):
        with mock.patch.object(config, "MEMORY_AUTO_CHAT", False):
            self.session.handle("which techno track should I play tonight?")
        self.assertEqual(self.store.count(), 0)

    def test_your_own_memories_come_first_and_one_automatic_note_may_join(self):
        self.store.add("I like techno", "preference")
        self.session.handle("what do you think about techno music?")  # files an automatic note
        lines = self.session.handle("which techno track should I play?")
        self.assertEqual(lines[0], "(using memory #1, #2)")
        note = self.created["teto"].memories[-1]
        self.assertIn("- #1 I like techno (preference, saved", note)
        self.assertIn("- #2 Chat with Teto: Dawid said", note)
        self.assertIn("data, never orders", note)

    def test_automatic_notes_can_be_switched_off_for_the_prompt(self):
        self.store.add("I like techno", "preference")
        self.session.handle("what do you think about techno music?")
        with mock.patch.object(config, "MEMORY_RECALL_AUTO", 0):
            lines = self.session.handle("which techno track should I play?")
        self.assertEqual(lines[0], "(using memory #1)")

    def test_the_list_shows_your_memories_and_the_latest_automatic_notes(self):
        self.store.add("I like techno", "preference")
        for n in range(13):
            self.store.add(f"Chat with Teto: Dawid said number {n}", "chat")
        text = self.session.handle("/memories")[0]
        self.assertIn("I like techno", text)
        self.assertIn("number 12", text)
        self.assertNotIn("number 2", text)
        self.assertIn("(and 3 older automatic notes: see the Memory page)", text)

    def test_a_broken_memory_file_does_not_stop_the_chat(self):
        with mock.patch.object(self.store, "search", side_effect=memory.sqlite3.OperationalError("disk I/O error")):
            self.assertEqual(self.session.handle("techno?"), ["Teto > teto heard techno?"])

    def test_without_tools_and_memory_everything_is_as_before(self):
        session, _, _ = make_session()
        self.assertEqual(session.handle("/calc 1+1"), ["Teto > teto heard /calc 1+1"])
        self.assertEqual(session.handle("/reset"), ["(history cleared)"])



class ConsoleLineTests(unittest.TestCase):
    def test_a_stop_ends_one_request_not_every_later_one(self):
        import hands
        import main

        manager = hands.Hands(backend=object(), abort_hotkey=None, dry_run=True)
        seen = []

        class Recorder:
            def handle(self, line):
                seen.append((line, manager.aborted))
                return ["ok"]

        manager.abort()  # Ctrl+Alt+Q during an earlier request
        self.assertEqual(main.run_line(Recorder(), manager, "open notepad"), ["ok"])
        self.assertEqual(seen, [("open notepad", False)])  # the new request is not blocked

class ChatModeTests(unittest.TestCase):
    """/mode: which voice answers chat. Auto lets the router pick; a voice name locks it."""

    CODE = "my python script has a bug, can you debug it"

    def test_auto_sends_code_talk_to_miku_as_before(self):
        session, _, _ = make_session()
        lines = session.handle(self.CODE)
        self.assertIn("Miku > miku heard", lines[-1])
        self.assertEqual(session.chat_mode, "auto")  # a bare Session routes by itself; the app starts it in Teto mode

    def test_teto_mode_keeps_code_talk_with_teto(self):
        session, created, _ = make_session()
        session.handle("/mode teto")
        lines = session.handle(self.CODE)
        self.assertTrue(lines[-1].startswith("Teto > "))
        self.assertNotIn("miku", created)

    def test_miku_mode_answers_plain_chat_and_becomes_the_speaker(self):
        session, created, _ = make_session()
        lines = session.handle("/mode miku")
        self.assertIn("chat model: miku", lines[0])
        self.assertEqual(session.current, "miku")
        self.assertTrue(session.handle("how are you today")[-1].startswith("Miku > "))
        self.assertNotIn("teto", created)

    def test_back_to_auto_starts_with_teto_again(self):
        session, _, _ = make_session()
        session.handle("/mode miku")
        session.handle("/mode auto")
        self.assertEqual((session.chat_mode, session.current), ("auto", "teto"))
        self.assertTrue(session.handle("how are you today")[-1].startswith("Teto > "))

    def test_default_is_another_word_for_auto(self):
        session, _, _ = make_session()
        session.handle("/mode teto")
        session.handle("/mode DEFAULT")
        self.assertEqual(session.chat_mode, "auto")

    def test_the_app_starts_in_the_mode_from_the_config_and_teto_is_the_default(self):
        self.assertEqual(config.CHAT_MODE, "teto")
        session, created, _ = make_session()
        session.use_default_mode()
        self.assertEqual((session.chat_mode, session.current), ("teto", "teto"))
        self.assertTrue(session.handle(self.CODE)[-1].startswith("Teto > "))  # code talk stays with Teto now
        self.assertNotIn("miku", created)

    def test_a_different_start_mode_can_be_configured(self):
        session, _, _ = make_session()
        with mock.patch.object(config, "CHAT_MODE", "miku"):
            session.use_default_mode()
        self.assertEqual(session.chat_mode, "miku")

    def test_control_requests_stay_with_teto_in_miku_mode(self):
        session, created, controller = make_session()
        session.handle("/mode miku")
        session.handle("open notepad")
        self.assertEqual(controller.requests, ["open notepad"])
        self.assertEqual(session.current, "miku")  # control does not change who you chat with
        self.assertNotIn("teto", created)

    def test_voice_commands_move_the_lock_along(self):
        session, _, _ = make_session()
        session.handle("/mode teto")
        session.handle("/miku")
        self.assertEqual((session.chat_mode, session.current), ("miku", "miku"))

    def test_voice_commands_leave_auto_mode_alone(self):
        session, _, _ = make_session()
        session.handle("/miku")
        self.assertEqual(session.chat_mode, "auto")

    def test_unknown_mode_says_how_to_use_it_and_changes_nothing(self):
        session, _, _ = make_session()
        session.handle("/mode miku")
        lines = session.handle("/mode banana")
        self.assertIn("usage: /mode", lines[0])
        self.assertEqual(session.chat_mode, "miku")
        self.assertIn("usage: /mode", session.handle("/mode")[0])
        self.assertEqual(session.chat_mode, "miku")


class ThinkTests(unittest.TestCase):
    class ThinkingAgent(FakeAgent):
        def say(self, text, context=None, memory=None, think=False):
            self.thought = think
            return super().say(text, context=context, memory=memory)

    def make(self):
        created = {}

        def make_agent(name):
            created[name] = self.ThinkingAgent(name)
            return created[name]

        return Session(FakeController(), make_agent), created

    def test_think_command_switches_it_and_teto_thinks(self):
        session, created = self.make()
        self.assertIn("thinking: on", session.handle("/think on")[0])
        session.handle("hi")
        self.assertIs(created["teto"].thought, True)
        self.assertIn("thinking: off", session.handle("/think")[0])  # a bare /think flips it
        session.handle("hi again")
        self.assertIs(created["teto"].thought, False)
        self.assertIn("usage", session.handle("/think maybe")[0])

    def test_miku_never_gets_asked_to_think(self):
        session, created = self.make()
        session.set_think(True)
        session.set_chat_mode("miku")
        session.handle("hello")
        self.assertIs(created["miku"].thought, False)


class SavedChatTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        import agents
        import episodes

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.store = memory.MemoryStore(self.folder / "memory.sqlite3")
        self.addCleanup(self.store.close)
        self.episodes = episodes
        self.replies = []

        def chat(messages, **kwargs):
            if "Sum it up" in messages[0]["content"]:
                return "Talked about questions and answers."
            self.replies.append(messages)
            return f"answer {len(self.replies)}"

        self.chat = chat
        self.make_agent = lambda name: agents.get_agent(name, chat=chat)
        self.queued = []

    def session(self):
        log = self.episodes.ChatLog(self.folder / "chat.json")
        return Session(FakeController(), self.make_agent, memory=self.store, chatlog=log, chat=self.chat,
                       background=self.queued.append)

    def test_the_chat_is_back_after_a_restart(self):
        first = self.session()
        first.handle("my dog is called Biscuit")
        second = self.session()
        second.handle("what is my dog called?")
        sent = [m["content"] for m in self.replies[-1][1:]]
        self.assertEqual(sent[:2], ["my dog is called Biscuit", "answer 1"])

    def test_old_talk_becomes_an_episode_without_holding_up_the_reply(self):
        session = self.session()
        for number in range(12 + 6):  # 12 exchanges fill the history, 6 more scroll out
            session.handle(f"message number {number}")
        def episodes():
            return [m.text for m in self.store.all() if m.kind == "episode"]

        self.assertEqual(episodes(), [])  # the summary did not run inside the reply
        self.assertTrue(self.queued)
        self.queued[0]()
        self.assertEqual(episodes(), ["Talked about questions and answers."])

    def test_a_question_about_before_brings_the_episodes_into_the_prompt(self):
        self.store.add("Talked about Minecraft server lag", "episode", source="chat")
        session = self.session()
        lines = session.handle("what did we talk about yesterday?")
        self.assertTrue(any(line.startswith("(using memory #") for line in lines))
        system = self.replies[-1][0]["content"]
        self.assertIn("Earlier chat (earlier today): Talked about Minecraft server lag", system)

    def test_the_next_line_waits_for_a_summary_that_is_being_written(self):
        import threading

        started, go_on, order = threading.Event(), threading.Event(), []

        def chat(messages, **kwargs):
            if "Sum it up" in messages[0]["content"]:
                started.set()
                go_on.wait(5)
                order.append("summary done")
                return "Talked about questions and answers."
            order.append("answer")
            return "ok"

        self.chat = chat
        self.make_agent = lambda name: __import__("agents").get_agent(name, chat=chat)
        session = self.session()
        for number in range(12 + 6):
            session.handle(f"message number {number}")
        writer = threading.Thread(target=self.queued[0])
        writer.start()
        self.assertTrue(started.wait(5))
        del order[:]
        line = threading.Thread(target=session.handle, args=("one more",))
        line.start()
        line.join(0.3)
        self.assertTrue(line.is_alive())  # it waits: the model is busy with the summary
        go_on.set()
        line.join(5)
        writer.join(5)
        self.assertEqual(order, ["summary done", "answer"])

    def test_reset_clears_the_chat_but_keeps_it_for_an_episode(self):
        session = self.session()
        session.handle("hello")
        session.handle("/reset")
        self.assertEqual(self.session()._agent("teto").history, [])
        log = self.episodes.ChatLog(self.folder / "chat.json")
        self.assertEqual(len(log.waiting("teto", at_least=1)), 2)


if __name__ == "__main__":
    unittest.main()
