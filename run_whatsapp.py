"""run_whatsapp.py - Teto in WhatsApp Web, for VS Code's Run button. Read whatsapp_chat.py first.

Needs: web.whatsapp.com open and logged in (QR code) in the Teto browser, the chat to answer open and in front.
Teto answers NEW messages by itself and signs them " - by teto" (limits: see whatsapp_chat.py).
Options: --ask (show every draft and wait for y/n), --once, --minutes N, --no-signature.
"""
import sys

import run_wiki_live
import settings
import whatsapp_chat

if __name__ == "__main__":
    for note in settings.Store().use_saved():  # the window's Settings page (memory notes after the run, ...)
        print(f"(settings: {note})")
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(whatsapp_chat._main(sys.argv[1:]))
