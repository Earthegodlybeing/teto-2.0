"""run_grow.py - one grow run, for the Jobs page (Grow Teto > "1. Grow: make a change") and VS Code's Run button.

    python run_grow.py [--by auto|codex|antigravity|diff] [--idea logs/idea.txt] [--diff logs/change.diff] [--slug words]
                       [--not-tested "..."] [--no-baseline] [--probe]

--by auto (the default): Codex first; if Codex is missing or fails, Antigravity (grow.py auto). --by codex / --by
antigravity: only that one (Antigravity answers with a diff, text only). --by diff: the diff you wrote goes through the
same gate (grow.py check). --probe only finds the programs and sends nothing. --no-review: no automatic Claude review
(it happens only with ANTHROPIC_API_KEY set). Never touches main, never merges. See grow.py.
"""
import argparse
import sys

import grow


def grow_argv(argv):
    """grow.py's arguments. The Jobs page sends every field; each grow.py command gets only the ones it knows."""
    parser = argparse.ArgumentParser(prog="run_grow.py", description="One grow run (see grow.py).")
    parser.add_argument("--by", choices=("auto", "codex", "antigravity", "diff"), default="auto",
                        help="who writes the change")
    parser.add_argument("--diff", default="", help="the diff file (only with --by diff)")
    parser.add_argument("--probe", action="store_true", help="only check that the program is found (not with --by diff)")
    known, rest = parser.parse_known_args(argv)
    if known.by != "diff":
        return [known.by, *rest, *(["--probe"] if known.probe else [])]
    if known.probe:
        print("(\"Only check that it is there\" is for Codex or Antigravity; it does nothing with a diff)")
    return ["check", *rest, *(["--diff", known.diff] if known.diff else [])]


if __name__ == "__main__":
    sys.exit(grow._main(grow_argv(sys.argv[1:])))
