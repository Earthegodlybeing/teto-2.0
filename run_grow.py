"""run_grow.py - one grow run, for the Jobs page (Grow Teto > "1. Grow: make a change") and VS Code's Run button.

    python run_grow.py [--by codex|diff] [--idea logs/idea.txt] [--diff logs/change.diff] [--slug words]
                       [--not-tested "..."] [--no-baseline] [--probe]

--by codex (the default): Codex writes the change from the idea (grow.py codex). --by diff: the diff you wrote goes
through the same gate (grow.py check). --probe only finds Codex and sends nothing. Never touches main. See grow.py.
"""
import argparse
import sys

import grow


def grow_argv(argv):
    """grow.py's arguments. The Jobs page sends every field; each grow.py command gets only the ones it knows."""
    parser = argparse.ArgumentParser(prog="run_grow.py", description="One grow run (see grow.py).")
    parser.add_argument("--by", choices=("codex", "diff"), default="codex", help="who writes the change")
    parser.add_argument("--diff", default="", help="the diff file (only with --by diff)")
    parser.add_argument("--probe", action="store_true", help="only check that Codex is found (only with --by codex)")
    known, rest = parser.parse_known_args(argv)
    if known.by == "codex":
        return ["codex", *rest, *(["--probe"] if known.probe else [])]
    if known.probe:
        print("(\"Only check that Codex is there\" is for Codex; it does nothing with a diff)")
    return ["check", *rest, *(["--diff", known.diff] if known.diff else [])]


if __name__ == "__main__":
    sys.exit(grow._main(grow_argv(sys.argv[1:])))
