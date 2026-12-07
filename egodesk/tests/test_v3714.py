"""v3.7.14: in an over-bright picture (the display box: the paper at 255) a pale 西洋參 slice or rose bud
is only partly colourful enough to be foreground, so its foreground falls apart into patches and one
slice was counted as 2-3 herbs (#247: one slice = 西洋參 x3). Patches whose gap is the herb's own pale
colour stay one herb; herbs with paper between them are still told apart.

The views in tests/data are prepared 128x128 views (light-corrected, centre square) of photos of the
650-photo set made 1.35 times brighter and a little bluish, like the display box.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3714.py
"""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ego import bbox, model  # noqa: E402

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def pieces(name):
    a = np.asarray(Image.open(os.path.join(HERE, name)).convert("RGB"))
    return bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)["pieces"]


def test_pale_slice_in_a_bright_picture_is_one_herb():
    assert pieces("v3714_americanginseng_bright_1.png") == 1      # v3.7.13: 3
    assert pieces("v3714_americanginseng_bright_2.png") == 2      # two slices; v3.7.13: 4
    assert pieces("v3714_chinarose_bright_1.png") == 1            # one bud; v3.7.13: 3


def test_two_slices_close_together_are_still_two():
    """the paper between two slices lying 1-2 px apart is not colourful: they stay apart (v3.7.4)"""
    assert pieces("v3714_americanginseng_bright_2close.png") == 2
    assert pieces("v3714_americanginseng_bright_2close_b.png") == 2


def test_coloured_gap_joins_and_paper_gap_does_not():
    """two yellow patches: with the slice's pale yellow between them they are one slice, with paper
    between them two slices"""
    def view(body):
        a = np.zeros((128, 128, 3), np.uint8)
        a[:] = (200, 200, 200)
        a[46:74, 26:95] = body                      # the slice's pale body (not foreground) or paper
        a[50:70, 30:60] = (200, 185, 140)          # colourful patch (chroma 60)
        a[50:70, 61:91] = (200, 185, 140)          # 1 px apart: one piece on the 64x64 grid
        return bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)["pieces"]
    assert view((200, 190, 170)) == 1               # pale yellow, chroma 30: the same slice
    assert view((200, 200, 198)) == 2               # paper: two herbs (v3.7.4)


def test_feature_cache_is_rebuilt():
    assert model.SEG_VER >= 3            # 4 since v3.7.15
