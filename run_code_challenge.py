"""run_code_challenge.py - Teto, ChatGPT and DeepSeek challenge each other's code, for VS Code's Run button.

See code_challenge.py. Both sites must be logged in in the Teto browser and its window must be visible.
"""
import sys

import code_challenge
import run_wiki_live

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(code_challenge._main(sys.argv[1:]))
