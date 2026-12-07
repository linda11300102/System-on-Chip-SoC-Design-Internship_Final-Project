"""v3.7.17: the user's 西洋參 training photos (display box) where the v3.7.15 pale-body rule went wrong:
#160933 two slices side by side were one box; #162111 a slice lying half out of the view was only its
dark tip; #173421 one slice was cut into two boxes. The pale body now joins pieces only when the joined
body is ellipse-like, and a dark tip gets its body when the body itself is bright.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3717.py
"""
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from ego import bbox, model  # noqa: E402


def shape(k):
    img = model.load_image(os.path.join(ROOT, "tests", "data", "v3717_%s_americanginseng.jpg" % k))
    return model.analyze(model.prepare(model.light_fix(img)[0]))["shape"]


def test_two_slices_side_by_side_are_two():
    sh = shape("160933")
    assert sh["pieces"] == 2, sh["boxes"]                        # v3.7.15/16: 1 box (22,50,95,89)


def test_slice_half_out_of_the_view_is_boxed_whole():
    sh = shape("162111")
    assert sh["pieces"] == 2, sh["boxes"]
    top = min(sh["boxes"], key=lambda b: b[1])
    assert top[0] <= 6 and top[1] <= 16 and top[2] >= 34, top    # v3.7.16: only the tip (24,26,37,39)


def test_one_slice_cut_in_two_is_one():
    sh = shape("173421")
    assert sh["pieces"] == 2, sh["boxes"]                        # v3.7.16: 3 (the left slice cut in two)
    left = min(sh["boxes"], key=lambda b: b[0])
    assert left[0] <= 8 and left[2] >= 50, left


def test_broken_slice_at_the_corner_is_one_whole_box():
    """#170628 (v3.7.18): a slice whose outline is broken into many bits was 2 small boxes; the second try
    with the warm pale colour makes the body ellipse-like (0.87 -> 0.98)"""
    sh = shape("170628")
    assert sh["pieces"] == 1, sh["boxes"]                        # v3.7.17: (16,20,25,29) + (30,32,43,37)
    x0, y0, x1, y1 = sh["boxes"][0]
    assert x0 <= 12 and y0 <= 8 and x1 >= 43 and y1 >= 36, sh["boxes"]


def test_ellipse_fill():
    yy, xx = np.mgrid[0:128, 0:128]
    one = (((xx - 64) / 30.0) ** 2 + ((yy - 64) / 10.0) ** 2) <= 1
    assert bbox._ellipse_fill(one) > 0.97
    two = ((((xx - 40) / 20.0) ** 2 + ((yy - 50) / 8.0) ** 2) <= 1) | ((((xx - 80) / 20.0) ** 2 + ((yy - 70) / 8.0) ** 2) <= 1)
    assert bbox._ellipse_fill(two) < bbox.PALE_ELL
