"""run_chat.py - Teto answers in the chat app that is open in the Teto browser, for the Jobs page ("Chat in an app")
and VS Code's Run button.

    python run_chat.py [--app whatsapp|instagram|messenger|discord] [the app's own options]

--app picks the app (default whatsapp); every other option goes to that app's own script (run_whatsapp.py,
run_instagram.py, run_messenger.py, run_discord.py: read their files first). --kind is Discord's only: it is dropped
for the other apps. The app's own safety rules stay in charge.
"""
import sys

APPS = ("whatsapp", "instagram", "messenger", "discord")


def split(argv):
    """(app, the app's own arguments) from the command line. ValueError for an unknown app."""
    argv, app = list(argv), "whatsapp"
    if "--app" in argv:
        at = argv.index("--app")
        app = argv[at + 1] if at + 1 < len(argv) else ""
        del argv[at:at + 2]
    if app not in APPS:
        raise ValueError(f"unknown app: {app!r} (use {', '.join(APPS)})")
    if app != "discord" and "--kind" in argv:
        at = argv.index("--kind")
        del argv[at:at + 2]
        print("(--kind is for Discord only: left out)")
    return app, argv


def main(argv):
    try:
        app, rest = split(argv)
    except ValueError as exc:
        print(f"[error] {exc}")
        return 2
    import run_wiki_live
    import settings

    module = __import__(f"{app}_chat")
    for note in settings.Store().use_saved():  # the window's Settings page (memory notes after the run, ...)
        print(f"(settings: {note})")
    if not run_wiki_live.ensure_teto_browser():
        return 1
    return module._main(rest)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
