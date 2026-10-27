"""run_grow_check.py - the grow gate for one diff, for VS Code's Run button and the Jobs page. See grow.py.

    python run_grow_check.py [--diff logs/change.diff] [--idea logs/idea.txt] [--slug words] [--not-tested "..."]

Makes a local branch in a separate folder, never touches main, never pushes.
"""
import sys

import grow

if __name__ == "__main__":
    sys.exit(grow._main(["check", *sys.argv[1:]]))
