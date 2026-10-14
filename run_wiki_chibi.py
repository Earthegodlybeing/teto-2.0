"""run_wiki_chibi.py - the live Wikipedia test on "chibi-miku" (Qwen3-VL 8B, UD-Q4_K_XL), for VS Code's Run button.

The same 12 questions, screen plus baseline, as run_wiki_miku.py, but on the smaller quant, so the two can be
compared on score and seconds per call. The model must already be loaded in LM Studio with the identifier
"chibi-miku" (an exact id, so it never matches the "miku" alias by accident).
Other arguments replace the defaults:  python run_wiki_chibi.py --live --model chibi-miku --only 1,4
"""
import sys

import run_wiki_live
import wiki_eval

DEFAULT = ["--live", "--baseline", "--model", "chibi-miku"]

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(wiki_eval._main(sys.argv[1:] or DEFAULT))
