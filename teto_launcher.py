"""teto_launcher.py - starts the Teto window from a double-click (teto.pyw, and the "Teto 2.0" shortcuts that
tools/make_teto_shortcut.py makes; Dawid 2026-10-23: "make an app icon in her file to start it instantly").

pythonw.exe has no console, so what the window prints goes to logs/teto_window.log (started over once it passes
1 MB); a start that fails shows a message box that names that log. From a console (python teto.pyw) nothing is
redirected. Arguments are passed on: "teto.pyw --live" opens in Live. The process gets its own taskbar identity
(APP_ID), so Windows shows Teto's icon and groups her window with the pinned shortcut instead of with pythonw.exe.
"""
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / "logs" / "teto_window.log"
MAX_LOG = 1_000_000  # bytes; a bigger log is started over at the next start
APP_ID = "Dawid.Teto2"  # the same id is written into the shortcuts


def open_log(path=None, limit=MAX_LOG):
    """The log for a start without a console: appended to, started over when it has grown past `limit`."""
    path = Path(path or LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "w" if path.exists() and path.stat().st_size > limit else "a"
    return path.open(mode, encoding="utf-8", errors="replace", buffering=1)


def set_app_id(app_id=APP_ID):
    """Give this process its own taskbar identity. False off Windows or when Windows refuses."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id) == 0
    except (AttributeError, OSError):
        return False


def _message_box(text, title="Teto 2.0"):
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)  # MB_ICONERROR
    except (AttributeError, OSError):
        pass


def main(argv, *, start=None, quiet=None, alert=None):
    """Start the window (gui._main) from the project folder. Returns its exit code. alert(text) tells a person
    that it failed (a Windows message box; tests pass their own, so no box ever blocks a test run)."""
    alert = alert or _message_box
    os.chdir(HERE)
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    quiet = sys.stdout is None if quiet is None else quiet  # pythonw: no console to print to
    log = None
    if quiet:
        log = open_log()
        sys.stdout = sys.stderr = log
        print(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} Teto starts {' '.join(argv)}".rstrip())
    set_app_id()
    try:
        if start is None:
            import gui

            start = gui._main
        return start(list(argv))
    except Exception:  # noqa: BLE001 - nobody sees a console here: say it once, plainly
        traceback.print_exc()
        if quiet:
            alert(f"Teto could not start. What went wrong is in:\n{LOG}")
        return 1
    finally:
        if log is not None:
            log.flush()


# -- the app icon and the shortcuts (tools/make_teto_shortcut.py) -------------------------------------------------
ICON = HERE / "data" / "theme" / "teto.ico"  # git-ignored like her pictures (they are Dawid's fan art)
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
LINK_NAME = "Teto 2.0.lnk"


def icon_source(folder=None):
    """The picture the icon is made from: data/theme/icon.*, else idle.*, else any picture there, else None."""
    import gui_core

    images = gui_core.theme_images(folder or HERE / "data" / "theme")
    return images.get("icon") or images.get("idle") or next(iter(images.values()), None)


def _square(image):
    """A square around what is drawn: a cut-out sticker is cropped to its visible part, a photo to its middle."""
    from PIL import Image

    box = _main_part(image.getchannel("A")) if "A" in image.getbands() else None
    if box:
        image = image.crop(box)
    side = max(image.size)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    return canvas


def _main_part(alpha, grid=96):
    """The box of the BIGGEST drawn piece of a sticker (the character), so loose bits around it (little floating
    hearts) do not make her small in a 16-pixel icon. None for a picture without see-through parts."""
    small = alpha.resize((grid, grid))
    solid = {(x, y) for y in range(grid) for x in range(grid) if small.getpixel((x, y)) > 40}
    if not solid or len(solid) == grid * grid:
        return alpha.getbbox()
    best, seen = [], set()
    for start in solid:
        if start in seen:
            continue
        piece, todo = [], [start]
        seen.add(start)
        while todo:
            x, y = todo.pop()
            piece.append((x, y))
            for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if near in solid and near not in seen:
                    seen.add(near)
                    todo.append(near)
        if len(piece) > len(best):
            best = piece
    sx, sy = alpha.width / grid, alpha.height / grid
    xs, ys = [x for x, _ in best], [y for _, y in best]
    return (int(min(xs) * sx), int(min(ys) * sy), min(alpha.width, int((max(xs) + 1) * sx)),
            min(alpha.height, int((max(ys) + 1) * sy)))  # fmt: skip


def _heart(side=256):
    """The fallback icon when there is no picture: a pink heart (drawn here, nobody's artwork)."""
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    r = side * 0.24
    draw.ellipse((side * 0.14, side * 0.16, side * 0.14 + 2 * r, side * 0.16 + 2 * r), fill=(238, 58, 95, 255))
    draw.ellipse((side * 0.86 - 2 * r, side * 0.16, side * 0.86, side * 0.16 + 2 * r), fill=(238, 58, 95, 255))
    draw.polygon([(side * 0.16, side * 0.45), (side * 0.84, side * 0.45), (side * 0.5, side * 0.88)], fill=(238, 58, 95, 255))
    return image


def make_icon(source=None, target=ICON):
    """Write the .ico (all the sizes Windows asks for). Returns the path."""
    from PIL import Image

    image = _square(Image.open(source).convert("RGBA")) if source else _heart()
    image = image.resize((256, 256), Image.Resampling.LANCZOS)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, format="ICO", sizes=[(s, s) for s in ICON_SIZES])
    return target


def pythonw(root=HERE):
    """pythonw.exe of the project's .venv (no console window), else the one next to this Python."""
    venv = Path(root) / ".venv" / "Scripts" / "pythonw.exe"
    if venv.exists():
        return venv
    here = Path(sys.executable)
    return here.with_name("pythonw.exe") if here.with_name("pythonw.exe").exists() else here


_LINK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$places = @($env:TETO_HERE)
if ($env:TETO_DESKTOP -eq '1') { $places += [Environment]::GetFolderPath('Desktop') }
if ($env:TETO_START -eq '1') { $places += [Environment]::GetFolderPath('Programs') }
foreach ($place in $places) {
    $link = Join-Path $place $env:TETO_NAME
    $s = $shell.CreateShortcut($link)
    $s.TargetPath = $env:TETO_TARGET
    $s.Arguments = $env:TETO_ARGS
    $s.WorkingDirectory = $env:TETO_DIR
    $s.IconLocation = "$($env:TETO_ICON),0"
    $s.Description = 'Teto 2.0 - your local AI (opens the Teto window)'
    $s.Save()
    Write-Output "created: $link"
}
"""


def shortcut_env(*, live=False, desktop=True, start_menu=True, root=HERE, icon=ICON):
    """What the PowerShell script needs (passed as environment variables: no quoting trouble with spaces)."""
    script = Path(root) / "teto.pyw"
    return {
        "TETO_HERE": str(root), "TETO_NAME": LINK_NAME.replace(".lnk", " (Live).lnk") if live else LINK_NAME,
        "TETO_TARGET": str(pythonw(root)), "TETO_ARGS": f'"{script}"' + (" --live" if live else ""),
        "TETO_DIR": str(root), "TETO_ICON": str(icon), "TETO_DESKTOP": "1" if desktop else "0",
        "TETO_START": "1" if start_menu else "0",
    }  # fmt: skip


def make_shortcuts(env, *, run=None):
    """Create the shortcuts. Returns the paths made. RuntimeError when PowerShell fails."""
    import subprocess

    run = run or subprocess.run
    done = run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _LINK_SCRIPT],
               env={**os.environ, **env}, capture_output=True, text=True, timeout=60)  # fmt: skip
    made = [line.split("created: ", 1)[1].strip() for line in (done.stdout or "").splitlines() if "created: " in line]
    if done.returncode != 0 or not made:
        raise RuntimeError((done.stderr or done.stdout or f"PowerShell ended with code {done.returncode}").strip()[-400:])
    return made


def stamp_app_id(link, app_id=APP_ID):
    """Write the taskbar identity into a shortcut, so the pinned shortcut and the running window are ONE button.
    Needs pywin32 (pywinauto brings it). False when it cannot."""
    try:
        from win32com.propsys import propsys, pscon
        from win32com.shell import shellcon
    except ImportError:
        return False
    try:
        store = propsys.SHGetPropertyStoreFromParsingName(str(link), None, shellcon.GPS_READWRITE,
                                                          propsys.IID_IPropertyStore)  # fmt: skip
        store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(app_id))
        store.Commit()
    except Exception:  # noqa: BLE001 - a nicer taskbar is not worth a failed set-up
        return False
    return True
