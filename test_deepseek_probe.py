import json
import unittest

import deepseek_probe as dp
import testbrowser

CHAT = '<textarea placeholder="Message DeepSeek"></textarea><div class="ds-markdown">hello</div><button>Send</button>'
LOGIN = '<input type="password"><input placeholder="Phone"><button>Log in</button>'


class GuessTests(unittest.TestCase):
    def test_login_address_or_password_box_means_not_logged_in(self):
        self.assertFalse(dp.logged_in({"url": "https://chat.deepseek.com/sign_in", "boxes": ["input"], "password": False}))
        self.assertFalse(dp.logged_in({"url": "https://chat.deepseek.com/", "boxes": ["input"], "password": True}))
        self.assertFalse(dp.logged_in({"url": "https://chat.deepseek.com/", "boxes": [], "password": False}))

    def test_a_chat_page_with_a_message_box_is_logged_in(self):
        self.assertTrue(dp.logged_in({"url": "https://chat.deepseek.com/", "boxes": ["textarea Message"], "password": False}))


@unittest.skipUnless(testbrowser.CHROME, "no Chromium found (set TETO_TEST_CHROME)")
class ProbeJsTests(unittest.TestCase):
    def report(self, html):
        return json.loads(testbrowser.open_page(self, "<body>" + html + "</body>").evaluate(dp.JS))

    def test_a_chat_page(self):
        data = self.report(CHAT)
        self.assertEqual(data["counts"][".ds-markdown"], 1)
        self.assertFalse(data["password"])
        self.assertTrue(dp.logged_in({**data, "url": "https://chat.deepseek.com/"}))

    def test_a_login_page(self):
        data = self.report(LOGIN)
        self.assertTrue(data["password"])
        self.assertFalse(dp.logged_in({**data, "url": "https://chat.deepseek.com/"}))


class LookTests(unittest.TestCase):
    def test_it_opens_a_new_tab_and_reads_it(self):
        calls = []

        class Session:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def evaluate(self, js):
                return json.dumps({"url": dp.URL, "boxes": [], "password": False})

        class Browser:
            def new_tab(self, url):
                calls.append(("new", url))
                return {"id": "1"}

            def activate(self, tab):
                calls.append(("activate", tab["id"]))

            def open(self, tab):
                return Session()

        report = dp.look(Browser(), sleep=lambda s: None)
        self.assertEqual(calls, [("new", dp.URL), ("activate", "1")])
        self.assertEqual(report["url"], dp.URL)


if __name__ == "__main__":
    unittest.main()
