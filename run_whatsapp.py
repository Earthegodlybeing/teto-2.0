"""run_whatsapp.py - Teto in WhatsApp Web, for VS Code's Run button. Read whatsapp_chat.py first.

Needs: web.whatsapp.com open and logged in (QR code) in the Teto browser, the chat to answer open and in front.
You approve every message in the terminal. Options: --once, --minutes N, --no-prefix.
"""
import sys

import run_wiki_live
import whatsapp_chat

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(whatsapp_chat._main(sys.argv[1:]))
