"""run_whatsapp_group.py - Teto in a WhatsApp group (answers only when called), for VS Code's Run button.
Read whatsapp_group.py first.

Needs: web.whatsapp.com logged in in the Teto browser, the group open and in front.
Options: --ask (show every draft and wait for y/n), --once, --minutes N, --no-signature, --no-intro.
"""
import sys

import run_wiki_live
import settings
import whatsapp_group

if __name__ == "__main__":
    for note in settings.Store().use_saved():  # the window's Settings page (memory notes after the run, ...)
        print(f"(settings: {note})")
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(whatsapp_group._main(sys.argv[1:]))
