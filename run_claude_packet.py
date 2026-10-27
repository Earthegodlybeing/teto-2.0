"""run_claude_packet.py - write the review packet Claude gets, for VS Code's Run button and the Jobs page.

    python run_claude_packet.py --idea idea.txt --diff change.diff [--goal F] [--spec F] [--tests F]
                                [--not-tested "text"] [--out review_packet.md]

Nothing is sent anywhere. See claude_dialog.py.
"""
import sys

import claude_dialog

if __name__ == "__main__":
    sys.exit(claude_dialog._main(["packet", *sys.argv[1:]]))
