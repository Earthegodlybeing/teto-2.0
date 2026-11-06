"""run_meetup.py - Teto hosts any mix of AIs on one problem, for the Jobs page ("AI meetup") and VS Code's Run button.

    python run_meetup.py [--chatgpt] [--deepseek] [--codex] [--neru] [--miku] ["your problem"]

Read meetup.py first. The Teto browser is started only when ChatGPT or DeepSeek takes part.
"""
import sys

import meetup

if __name__ == "__main__":
    try:
        chosen, _problem = meetup.parse(sys.argv[1:])
    except SystemExit as exc:
        sys.exit(2 if exc.code else 0)
    if any(key in meetup.BROWSER for key in chosen):
        import run_wiki_live

        if not run_wiki_live.ensure_teto_browser():
            sys.exit(1)
    sys.exit(meetup._main(sys.argv[1:]))
