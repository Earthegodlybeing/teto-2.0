"""run_deepseek_dialog.py - Teto and DeepSeek solve a problem together, for VS Code's Run button.

DeepSeek must be logged in in the Teto browser. See deepseek_dialog.py.
"""
import sys

import deepseek_dialog
import run_wiki_live

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(deepseek_dialog._main(sys.argv[1:]))
