"""run_wiki_miku.py - the live Wikipedia test on the "miku" model, for VS Code's Run button.

All 12 questions of evals/wiki_questions.json (run_wiki_live.py: three), with miku as the agent and the
picker, and each question also gets a baseline run (the Wikipedia API text + miku), so a wrong screen run can be told apart from a
model that cannot read. Needs a miku model in LM Studio; the first call loads it (a swap).
Other arguments replace the defaults:  python run_wiki_miku.py --live --baseline --model neru --only 1,4
"""
import sys

import run_wiki_live
import wiki_eval

DEFAULT = ["--live", "--baseline", "--model", "miku"]

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(wiki_eval._main(sys.argv[1:] or DEFAULT))
