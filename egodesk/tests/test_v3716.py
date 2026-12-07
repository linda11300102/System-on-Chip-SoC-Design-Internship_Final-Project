"""v3.7.16: three 西洋參 photos taken in the display box were「找不到藥材」(問題資料: 像 找不到藥材,
自身 0%): the slice is a thin yellowish outline round a middle as white as the paper, too pale even for
the foreground rule (colour >= 40 or darker than 160). When nothing is found, analyze looks once more
with warm pale pixels too (red - blue >= bbox.WARM_C), which the paper never has.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3716.py
"""
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from ego import bbox, model  # noqa: E402

HERE = os.path.join(ROOT, "tests", "data")


def look(name):
    return model.analyze(model.prepare(model.light_fix(model.load_image(os.path.join(HERE, name)))[0]))


def test_the_three_pale_slices_are_found_whole():
    for k, near in (("170633", (20, 58, 61, 91)), ("170638", (0, 80, 43, 113)), ("170648", (40, 42, 73, 83))):
        an = look("v3716_%s_americanginseng_pale.jpg" % k)
        assert an["bbox"] is not None and an.get("warm"), k
        assert an["shape"]["pieces"] == 1, (k, an["shape"]["boxes"])
        b = an["shape"]["boxes"][0]
        assert all(abs(x - y) <= 4 for x, y in zip(b, near)), (k, b)
        assert (b[2] - b[0] + 1) >= 30 and (b[3] - b[1] + 1) >= 30, (k, b)    # the whole slice


def test_what_the_first_look_finds_is_unchanged():
    an = look("v3715_004904_americanginseng.jpg")
    assert an["bbox"] is not None and not an.get("warm")


def _view(paint):
    a = np.zeros((128, 128, 3), np.uint8)
    a[:] = (200, 200, 200)
    paint(a)
    return model.analyze(a)


def test_paper_bluish_paper_and_slivers_stay_empty():
    assert _view(lambda a: None)["bbox"] is None
    def bluish(a):
        a[:, :] = (186, 196, 210)                       # the display box's bluish tint (red - blue < 0)
        a[30:90, 30:90] = (196, 200, 208)
    assert _view(bluish)["bbox"] is None
    def sliver(a):
        a[20:50, 124:128] = (200, 190, 170)            # a slice almost all outside the view (red - blue 30)
    assert _view(sliver)["bbox"] is None, "a sliver at the edge is still no herb (WARM_MIN)"
    def pale_slice(a):
        yy, xx = np.mgrid[0:128, 0:128]
        e = ((xx - 64) / 22.0) ** 2 + ((yy - 64) / 9.0) ** 2
        a[(e <= 1) & (e >= 0.6)] = (200, 190, 172)      # pale warm outline (colour 28: not foreground)
        a[e < 0.6] = (200, 199, 196)                    # middle almost paper
    an = _view(pale_slice)
    assert an["bbox"] is not None and an.get("warm") and an["shape"]["pieces"] == 1, an["shape"]["boxes"]


def test_warm_bar():
    assert bbox.WARM_C == 14 and bbox.WARM_MIN == 60
