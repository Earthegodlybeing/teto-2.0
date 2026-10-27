"""run_claude_verdict.py - read Claude's pasted answer, for VS Code's Run button and the Jobs page.

    python run_claude_verdict.py [logs/claude_reply.txt]      (or --reply FILE)

Nothing is sent, applied or run: the verdict and any proposed fix are saved in logs/. See claude_dialog.py.
"""
import sys

import claude_dialog

if __name__ == "__main__":
    sys.exit(claude_dialog._main(["verdict", *sys.argv[1:]]))
