"""test_make_ui_art.py - the tool that repaints Dawid's drawings in Teto's colours (tools/make_ui_art.py), on tiny
made-up pictures.

Run with:  python -m unittest -v
"""
import importlib.util
import tempfile
import unittest
from pathlib import Path

try:
    import numpy
    from PIL import Image
except ImportError:  # the tool needs both; the window does not
    numpy = Image = None

TOOL = Path(__file__).parent / "tools" / "make_ui_art.py"


def load():
    spec = importlib.util.spec_from_file_location("make_ui_art", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipIf(Image is None, "Pillow or numpy is not installed")
class RecolourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.art = load()

    def picture(self, *pixels):
        image = Image.new("RGBA", (len(pixels), 1))
        image.putdata(list(pixels))
        return image

    def test_his_colours_become_tetos_and_soft_edges_stay_soft(self):
        art = self.art
        half = tuple((g + k) // 2 for g, k in zip(art.GREEN, art.BLACK, strict=True))
        made = art.recolour(self.picture((*art.GREEN, 255), (*art.BLUE, 255), (*half, 255), (*art.GREEN, 0)), art.FACE)
        plate, iris, edge, clear = (tuple(int(v) for v in pixel) for pixel in numpy.asarray(made)[0])
        self.assertEqual(plate, (*art.PLATE, 255))
        self.assertEqual(iris, (*art.TETO, 255))
        for got, a, b in zip(edge[:3], art.PLATE, art.INK, strict=True):  # half plate, half ink
            self.assertAlmostEqual(got, (a + b) / 2, delta=2)
        self.assertEqual(clear[3], 0)  # see-through stays see-through

    def test_the_frames_screen_becomes_see_through_and_its_border_stays(self):
        art = self.art
        frame = self.picture((*art.NAVY[0], 255), (*art.NAVY[1], 255), (240, 0, 64, 255))
        made = [tuple(int(v) for v in pixel)
                for pixel in numpy.asarray(art.clear_screen(art.recolour(frame, art.FRAME), frame))[0]]
        self.assertEqual([pixel[3] for pixel in made], [0, 0, 255])
        self.assertEqual(made[2][:3], art.TETO)

    def test_it_makes_every_picture_the_window_loads(self):
        import gui_core

        art = self.art
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "src", Path(folder) / "out"
            source.mkdir()
            for name in ("open", "closed", "angry", "talk1", "talk2", "white"):
                Image.new("RGBA", (2048, 2048), (*art.GREEN, 255)).save(source / f"{name}.png")
            for name in art.FRAMES.values():
                Image.new("RGBA", (640, 640), (240, 0, 64, 255)).save(source / f"{name}.png")
            self.assertEqual(art.main([str(source), str(target)]), 0)
            made = {path.stem: Image.open(path).size for path in target.iterdir()}
        import gui_home

        for name in ("frame", *(f"frame_{glitch}" for glitch in set(gui_core.FRAME_GLITCH))):
            self.assertEqual(made.pop(name), gui_home.FRAME_SIZE, name)
        self.assertEqual(set(made), {f"face_{name}" for name in ("closed", "angry", "think", "open",
                                                                 *gui_core.FACE_TALK)})  # fmt: skip
        self.assertEqual(set(made.values()), {art.FACE_SIZE})

    def test_no_folder_prints_the_help(self):
        self.assertEqual(self.art.main([]), 2)

    def test_every_face_is_on_the_same_plate(self):  # Dawid: "make the faces have one color"
        art = self.art
        plates = {palette[0][1] for _, palette in art.FACES.values()}
        self.assertEqual(plates, {art.PLATE})


@unittest.skipIf(Image is None, "Pillow or numpy is not installed")
class CutOutTests(unittest.TestCase):
    """tools/cut_out.py: a flat background becomes see-through."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("cut_out", TOOL.with_name("cut_out.py"))
        cls.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.tool)

    def drawing(self, background, opening=0):
        """40 x 40: a black ring (rows and columns 10-29) around a patch of the background's own colour; `opening`
        pixels of the ring's top side are left out."""
        data = numpy.zeros((40, 40, 4), dtype=numpy.uint8)
        data[..., :3], data[..., 3] = background, 255
        data[10:30, 10:30, :3] = 0
        data[13:27, 13:27, :3] = background
        if opening:
            data[10:13, 20:20 + opening, :3] = background
        return Image.fromarray(data)

    def alpha(self, image, x, y):
        return image.getpixel((x, y))[3]

    def test_the_background_goes_and_what_the_outline_encloses_stays(self):
        made = self.tool.cut_out(self.drawing((255, 255, 255)))
        self.assertEqual(self.alpha(made, 2, 2), 0)
        self.assertEqual(self.alpha(made, 38, 38), 0)  # reached around the drawing, not from the bottom edge
        self.assertEqual(self.alpha(made, 20, 20), 255)  # the white inside the ring: her face
        self.assertEqual(made.getpixel((20, 20))[:3], (255, 255, 255))
        self.assertEqual(self.alpha(made, 11, 20), 255)  # the outline

    def test_a_small_opening_lets_the_cut_in_unless_gap_closes_it(self):
        leaky = self.drawing((60, 196, 236), opening=2)
        self.assertEqual(self.alpha(self.tool.cut_out(leaky), 20, 20), 0)
        self.assertEqual(self.alpha(self.tool.cut_out(leaky, gap=2), 20, 20), 255)
        self.assertEqual(self.alpha(self.tool.cut_out(leaky, gap=2), 2, 2), 0)

    def test_what_touches_only_the_bottom_edge_stays(self):
        picture = self.drawing((255, 255, 255))
        data = numpy.asarray(picture).copy()
        data[30:40, 10:30, :3] = 0  # legs down to the bottom edge ...
        data[33:40, 13:27, :3] = 255  # ... with white trousers
        made = self.tool.cut_out(Image.fromarray(data))
        self.assertEqual(self.alpha(made, 20, 38), 255)

    def test_no_flat_background_is_refused_and_a_cut_out_is_left_alone(self):
        data = numpy.zeros((40, 40, 4), dtype=numpy.uint8)
        data[..., 3] = 255
        data[:, 20:, :3] = 255  # the two top corners differ
        with self.assertRaises(self.tool.NoFlatBackground):
            self.tool.cut_out(Image.fromarray(data))
        clear = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
        self.assertEqual(self.tool.cut_out(clear).tobytes(), clear.tobytes())

    def test_the_command_writes_a_copy_and_keeps_the_original(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "playful.png"
            self.drawing((60, 196, 236)).save(path)
            before = path.read_bytes()
            self.assertEqual(self.tool.main([str(path)]), 0)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(Image.open(Path(folder) / "playful_cut.png").getpixel((1, 1))[3], 0)
            self.assertEqual(self.tool.main(["--gap", "x", str(path)]), 2)
            self.assertEqual(self.tool.main([str(Path(folder) / "missing.png")]), 1)


if __name__ == "__main__":
    unittest.main()
