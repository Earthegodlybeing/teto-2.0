import unittest

import autopilot
import chatgpt_test as ct


def gate(host="chatgpt.com"):
    said = []
    return ct.ChatGate(lambda: host, say=said.append), said


class ChatGateTests(unittest.TestCase):
    def test_it_opens_chatgpt_and_nothing_else(self):
        g, _ = gate("")
        self.assertTrue(g("open https://chatgpt.com in the Teto browser (this address is not one of your known sites)"))
        self.assertTrue(g("open https://chat.openai.com/ in the Teto browser"))
        self.assertFalse(g("open https://evil.example/chatgpt.com in the Teto browser"))
        self.assertFalse(g("open https://chatgpt.com.evil.example in the Teto browser"))

    def test_it_types_a_short_message_into_the_box_while_chatgpt_is_in_front(self):
        g, _ = gate()
        self.assertTrue(g(f"type {len(ct.MESSAGE)} characters into 'Ask anything' (not a search box)"))
        self.assertFalse(g(f"type {len(ct.MESSAGE) + 50} characters into 'Ask anything'"))

    def test_nothing_but_opening_chatgpt_is_allowed_on_another_site(self):
        g, _ = gate("example.com")
        self.assertFalse(g("type 10 characters into 'Ask anything'"))
        self.assertFalse(g("press enter (Enter can submit or send something)"))
        self.assertFalse(g("click 'Ask anything' on 'Example'"))

    def test_nothing_is_allowed_when_the_front_tab_is_unknown(self):
        def broken():
            raise OSError("no browser")

        g = ct.ChatGate(broken, say=lambda _: None)
        self.assertFalse(g("press enter"))

    def test_enter_sends_at_most_twice(self):
        g, _ = gate()
        self.assertTrue(g("press enter (Enter can submit or send something)"))
        self.assertTrue(g("press enter"))
        self.assertFalse(g("press enter"))

    def test_the_limits_can_be_raised_for_a_longer_conversation(self):
        g = ct.ChatGate(lambda: "chatgpt.com", say=lambda _: None, max_chars=700, max_sends=3)
        self.assertTrue(g("type 700 characters into 'Ask ChatGPT'"))
        self.assertFalse(g("type 701 characters into 'Ask ChatGPT'"))
        self.assertEqual([g("press enter") for _ in range(4)], [True, True, True, False])

    def test_other_keys_are_refused(self):
        g, _ = gate()
        self.assertFalse(g("press ctrl+w (can change or trigger something)"))
        self.assertFalse(g("press delete"))

    def test_login_and_account_buttons_are_refused(self):
        g, _ = gate()
        for name in ("Log in", "Sign up for free", "Upgrade plan", "Password", "Email address", "Delete chat"):
            with self.subTest(name=name):
                self.assertFalse(g(f"click '{name}' on 'ChatGPT' (this window looks sensitive)"))

    def test_the_message_box_is_clicked_and_a_send_button_counts_as_a_send(self):
        g, _ = gate()
        self.assertTrue(g("click 'Message ChatGPT' on 'ChatGPT'"))
        self.assertTrue(g("click 'Send prompt' on 'ChatGPT' (this sends, posts or calls)"))
        self.assertTrue(g("click 'Send message' on 'ChatGPT'"))
        self.assertFalse(g("click 'Send prompt' on 'ChatGPT'"))  # the third send

    def test_an_unknown_question_is_refused_and_every_answer_is_said(self):
        g, said = gate()
        self.assertFalse(g("do something strange"))
        self.assertEqual(len(said), 1)
        self.assertIn("NO", said[0])

    def test_the_answer_check(self):
        self.assertTrue(ct.is_right("Warsaw"))
        self.assertTrue(ct.is_right("The capital is Warszawa."))
        self.assertFalse(ct.is_right("Krakow"))
        self.assertFalse(ct.is_right(""))

    def test_the_goal_asks_a_question_and_gives_the_message_to_type(self):
        self.assertIn(ct.MESSAGE, ct.GOAL)
        self.assertEqual(autopilot.question_of(ct.GOAL), "what did ChatGPT reply?")
        self.assertFalse(autopilot.types_whole_question(f"type {ct.MESSAGE}", ct.GOAL))


if __name__ == "__main__":
    unittest.main()
