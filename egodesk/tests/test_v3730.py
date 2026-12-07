"""v3.7.30: in video recognition with a hand (user's screen recording, 2026-12-06) the fingers were boxed
as herbs beside the held herb ("1. 紅參 100%" on a finger, "西洋參 100%", "月季花 100%") and saved to 辨識紀錄
as 「共 2 個：紅參 ×2」. A hand holds one herb at a time: with a hand in view the result is the held herb
only (the piece least like skin, v3.7.20 / v3.7.23), model.HAND_ONE_HERB.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3730.py
"""
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from ego import model  # noqa: E402

HERE = os.path.join(ROOT, "tests", "data")
CLASSES = ["紅參", "玫瑰花", "其他"]


def recognizer():
    """a model that calls every piece 玫瑰花 (no piece is 其他, so none is dropped as hand)"""
    r = model.Recognizer.__new__(model.Recognizer)
    r.cfg, r.key, r.info = {}, ("test", 0), {"label": "test"}
    r.demo = None
    n = model.N_FEAT
    r.model = {"mu": np.zeros(n, np.float32), "sd": np.ones(n, np.float32), "W": np.zeros((n, 3), np.float32),
               "b": np.array([0.0, 5.0, 0.0], np.float32), "classes": CLASSES}
    r.reload = lambda: None
    return r


def predict(name):
    return recognizer().predict(model.load_image(os.path.join(HERE, name)))


def test_hand_photo_gives_one_herb():
    res = predict("v3720_rose_pinch_bits.jpg")          # the bud + a bit of finger at the edge
    assert res.get("hand") and len(res["objects"]) == 1 and res["summary"] == {"玫瑰花": 1}, res["objects"]
    assert res["objects"][0]["box"] == (72, 58, 91, 75)  # the bud, not the finger
    assert tuple(res["bbox"]) == (72, 58, 91, 75)       # the board's own screen draws res["bbox"]: the bud only


def test_without_the_rule_the_finger_comes_back():
    old = model.HAND_ONE_HERB
    try:
        model.HAND_ONE_HERB = False
        assert len(predict("v3720_rose_pinch_bits.jpg")["objects"]) == 2
    finally:
        model.HAND_ONE_HERB = old


def test_no_hand_keeps_every_herb():
    res = predict("v3714_americanginseng_bright_2.png")  # two slices, no hand
    assert not res.get("hand") and len(res["objects"]) == 2
