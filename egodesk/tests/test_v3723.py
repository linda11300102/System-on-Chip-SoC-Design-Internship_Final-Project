"""v3.7.23: 問題資料 after v3.7.22 listed 74 of 1605 photos, almost all held in the hand (user's
screenshot, 2026-12-05). Two causes, both in the user's own photos (tests/data/v3723_*):
  * the dark side of a finger (the hand in its own shadow) is not taken by the hand and was a herb:
    photos of only a hand were learnt / judged as 黨參, 紅參 ...;
  * a held 黨參 stick is thin, so the v3.7.22 crease rule dropped it, and the held herb was chosen
    as the biggest not-quite-skin piece: the finger next to it was learnt as 黨參.
Now a piece the hand closes in on that has the hand's own colour is not a herb (bbox.HAND_SHADE_*),
the crease rule leaves pieces that are clearly not skin (bbox.HAND_THIN_SC), and the held herb is the
piece least like skin in total (model._herb_in_hand). Same photos, local 5-fold 問題資料: 80 -> 25.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3723.py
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


def held(name):
    view, an = look(name)
    parts = an["shape"]["parts"]
    return parts[model._herb_in_hand(view, an, parts)]["box"] if parts else None


def test_hand_in_its_own_shadow_is_not_a_herb():
    _, an = look("v3723_hand_only_shade.jpg")
    assert an.get("hand") is not None and an["bbox"] is None, an["shape"]["boxes"]     # v3.7.22: 1 piece


def test_finger_shadow_next_to_a_held_bud_is_gone():
    _, an = look("v3723_rose_pinch.jpg")
    assert an["shape"]["boxes"] == [(76, 28, 95, 43)], an["shape"]["boxes"]          # v3.7.22: + a finger


def test_thin_held_stick_stays_and_is_the_herb():
    _, an = look("v3723_dangshen_pinch.jpg")
    assert (16, 40, 47, 63) in an["shape"]["boxes"], an["shape"]["boxes"]            # v3.7.22: dropped
    assert held("v3723_dangshen_pinch.jpg") == (16, 40, 47, 63)                    # not the finger


def test_without_the_new_rules_the_finger_comes_back():
    old = bbox.HAND_SHADE_RING, bbox.HAND_THIN_SC
    try:
        bbox.HAND_SHADE_RING, bbox.HAND_THIN_SC = 0, -99
        assert look("v3723_hand_only_shade.jpg")[1]["bbox"] is not None
        assert (16, 40, 47, 63) not in look("v3723_dangshen_pinch.jpg")[1]["shape"]["boxes"]
    finally:
        bbox.HAND_SHADE_RING, bbox.HAND_THIN_SC = old


def test_feature_cache_is_rebuilt():
    assert model.SEG_VER >= 10
