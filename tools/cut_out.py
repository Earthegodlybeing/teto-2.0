"""cut_out.py - remove the flat background of a picture, so it becomes a cut-out (a "sticker") for data/theme/.

Dawid 2026-11-09: "remove the background of the teto images". The window shows a picture with see-through corners
floating on the Home card instead of in a box.

    python tools/cut_out.py picture.png [more.png ...]      -> picture_cut.png next to each (the original stays)
    python tools/cut_out.py --gap 6 picture.png             ... when a white face on a white background went too

How: the background is the colour of the two top corners. Everything of that colour that is connected to the top,
left or right edge is removed (not from the bottom edge: clothes often end there). So a white face inside black
outlines stays, on a white background too. Drawn outlines often have small openings, through which the face would
be removed as well: --gap N treats openings narrower than about 2 x N pixels as closed (try 4, then 6, 8...; the
default 0 is right for a coloured background). The pixels along the cut get a soft edge and lose the
background's tint. A picture without one flat background colour is refused. Needs Pillow and numpy.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

NEAR = 42.0  # how far from the background colour still counts as background (0-441)
SOFT = 110.0  # along the cut: this far from the background colour is fully solid
CORNER = 6  # pixels of each top corner that say what the background is


class NoFlatBackground(ValueError):
    """The two top corners are not one flat colour."""


def background(rgb):
    """The picture's background colour (the top corners), or NoFlatBackground."""
    corners = np.concatenate([rgb[:CORNER, :CORNER].reshape(-1, 3), rgb[:CORNER, -CORNER:].reshape(-1, 3)])
    colour = np.median(corners, axis=0)
    if np.sqrt(((corners - colour) ** 2).sum(axis=1)).max() > NEAR:
        raise NoFlatBackground("the top corners are not one flat colour")
    return colour


def _grow(mask):
    """The mask and its four neighbours."""
    out = mask.copy()
    out[1:] |= mask[:-1]
    out[:-1] |= mask[1:]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    return out


def cut_out(image, gap=0):
    """image -> RGBA with its background see-through. A picture that is see-through already comes back as it is.
    gap: openings in the outlines narrower than about twice this many pixels do not let the cut through."""
    image = image.convert("RGBA")
    data = np.asarray(image).astype(np.float32)
    if data[0, 0, 3] < 20 and data[0, -1, 3] < 20:
        return image
    rgb = data[..., :3]
    colour = background(rgb)
    distance = np.sqrt(((rgb - colour) ** 2).sum(axis=-1))
    near = distance < NEAR
    open_way = near
    for _ in range(gap):  # the drawing grows by `gap` pixels: narrow openings close
        open_way = ~_grow(~open_way)
    # Spread through the background from the top and the sides: a rim of "background" is laid along those three
    # edges (not the bottom), so one fill from the corner reaches every part that touches them.
    height, width = open_way.shape
    rim = np.ones((height + 1, width + 2), dtype=np.uint8)
    rim[1:, 1:-1] = open_way
    reached = Image.fromarray(rim * 255).copy()  # (a copy: the picture made from an array cannot be written to)
    ImageDraw.floodfill(reached, (0, 0), 128)
    removed = (np.asarray(reached) == 128)[1:, 1:-1]
    for _ in range(gap):  # ... and back up to the drawing itself
        removed = _grow(removed) & near
    edge = _grow(_grow(removed)) & ~removed
    alpha = np.where(removed, 0.0, 1.0)
    alpha[edge] = np.clip(distance[edge] / SOFT, 0.0, 1.0)
    solid = np.clip(alpha, 0.05, 1.0)[..., None]
    clean = np.where(edge[..., None], (rgb - (1.0 - solid) * colour) / solid, rgb)  # take the background's tint out
    out = np.concatenate([np.clip(clean, 0, 255), (alpha * data[..., 3])[..., None]], axis=-1)
    return Image.fromarray(out.astype(np.uint8))


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    gap = 0
    if argv[0] == "--gap":
        if len(argv) < 3 or not argv[1].isdigit():
            print(__doc__)
            return 2
        gap, argv = int(argv[1]), argv[2:]
    failed = 0
    for name in argv:
        path = Path(name)
        try:
            target = path.with_name(f"{path.stem}_cut.png")
            cut_out(Image.open(path), gap).save(target)
            print(f"{path.name} -> {target.name}")
        except (OSError, NoFlatBackground) as exc:
            failed += 1
            print(f"{path.name}: not done ({exc})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
