"""run_discord.py - Teto in Discord, for VS Code's Run button. Read discord_chat.py first.

Needs: discord.com logged in in the Teto browser (you log in yourself), the chat to answer open and in front: a direct
message (answers every new message), or a group DM / server channel (answers only messages that ping you).
Options: --ask, --once, --minutes N, --hours N, --style miku|ese-ai|neru, --kind group|direct|auto, --no-signature, --no-intro.
"""
import sys

import discord_chat
import run_wiki_live
import settings

if __name__ == "__main__":
    for note in settings.Store().use_saved():  # the window's Settings page (memory notes after the run, ...)
        print(f"(settings: {note})")
    if not run_wiki_live.ensure_teto_browser():
        sys.exit(1)
    sys.exit(discord_chat._main(sys.argv[1:]))
