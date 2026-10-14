"""run_wiki_baseline.py - `python wiki_eval.py --baseline` for VS Code's Run button (it passes no arguments).

Read-only: the Wikipedia API gives article text, your local model answers. Nothing is clicked.
Extra arguments still work: python run_wiki_baseline.py --only 1,2
"""
import sys

import wiki_eval

if __name__ == "__main__":
    sys.exit(wiki_eval._main(["--baseline", *sys.argv[1:]]))
