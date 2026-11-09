"""make_ui_art.py - turn Dawid's own drawings into the pictures the window uses (assets/ui/).

Dawid 2026-11-09 drew a card frame and a face (a plate with eyes, six expressions) in neon green and blue, and asked
for them in Teto's colours: "teto red/pink + whites". This repaints them and saves small files:

    python tools/make_ui_art.py <folder with his originals> [assets/ui]

Originals (kept by Dawid in data/theme/art_src/, not in git): frame.png and glitch1-4.png (the same frame, glitching:
his animation), open.png, closed.png, angry.png, talk1.png, talk2.png, white.png. Made: frame.png and
frame_glitch1-4.png (the border only, its screen see-through) and face_open, face_closed, face_angry, face_talk1,
face_talk2, face_think: all on the same white plate ("make the faces have one color") and all the same size, so
the window can swap them like film frames.

How: his art is flat colours, so every pixel is read as a mix of two of his colours (soft edges stay soft) and
painted again with the same mix of the new ones. Needs Pillow and numpy.
"""
import itertools
import sys
from pathlib import Path

import numpy as np
from PIL import Image

GREEN, BLACK, BLUE, WHITE, PURPLE = (0, 255, 110), (0, 0, 0), (0, 122, 255), (255, 255, 255), (170, 0, 255)
INK, TETO, PINK, PLATE = (30, 16, 24), (238, 58, 95), (255, 95, 162), (255, 244, 248)
FACE = [(GREEN, PLATE), (BLACK, INK), (BLUE, TETO), (WHITE, (255, 255, 255)), (PURPLE, PINK)]  # white plate, red eyes
FACE_WHITE = [(WHITE, PLATE), (BLACK, INK), (BLUE, TETO), (PURPLE, PINK)]  # his white one: the plate is white already
FACES = {  # made file: (his file, colours)
    "face_open": ("open", FACE), "face_closed": ("closed", FACE), "face_talk1": ("talk1", FACE),
    "face_talk2": ("talk2", FACE), "face_think": ("white", FACE_WHITE), "face_angry": ("angry", FACE),
}  # fmt: skip
FACE_BOX = (82, 499, 1975, 2013)  # the plate and the widest mouth, in his 2048 px pictures
FACE_SIZE = (720, 576)
FRAME_BOX = (96, 0, 548, 624)  # the frame, its shards, sparkles and widest glitch, in his 640 px pictures
FRAMES = {"frame": "frame", "frame_glitch1": "glitch1", "frame_glitch2": "glitch2", "frame_glitch3": "glitch3",
          "frame_glitch4": "glitch4"}  # made file: his file
NAVY = ((0, 0, 16), (0, 20, 52))  # the frame's screen, top to bottom
FRAME = [((240, 0, 64), TETO), ((8, 232, 110), PLATE), ((248, 8, 248), PINK), ((0, 8, 248), (160, 40, 96)),
         (NAVY[0], (20, 10, 16)), (NAVY[1], (34, 16, 26))]  # fmt: skip


def recolour(image, palette):
    """image: RGBA. palette: [(his colour, new colour), ...]. A new RGBA image with the same see-through parts."""
    data = np.asarray(image.convert("RGBA")).astype(np.float32)
    rgb, alpha = data[..., :3], data[..., 3:]
    old = np.array([pair[0] for pair in palette], dtype=np.float32)
    new = np.array([pair[1] for pair in palette], dtype=np.float32)
    best = np.full(rgb.shape[:2], np.inf, dtype=np.float32)
    out = np.zeros_like(rgb)
    for i, j in itertools.combinations(range(len(palette)), 2):
        span = old[j] - old[i]
        share = np.clip(((rgb - old[i]) @ span) / float(span @ span), 0.0, 1.0)
        miss = np.sum((rgb - (old[i] + share[..., None] * span)) ** 2, axis=-1)
        better = miss < best
        best[better] = miss[better]
        out[better] = (new[i] + share[..., None] * (new[j] - new[i]))[better]
    return Image.fromarray(np.concatenate([np.clip(out, 0, 255), alpha], axis=-1).astype(np.uint8))


def clear_screen(image, original):
    """Make the frame's dark screen see-through (the window paints her picture there, under the border)."""
    data = np.asarray(original.convert("RGBA")).astype(np.float32)[..., :3]
    start, span = np.array(NAVY[0], dtype=np.float32), np.array(NAVY[1], dtype=np.float32) - NAVY[0]
    share = np.clip(((data - start) @ span) / float(span @ span), 0.0, 1.0)
    miss = np.sqrt(np.sum((data - (start + share[..., None] * span)) ** 2, axis=-1))
    out = np.asarray(image).copy()
    out[miss < 14, 3] = 0
    return Image.fromarray(out)


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    source = Path(argv[0])
    target = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent / "assets" / "ui"
    target.mkdir(parents=True, exist_ok=True)
    for name, (his, palette) in FACES.items():
        picture = Image.open(source / f"{his}.png").convert("RGBA").crop(FACE_BOX)
        picture = picture.resize((FACE_SIZE[0] * 2, FACE_SIZE[1] * 2), Image.Resampling.LANCZOS)
        recolour(picture, palette).resize(FACE_SIZE, Image.Resampling.LANCZOS).save(target / f"{name}.png",
                                                                                   optimize=True)
    for name, his in FRAMES.items():
        frame = Image.open(source / f"{his}.png").convert("RGBA")
        clear_screen(recolour(frame, FRAME), frame).crop(FRAME_BOX).save(target / f"{name}.png", optimize=True)
    print(f"made {len(FACES) + len(FRAMES)} pictures in {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
