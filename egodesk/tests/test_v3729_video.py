"""v3.7.29: video recognition results go into 辨識紀錄 like photo results (source "video") by themselves:
when the stable result (a majority of the full vote window, the herb found in the frame) changes to a
class other than the one saved last, at most every apps.video.AUTO_GAP s; the same herb again after
AUTO_RESET frames without a herb is saved again.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3729_video.py
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from apps import video  # noqa: E402
from ego import system  # noqa: E402


def make(saved):
    app = SimpleNamespace(saved_label=None, last_save=0.0, misses=0, smooth=system.Smoother(5),
                          ui=SimpleNamespace(cfg={}), stable=None, last_res=None)
    app._auto_save = lambda now, jpeg: video.VideoRecog._auto_save(app, now, jpeg)
    return app


def frame(app, label, now, found=True, conf=0.97):
    app.last_res = {"label": label, "conf": conf, "found": found, "objects": [], "bbox": (1, 2, 3, 4)}
    app.stable = app.smooth.push(app.last_res)
    app._auto_save(now, b"jpeg")


def test_saved_once_per_herb_and_again_after_it_left(monkeypatch):
    saved = []
    monkeypatch.setattr(system, "save_result", lambda jpeg, res, source="photo": saved.append((res["label"], source, res["votes"])))
    app = make(saved)
    t = 100.0
    for i in range(4):                       # window not full yet: nothing saved
        frame(app, "紅參", t + i * 0.4)
    assert saved == []
    for i in range(4, 20):                   # holding the same herb: saved once
        frame(app, "紅參", t + i * 0.4)
    assert saved == [("紅參", "video", "5/5")]
    for i in range(20, 40):                  # another herb: saved once more
        frame(app, "黨參", t + i * 0.4)
    assert [s[0] for s in saved] == ["紅參", "黨參"]
    for i in range(40, 44):                  # herb taken away (not found) ...
        frame(app, "黨參", t + i * 0.4, found=False)
    for i in range(44, 60):                  # ... and shown again: saved again
        frame(app, "黨參", t + i * 0.4)
    assert [s[0] for s in saved] == ["紅參", "黨參", "黨參"]


def test_not_saved_without_a_majority_or_too_soon(monkeypatch):
    saved = []
    monkeypatch.setattr(system, "save_result", lambda jpeg, res, source="photo": saved.append(res["label"]))
    app = make(saved)
    for i, lab in enumerate(["紅參", "黨參", "紅參", "黨參", "丹參", "紅參"]):   # never 3 of 5
        frame(app, lab, 10 + i * 0.4)
    assert saved == []
    app2 = make(saved)
    for i in range(6):
        frame(app2, "紅參", 10 + i * 0.4)
    for i in range(6, 9):                    # a new majority 1 s after the last save: wait for AUTO_GAP
        frame(app2, "黨參", 10 + i * 0.4)
    assert saved == ["紅參"]


def test_can_be_turned_off(monkeypatch):
    saved = []
    monkeypatch.setattr(system, "save_result", lambda jpeg, res, source="photo": saved.append(res["label"]))
    app = make(saved)
    app.ui.cfg["video_autosave"] = False
    for i in range(10):
        frame(app, "紅參", 10 + i * 0.4)
    assert saved == []


def test_saved_with_the_frames_own_label_and_not_a_hand_alone(monkeypatch):
    """v3.7.30: the vote said 其他 (a hand alone) while the last frame already showed 黨參: it was saved as
    「其他 99.9%」 with the frame's 黨參 100% bars. Now a frame is saved only when it agrees with the vote,
    with its own numbers, and 其他 with a hand in view is not saved at all"""
    saved = []
    monkeypatch.setattr(system, "save_result", lambda jpeg, res, source="photo": saved.append((res["label"], res["conf"])))
    app = make(saved)
    for i in range(8):                                    # a hand alone: 其他, hand in view
        app.last_res = {"label": "其他", "conf": 0.99, "found": True, "hand": True, "objects": []}
        app.stable = app.smooth.push(app.last_res)
        app._auto_save(10 + i * 0.4, b"jpeg")
    assert saved == []
    for i in range(8, 11):                                # the herb comes in: the vote is still 其他
        app.last_res = {"label": "黨參", "conf": 0.97, "found": True, "hand": True, "objects": []}
        app.stable = app.smooth.push(app.last_res)
        app._auto_save(10 + i * 0.4, b"jpeg")
    assert saved == [("黨參", 0.97)]                      # saved once the vote turned, with the frame's own 97%
