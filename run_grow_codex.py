"""run_grow_codex.py - let Codex write one change, for VS Code's Run button and the Jobs page. See grow.py.

    python run_grow_codex.py --probe                              (only finds Codex and prints its version)
    python run_grow_codex.py [--idea logs/idea.txt] [--slug words] [--not-tested "..."] [--no-baseline]

Codex works in a separate folder on a new local branch; the same gate as `grow.py check` decides. Never touches main.
"""
import sys

import grow

if __name__ == "__main__":
    sys.exit(grow._main(["codex", *sys.argv[1:]]))
