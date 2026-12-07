"""v3.7.26: a pale 西洋參 slice on the palm was boxed only in part (user's screenshots, 2026-12-05):
its colour scores like skin, so the hand grew 8 px into it from every side and only a strip of the
slice (or its rim) was left. The slice is much yellower ((G-B)-(R-G): slice +30, palm -15) and the
hand now grows only into pixels at most bbox.HAND_YEL yellower than itself. Photos without a hand do
not change (the rule is in bbox.hand_mask). The user's own photos tests/data/v3726_*.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3726.py
"""
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from ego import bbox, model  # noqa: E402

HERE = os.path.join(ROOT, "tests", "data")


def boxes(name):
    img = model.load_image(os.path.join(HERE, name))
    fixed, _ = model.light_fix(img)
    an = model.analyze(model.prepare(fixed))
    assert an.get("hand") is not None
    return an["shape"]["boxes"]


def test_pale_slice_on_the_palm_is_boxed_whole():
    assert boxes("v3726_americanginseng_palm.jpg") == [(36, 30, 79, 65)]        # v3.7.25: (40, 42, 71, 65)
    assert boxes("v3726_americanginseng_palm_b.jpg") == [(44, 34, 87, 71)]      # v3.7.25: + a bit inside it


def test_without_the_rule_only_part_of_it():
    old = bbox.HAND_YEL
    try:
        bbox.HAND_YEL = None
        assert boxes("v3726_americanginseng_palm.jpg") == [(40, 42, 71, 65)]
    finally:
        bbox.HAND_YEL = old


def test_feature_cache_is_rebuilt():
    assert model.SEG_VER >= 13
