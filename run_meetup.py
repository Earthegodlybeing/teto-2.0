"""run_meetup.py - Teto hosts any mix of AIs on one problem, for the Jobs page ("AI meetup") and VS Code's Run button.

    python run_meetup.py [--chatgpt] [--deepseek] [--codex] [--neru] [--miku] ["your problem"]
    python run_meetup.py --kind duel ["a small Python function with examples"]     (the code duel, code_challenge.py)

Read meetup.py first. The Teto browser is started only when ChatGPT or DeepSeek takes part.
"""
import sys

import meetup


def split_kind(argv):
    """("talk" or "duel", the rest): the Jobs page's "Kind" drop-down (Dawid 2026-11-09: one job, not two)."""
    kind, rest, args = "talk", [], iter(argv)
    for arg in args:
        if arg == "--kind":
            kind = next(args, "talk")
        else:
            rest.append(arg)
    return kind, rest


if __name__ == "__main__":
    kind, argv = split_kind(sys.argv[1:])
    if kind == "duel":  # Teto, ChatGPT and DeepSeek write code and vote (code_challenge.py); the ticks do not count
        import code_challenge
        import run_wiki_live

        if not run_wiki_live.ensure_teto_browser():
            sys.exit(1)
        sys.exit(code_challenge._main([arg for arg in argv if not arg.startswith("--")]))
    sys.argv[1:] = argv
    try:
        chosen, _problem = meetup.parse(sys.argv[1:])
    except SystemExit as exc:
        sys.exit(2 if exc.code else 0)
    if any(key in meetup.BROWSER for key in chosen):
        import run_wiki_live

        if not run_wiki_live.ensure_teto_browser():
            sys.exit(1)
    sys.exit(meetup._main(sys.argv[1:]))
