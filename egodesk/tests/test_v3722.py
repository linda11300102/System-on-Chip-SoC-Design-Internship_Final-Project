"""v3.7.22: a herb on the palm is boxed whole and only once (user's screenshots, 2026-12-05):
  * a dark 紅參 slice on the palm has skin-like colours, so the hand grew into it and the slice was left
    as 2-3 bits ("藥材 1" / "藥材 2" on one slice, or a box over only its top half);
  * a crease in the palm or the gap between two fingers was boxed as a herb.
Now the hand never takes pixels much darker than itself (bbox.HAND_DARK) and thin dark lines next to
the hand are not herbs (bbox.HAND_THIN). The 紅參 photos are the user's screenshots with the boxes
painted out; the 月季花 bud is one of the user's 12-03 photos.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3722.py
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
    return model.analyze(model.prepare(fixed))


def near(b, want, tol=6):
    return all(abs(x - y) <= tol for x, y in zip(b, want))


def test_dark_slice_on_the_palm_is_one_whole_herb():
    # v3.7.21: 1 = slice + crease between fingers, 2 = top half + bottom half + finger edge, 3 = split in two
    for name, want in (("v3722_redginseng_palm_1.jpg", (62, 24, 85, 59)),
                       ("v3722_redginseng_palm_2.jpg", (64, 14, 87, 59)),
                       ("v3722_redginseng_palm_3.jpg", (42, 12, 65, 55))):
        an = look(name)
        assert an.get("hand") is not None, name
        boxes = an["shape"]["boxes"]
        assert len(boxes) == 1 and near(boxes[0], want), (name, boxes)


def test_without_the_new_rules_it_falls_apart():
    """the same photos with the v3.7.21 rules: the slice is cut or a crease is boxed (the test above
    would catch it coming back)"""
    old = bbox.HAND_DARK, bbox.HAND_THIN
    try:
        bbox.HAND_DARK, bbox.HAND_THIN = 0, 0
        n = [len(look("v3722_redginseng_palm_%d.jpg" % i)["shape"]["boxes"]) for i in (1, 2, 3)]
    finally:
        bbox.HAND_DARK, bbox.HAND_THIN = old
    assert n != [1, 1, 1], n


def test_small_bud_on_the_palm_is_still_found():
    """a 月季花 bud the hand cuts thin is not dropped as a crease (v3.7.23: its sepals stay too)"""
    boxes = look("v3722_chinarose_palm.jpg")["shape"]["boxes"]
    assert 1 <= len(boxes) <= 2 and all(56 <= b[0] and b[2] <= 71 and 28 <= b[1] and b[3] <= 55 for b in boxes), boxes


def test_only_a_hand_is_still_no_herb():
    for name in ("v3720_hand_only_a.jpg", "v3720_hand_only_b.jpg"):
        an = look(name)
        assert an.get("hand") is not None and an["bbox"] is None, (name, an["shape"]["boxes"])


def test_feature_cache_is_rebuilt():
    assert model.SEG_VER >= 9
