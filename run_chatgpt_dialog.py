"""run_chatgpt_dialog.py - Teto and ChatGPT solve a problem together, for VS Code's Run button.

Starts the Teto browser if needed. ChatGPT must be signed in there. See chatgpt_dialog.py.
Another problem:  python run_chatgpt_dialog.py "your problem here"
"""
import sys

import chatgpt_dialog
import run_wiki_live

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(chatgpt_dialog._main(sys.argv[1:]))
