"""make_teto_shortcut.py - Teto's app icon and her "Teto 2.0" shortcuts (Dawid 2026-10-23: "make an app icon in her
file to start it instantly? and create a shortcut").

    python tools/make_teto_shortcut.py               icon + shortcuts in the project folder, on the Desktop and in
                                                     the Start menu (type "Teto" in Windows search)
    python tools/make_teto_shortcut.py --live        the same, named "Teto 2.0 (Live)", opening in Live
    python tools/make_teto_shortcut.py --no-desktop --no-start-menu   only the one in the project folder

The icon (data/theme/teto.ico, git-ignored) is made from data/theme/icon.png, else idle.png (your pictures), else a
plain pink heart. Run it again after you change the picture. The shortcuts start teto.pyw with the .venv's
pythonw.exe: no console window; problems go to logs/teto_window.log.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import teto_launcher


def main(argv):
    live = "--live" in argv
    source = teto_launcher.icon_source()
    icon = teto_launcher.make_icon(source)
    print(f"icon: {icon} (from {source.name if source else 'a plain heart: no picture in data/theme'})")
    env = teto_launcher.shortcut_env(live=live, desktop="--no-desktop" not in argv,
                                     start_menu="--no-start-menu" not in argv)  # fmt: skip
    try:
        made = teto_launcher.make_shortcuts(env)
    except (RuntimeError, OSError) as exc:
        print(f"[error] the shortcuts were not made: {exc}")
        return 1
    for link in made:
        stamped = teto_launcher.stamp_app_id(link)
        print(f"shortcut: {link}" + ("" if stamped else "  (taskbar id not written: pywin32 missing)"))
    print(f"starts: {env['TETO_TARGET']} {env['TETO_ARGS']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
