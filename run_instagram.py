"""run_instagram.py - Teto in Instagram DMs, for VS Code's Run button. Read instagram_chat.py first.

Needs: instagram.com logged in in the Teto browser, the chat to answer open (instagram.com/direct/t/...) and in front.
Teto answers NEW messages by itself and signs them " - by teto" (limits: see whatsapp_chat.py).
Options: --ask (show every draft and wait for y/n), --once, --minutes N, --no-signature, --no-intro.
"""
import sys

import instagram_chat
import run_wiki_live

if __name__ == "__main__":
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(instagram_chat._main(sys.argv[1:]))
