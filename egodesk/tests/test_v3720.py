"""v3.7.20: 影片辨識 with a hand. The herb is held in the hand (pinched or lying on the palm); before
looking for herbs the hand is found (ego/skin.py colour table + bbox.hand_mask: a big skin region coming
in from the edge of the view) and painted paper. Photos without a hand do not change.
Test photos: the user's own (display box, 2026-12-02/03) and one of the 650.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3720.py
"""
import os
import subprocess
import sys
import textwrap

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from ego import bbox, model, skin  # noqa: E402

HERE = os.path.join(ROOT, "tests", "data")


def look(name):
    img = model.load_image(os.path.join(HERE, name))
    fixed, _ = model.light_fix(img)
    return fixed, model.analyze(model.prepare(fixed))


def near(b, want, tol=6):
    return all(abs(x - y) <= tol for x, y in zip(b, want))


def test_only_a_hand_is_no_herb():
    for name in ("v3720_hand_only_a.jpg", "v3720_hand_only_b.jpg"):
        _, an = look(name)
        assert an.get("hand") is not None and an["bbox"] is None, (name, an["shape"]["boxes"])


def test_herb_on_the_palm_and_between_fingers_is_found_alone():
    for name, want in (("v3720_redginseng_palm.jpg", (40, 10, 61, 51)),
                       ("v3720_americanginseng_palm.jpg", (52, 38, 91, 75)),
                       ("v3720_rose_pinch.jpg", (86, 66, 105, 83))):
        _, an = look(name)
        assert an.get("hand") is not None, name
        assert an["shape"]["pieces"] == 1 and near(an["shape"]["boxes"][0], want), (name, an["shape"]["boxes"])


def test_the_herb_is_picked_among_bits_of_the_fingers():
    fixed, an = look("v3720_rose_pinch_bits.jpg")
    parts = an["shape"]["parts"]
    assert len(parts) >= 2, an["shape"]["boxes"]
    b = model._herb_in_hand(model.prepare(fixed), an, parts)
    assert near(parts[b]["box"], (72, 58, 91, 75)), (b, an["shape"]["boxes"])


def test_the_hand_is_painted_in_the_crop():
    fixed, an = look("v3720_rose_pinch.jpg")
    c = np.asarray(model.piece_crop(fixed, an, an["shape"]["parts"][0]), np.int16)
    sc = skin.score(c.astype(np.uint8)) > bbox.HAND_T_SEED
    assert (sc & skin.not_paper(c.astype(np.uint8))).mean() < 0.03, "almost no skin left in the herb's crop"


def test_no_hand_no_change():
    """a 紅參 in shade at the edge of the view (650 photos) looks like skin by colour but is far too dark"""
    _, an = look("v3720_redginseng_edge_nohand.jpg")
    assert an.get("hand") is None and an["shape"]["pieces"] == 1, an["shape"]["boxes"]
    yy, xx = np.mgrid[0:128, 0:128]
    a = np.zeros((128, 128, 3), np.uint8)
    a[:] = (200, 200, 200)
    a[(((xx - 64) / 20.0) ** 2 + ((yy - 64) / 10.0) ** 2) <= 1] = (200, 160, 130)   # skin-coloured, but small
    assert not bbox.hand_mask(a).any(), "a small skin-coloured thing in the middle is not a hand"


def test_paper_is_the_greyish_bright_part():
    img = model.load_image(os.path.join(HERE, "v3720_redginseng_palm.jpg"))
    g, paper = model.light_gains(img)
    assert paper.max() - paper.min() < 0.15 * paper.max(), paper       # not the palm (pink)
    img = model.load_image(os.path.join(HERE, "v3720_redginseng_edge_nohand.jpg"))
    a = np.asarray(model.prepare(img), np.float32).reshape(-1, 3)
    mx = a.max(1)
    old = np.clip(model.LIGHT_TARGET / np.median(a[mx >= np.percentile(mx, 40)], axis=0), 0.4, 3.0)
    assert np.abs(model.light_gains(img)[0] / old - 1).max() < 0.01, "ordinary photo: as before"


def test_skin_table():
    t = skin.table()
    assert t.shape == (16, 16, 16) and 0 < (t > 1).mean() < 0.05


def test_training_learns_only_the_held_herb(tmp_path):
    body = '''
        import os, shutil, sys
        sys.path.insert(0, %r)
        from ego import model
        src = os.path.join(%r, "tests", "data", "v3720_rose_pinch_bits.jpg")
        p = os.path.join(os.environ["EGO_HOME"], "x.jpg"); shutil.copy(src, p)
        X, Xf, keep = model.build_features([("玫瑰花", p)])
        assert len(X) == 1, len(X)                     # the herb only, not the finger bits
        os.remove(model.CACHE_FILE)
        X, Xf, keep = model.build_features([("其他", p)])
        assert len(X) >= 2, len(X)                     # 其他 learns all of them
    ''' % (ROOT, ROOT)
    env = dict(os.environ, EGO_HOME=str(tmp_path), EGO_FAKE="1")
    p = subprocess.run([sys.executable, "-c", textwrap.dedent(body)], env=env, capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
