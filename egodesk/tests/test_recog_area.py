"""v3.6.2: the recognizer only looks at the centre square (model.CENTER); the touch screen and the
web page draw that square so a herb is not put outside it.

    EGO_FAKE=1 python3 -m pytest -q tests/test_recog_area.py
"""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ego import camview, model  # noqa: E402

RED = camview.AREA_COLOUR


class FakeFB:
    def __init__(self):
        self.img = None

    def blit(self, img, x, y):
        self.img = img.copy()


class FakeUI:
    def __init__(self):
        self.fb = FakeFB()


def test_prepare_uses_the_square_that_is_drawn():
    """prepare() (what the recognizer sees) = prepare_rect() (what is drawn) for camera sizes"""
    for size in ((320, 240), (640, 480), (1280, 720), (240, 320)):
        w, h = size
        a = np.zeros((h, w, 3), np.uint8)
        l, t, s = model.prepare_rect(size)
        assert s == int(min(w, h) * model.CENTER)
        a[t:t + s, l:l + s] = 255                         # white exactly inside the square, black outside
        p = np.asarray(model.prepare(Image.fromarray(a)))
        assert p.min() >= 250, size                       # the recognizer sees nothing outside the square


def test_touch_screen_preview_draws_the_square():
    ui = FakeUI()
    v = camview.CamView(ui)
    v.img = Image.new("RGB", (320, 240), (240, 240, 240))
    v.show()
    out = ui.fb.img
    l, t, s = model.prepare_rect(out.size)
    assert (l, t, s) == (58, 18, 204)
    for x, y in ((l, t + 100), (l + s - 1, t + 100), (l + 100, t), (l + 100, t + s - 1)):
        assert out.getpixel((x, y)) == RED, (x, y)
    assert out.getpixel((l + 100, t + 100)) == (240, 240, 240)      # inside untouched
    assert out.getpixel((10, 120)) == (240, 240, 240)               # outside untouched
    assert v.img.getpixel((l, t + 100)) == (240, 240, 240)          # the camera frame itself is not changed


def test_overlay_still_drawn_on_top():
    ui = FakeUI()
    v = camview.CamView(ui)
    v.img = Image.new("RGB", (320, 240), (240, 240, 240))
    v.show(lambda d, img: d.rectangle([100, 100, 110, 110], fill=(0, 0, 255)))
    assert ui.fb.img.getpixel((105, 105)) == (0, 0, 255)
    assert ui.fb.img.getpixel((58, 120)) == RED
