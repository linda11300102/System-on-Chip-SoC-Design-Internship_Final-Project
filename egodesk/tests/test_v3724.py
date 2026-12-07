"""v3.7.24: after v3.7.23 the board's 問題資料 still had 23 photos, 12 of them 其他 = photos of only a
hand (user's screenshot, 2026-12-05). What was still boxed there (the user's own photos, tests/data/v3724_*):
  * the fingers in shadow at the view's edge where the hand comes in: redder and a little less green
    than the lit hand, so outside the v3.7.23 shadow colour window;
  * the gap between two fingers: thin, so the crease rule dropped it, but then the "keep the least
    skin-like thin piece when nothing else is left" rule (for a small bud) put it back.
Now a piece at the view's edge closed in by the hand with a shadowed-skin colour is the hand
(bbox.HAND_EDGE_*), and a thin piece of the hand's own colour is not kept back (bbox.HAND_COL).
In the 680 photos of a held herb neither rule took the held herb. Local 5-fold 問題資料: 27 -> 16.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3724.py
"""
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from ego import bbox, model  # noqa: E402

HERE = os.path.join(ROOT, "tests", "data")


def look(name):
    img = model.load_image(os.path.join(HERE, name))
    fixed, _ = model.light_fix(img)
    view = model.prepare(fixed)
    return view, model.analyze(view)


def test_shadowed_fingers_at_the_edge_are_the_hand():
    _, an = look("v3724_hand_edge_shadow.jpg")
    assert an.get("hand") is not None and an["bbox"] is None, an["shape"]["boxes"]     # v3.7.23: 1 piece


def test_gap_between_fingers_is_not_kept_back():
    _, an = look("v3724_finger_gap.jpg")
    assert an.get("hand") is not None and an["bbox"] is None, an["shape"]["boxes"]     # v3.7.23: 1 piece


def test_held_slice_keeps_and_the_edge_finger_goes():
    view, an = look("v3724_redginseng_pinch.jpg")
    parts = an["shape"]["parts"]
    assert an["shape"]["boxes"] == [(32, 22, 71, 49)], an["shape"]["boxes"]          # v3.7.23: + a finger
    assert parts[model._herb_in_hand(view, an, parts)]["box"] == (32, 22, 71, 49)


def test_without_the_new_rules_they_come_back():
    old = bbox.HAND_EDGE_RING, bbox.HAND_COL
    try:
        bbox.HAND_EDGE_RING, bbox.HAND_COL = 0, (-1.0, 1.0, -1.0)
        assert look("v3724_hand_edge_shadow.jpg")[1]["bbox"] is not None
        assert look("v3724_finger_gap.jpg")[1]["bbox"] is not None
        assert len(look("v3724_redginseng_pinch.jpg")[1]["shape"]["boxes"]) == 2
    finally:
        bbox.HAND_EDGE_RING, bbox.HAND_COL = old


def test_feature_cache_is_rebuilt():
    assert model.SEG_VER >= 11
