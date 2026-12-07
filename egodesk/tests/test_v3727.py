"""v3.7.27: a 黨參 stick or a 西洋參 slice held in the fingers was boxed together with the fingers
(user's screenshots, 2026-12-05): the fingers in shadow above it are not taken by the hand, and the
pale-yellow herb and the fingers made one piece. When a piece next to the hand is part clearly
yellower than the hand (chromaticity g > hand + bbox.HAND_TRIM_DG) and the rest - bigger than the
yellow part - is the hand's own colour (bbox.HAND_COL) and touches the hand, the piece is cut back to
its yellow part (bbox._trim_to_yellow). 紅參 next to the fingers (redder: dr +0.06..+0.12) and a
月季花 whose other part is red are left alone. The user's own photos tests/data/v3727_*.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3727.py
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


def test_stick_is_boxed_without_the_fingers():
    assert boxes("v3727_dangshen_fingers.jpg") == [(32, 10, 59, 29)]          # v3.7.26: (30, 0, 127, 31)


def test_slice_is_boxed_without_the_fingers():
    assert boxes("v3727_americanginseng_fingers.jpg") == [(46, 52, 79, 87)]   # v3.7.26: (46, 0, 127, 87)


def test_red_and_dark_herbs_in_the_hand_are_not_cut():
    """the v3.7.22 / v3.7.24 palm and pinched 紅參 stay as they were"""
    assert boxes("v3724_redginseng_pinch.jpg") == [(32, 22, 71, 49)]
    assert len(boxes("v3722_redginseng_palm_1.jpg")) == 1


def test_without_the_rule_the_fingers_come_back():
    old = bbox.HAND_TRIM
    try:
        bbox.HAND_TRIM = 0
        assert boxes("v3727_dangshen_fingers.jpg") == [(30, 0, 127, 31)]
    finally:
        bbox.HAND_TRIM = old


def test_feature_cache_is_rebuilt():
    assert model.SEG_VER >= 14
