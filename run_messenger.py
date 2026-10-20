"""run_messenger.py - Teto in Facebook Messenger, for VS Code's Run button. Read messenger_chat.py first.

Needs: facebook.com logged in in the Teto browser, the conversation to answer open (facebook.com/messages/t/...) and
in front. Teto answers NEW messages by itself and signs them " - by teto" (limits: see whatsapp_chat.py).
Options: --ask (show every draft and wait for y/n), --once, --minutes N, --no-signature, --no-intro.
"""
import sys

import messenger_chat
import run_wiki_live
import settings

if __name__ == "__main__":
    for note in settings.Store().use_saved():  # the window's Settings page (memory notes after the run, ...)
        print(f"(settings: {note})")
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(messenger_chat._main(sys.argv[1:]))
