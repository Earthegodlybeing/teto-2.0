"""run_big_problem.py - Teto works on ONE hard problem with ChatGPT and then with DeepSeek, for VS Code's Run button.

Both sites must be signed in in the Teto browser (this never types a password). The SAME problem goes to both: one
talk each (chatgpt_dialog.py, deepseek_dialog.py), saved in logs/, so the two final answers can be compared.
Another problem: change PROBLEM and ANSWER. Keep PROBLEM under ~300 characters (a message is cut at 700, and Teto's
first idea goes into it too). ANSWER is only the "known answer" check printed at the end, it never decides anything.
"""
import re
import sys

import chatgpt_dialog
import deepseek_dialog
import run_wiki_live

PROBLEM = (
    "100 prisoners are numbered 1-100. 100 boxes hold the numbers 1-100 in random order. Each prisoner opens at most "
    "50 boxes looking for his own number, and nobody can communicate once it starts. All must succeed. "
    "What is the best strategy and its success probability?"
)
# the cycle-following strategy: about 31% (0.3118; the limit for many prisoners is 1 - ln 2 = 0.3069)
ANSWER = re.compile(r"\b(?:31(?:\.\d+)?|30\.[6-9]\d*)\s*%|\b0\.3[01]\d*|1\s*-\s*ln\s*\(?2", re.IGNORECASE)

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    chatgpt_dialog.CHECK = ANSWER  # save() and the last console line of both talks use it (the label there still says 7 crossings)
    codes = [chatgpt_dialog._main([PROBLEM]), deepseek_dialog._main([PROBLEM])]
    sys.exit(max(codes))
