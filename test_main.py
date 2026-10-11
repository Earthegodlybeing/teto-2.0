"""test_main.py - the conversation logic with fake personas and a fake controller.

Run with:  python -m unittest -v
"""
import unittest

import control
import llm
from main import Session


class FakeAgent:
    def __init__(self, name):
        self.name = name
        self.said = []
        self.contexts = []
        self.resets = 0
        self.fail = False

    def say(self, text, context=None):
        if self.fail:
            raise llm.LLMError("server down")
        self.said.append(text)
        self.contexts.append(context)
        return f"{self.name} heard {text}"

    def reset(self):
        self.resets += 1


class FakeController:
    def __init__(self, ok=True):
        self.ok = ok
        self.requests = []

    def handle(self, text):
        self.requests.append(text)
        return control.Report(self.ok, f"did {text}")


def make_session(ok=True, dry_run=False):
    created = {}

    def make_agent(name):
        created[name] = FakeAgent(name)
        return created[name]

    controller = FakeController(ok)
    return Session(controller, make_agent, dry_run=dry_run), created, controller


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


if __name__ == "__main__":
    unittest.main()
