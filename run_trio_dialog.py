"""run_trio_dialog.py - Teto connects ChatGPT and DeepSeek, for VS Code's Run button. See trio_dialog.py.

Both must be logged in in the Teto browser and its window must be visible (not behind another window).
"""
import sys

import run_wiki_live
import trio_dialog

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(trio_dialog._main(sys.argv[1:]))
