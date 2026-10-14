"""run_chatgpt.py - the ChatGPT chat test for VS Code's Run button (starts the Teto browser if needed).

ChatGPT must already be signed in in the Teto browser. See chatgpt_test.py for what the test may and may not do.
"""
import sys

import chatgpt_test
import run_wiki_live

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(chatgpt_test._main(sys.argv[1:]))
