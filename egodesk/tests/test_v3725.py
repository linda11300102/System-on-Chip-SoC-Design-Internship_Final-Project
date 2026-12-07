"""v3.7.25: a photo of empty paper (其他, no herb) had a box: a thin grey strip along the top edge of
the 辨識範圍 - the shadow of the box's edge or of a hand just outside the view (user's screenshot,
2026-12-05; the user's own photos tests/data/v3725_*). A strip along the view's edge that is thin,
grey (colour <= model.EDGE_STRIP_C) and long (>= model.EDGE_STRIP_LEN) is not a herb. A herb cut by
the edge (a bud just inside it) is short or colourful and stays: of the 650-photo set and the user's
1605 photos only these two empty photos change.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3725.py
"""
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from ego import model  # noqa: E402

HERE = os.path.join(ROOT, "tests", "data")


def look_file(name):
    img = model.load_image(os.path.join(HERE, name))
    fixed, _ = model.light_fix(img)
    return model.analyze(model.prepare(fixed))


def look_view(a):
    return model.analyze(Image.fromarray(a))


def paper():
    a = np.zeros((128, 128, 3), np.uint8)
    a[:] = (225, 225, 222)
    return a


def test_shadow_strip_on_empty_paper_is_no_herb():
    for name in ("v3725_shadow_strip_a.jpg", "v3725_shadow_strip_b.jpg"):
        an = look_file(name)
        assert an["bbox"] is None, (name, an["shape"]["boxes"])                 # v3.7.24: one thin box


def test_long_grey_strip_at_the_edge_goes():
    a = paper()
    a[0:4, 20:80] = (130, 127, 124)                                         # grey, 4 x 60 at the top
    assert look_view(a)["bbox"] is None


def test_short_or_colourful_piece_at_the_edge_stays():
    a = paper()
    a[50:70, 0:4] = (130, 127, 124)                                         # grey but short (20 px)
    assert look_view(a)["bbox"] is not None
    a = paper()
    a[0:4, 20:80] = (130, 70, 90)                                          # long but colourful
    assert look_view(a)["bbox"] is not None


def test_strip_away_from_the_edge_stays():
    a = paper()
    a[40:44, 20:80] = (130, 127, 124)
    assert look_view(a)["bbox"] is not None


def test_without_the_rule_the_strip_is_a_herb():
    old = model.EDGE_STRIP_C
    try:
        model.EDGE_STRIP_C = 0
        a = paper()
        a[0:4, 20:80] = (130, 127, 124)
        assert look_view(a)["bbox"] is not None
        assert look_file("v3725_shadow_strip_a.jpg")["bbox"] is not None
    finally:
        model.EDGE_STRIP_C = old


def test_feature_cache_is_rebuilt():
    assert model.SEG_VER >= 12
