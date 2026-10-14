"""run_deepseek_probe.py - is DeepSeek logged in in the Teto browser? For VS Code's Run button. See deepseek_probe.py."""
import sys

import deepseek_probe
import run_wiki_live

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(deepseek_probe._main(sys.argv[1:]))
