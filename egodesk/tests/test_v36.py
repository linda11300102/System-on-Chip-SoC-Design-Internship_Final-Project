"""v3.6 recognition accuracy changes (FEAT_VER 6).

Measured on the 650 real training photos (tests/TEST_REPORT.md, v3.6); these tests pin each rule:
  * light correction: the paper becomes the same grey, so the light no longer changes the features
  * a piece running across the whole view (lamp stripes, desk edge) is not a herb
  * MIN_AREA 48: a small rose bud is found; crumbs alone are not a herb
  * training: herb photos without a herb are not learnt (only 其他 learns whole views),
    every photo is also learnt 0.8x / 1.3x as bright, never from a validation photo
  * diagnosis lists herb photos without a herb as 找不到藥材
  * a model of an older feature version is reported (it used to fall back to the demo rules silently)

Each test runs in its own Python with its own EGO_HOME (system.HOME is fixed at import).
    EGO_FAKE=1 python3 -m pytest -q tests/test_v36.py
"""
import os
import subprocess
import sys
import tempfile
import textwrap

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

PRELUDE = '''
import io, json, os, sys
sys.path.insert(0, %r)
import numpy as np
from PIL import Image, ImageDraw
from ego import model, system, bbox
model.USE_HW = False
system.init_folders()

PAPER = (205, 190, 165)                 # warm paper, like a desk lamp

def photo(items=(), paper=PAPER, light=1.0, tint=(1, 1, 1), size=(640, 480), noise=0.0):
    im = Image.new("RGB", size, paper)
    d = ImageDraw.Draw(im)
    for kind, x, y, s in items:
        if kind == "slice":
            d.ellipse((x, y, x + 90 * s, y + 60 * s), fill=(150, 110, 60))
        elif kind == "stick":
            d.line((x, y + 70 * s, x + 110 * s, y), fill=(70, 40, 25), width=int(20 * s))
        elif kind == "bud":
            d.ellipse((x, y, x + 2 * s, y + 2 * s), fill=(120, 30, 50))
        elif kind == "band":                          # a dark stripe across the whole picture
            d.rectangle((0, y, size[0], y + s), fill=(60, 60, 60))
        elif kind == "dot":
            d.ellipse((x, y, x + s, y + s), fill=(60, 50, 40))
    a = np.asarray(im, np.float32)
    if noise:                                         # texture / sensor noise like a real camera (same for every light)
        a = a + np.random.default_rng(7).normal(0, noise, a.shape).astype(np.float32)
    a = a * light * np.array(tint, np.float32)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))

def save(label, img, name):
    d = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS[label])
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    img.save(p, "JPEG", quality=92)
    return p
''' % ROOT


def run(body):
    home = tempfile.mkdtemp(prefix="ego36_")
    env = dict(os.environ, EGO_HOME=home, EGO_FAKE="1")
    r = subprocess.run([sys.executable, "-c", PRELUDE + textwrap.dedent(body)], env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    assert r.returncode == 0, r.stdout.decode("utf-8", "replace")
    return r.stdout.decode()


def test_light_correction_makes_the_paper_the_same_grey():
    print(run('''
        for light, tint in ((1.0, (1, 1, 1)), (0.6, (1, 1, 1)), (1.0, (1.1, 1.0, 0.8)), (0.75, (0.9, 1.0, 1.15))):
            im, info = model.light_fix(photo([("slice", 280, 200, 1)], light=light, tint=tint))
            p = np.median(np.asarray(model.prepare(im), np.float32).reshape(-1, 3), axis=0)
            assert np.all(np.abs(p - model.LIGHT_TARGET) <= 3), (light, tint, p, info)
            assert len(info["paper"]) == 3 and not info["over"], info
        _, info = model.light_fix(photo(paper=(255, 255, 255)))
        assert info["over"], info                             # blown-out paper is reported
        # something saturated covering most of the view: only the brightness is corrected
        g, paper = model.light_gains(photo(paper=(200, 40, 40)))
        assert abs(g[0] - g[1]) < 1e-6 and abs(g[1] - g[2]) < 1e-6, g
    '''))


def test_features_hardly_change_with_the_light():
    """the same herb under 4 lights: the 238 values stay close after the correction (not before)"""
    print(run('''
        lights = [(1.0, (1, 1, 1)), (0.6, (1, 1, 1)), (1.0, (1.1, 1.0, 0.8)), (0.8, (0.9, 1.0, 1.15))]
        fixed = [model.image_vectors(photo([("slice", 280, 200, 1)], light=l, tint=t, noise=6))[0][0] for l, t in lights]
        raw = []
        for l, t in lights:                                   # what FEAT_VER 5 did: no correction
            im = photo([("slice", 280, 200, 1)], light=l, tint=t, noise=6)
            an = model.analyze(model.prepare(im))
            if an["shape"]["parts"]:
                raw.append(model.part_vec(model.piece_crop(im, an, an["shape"]["parts"][0]), an["shape"]["parts"][0]))
            else:                                             # FEAT_VER 5 did not even find it: whole view
                raw.append(np.concatenate([model._feat.normalize(model.counts(model.prepare(im))), np.zeros(2, np.float32)]))
        d_fix = max(np.abs(f - fixed[0]).sum() for f in fixed[1:])
        d_raw = max(np.abs(f - raw[0]).sum() for f in raw[1:])
        print("L1 distance under other light: corrected %.3f  raw %.3f" % (d_fix, d_raw))
        assert d_fix < d_raw / 4, (d_fix, d_raw)
    '''))


def test_a_stripe_across_the_view_is_not_a_herb():
    print(run('''
        an = model.analyze(model.prepare(model.light_fix(photo([("band", 0, 230, 14)]))[0]))
        assert an["bbox"] is None and an["shape"]["pieces"] == 0 and an.get("dropped") == 1, an["shape"]["boxes"]
        an = model.analyze(model.prepare(model.light_fix(photo([("band", 0, 120, 14), ("slice", 280, 250, 1)]))[0]))
        assert an["shape"]["pieces"] == 1 and an.get("dropped") == 1, an["shape"]["boxes"]
        x0, y0, x1, y1 = an["bbox"]
        assert x1 - x0 < 100, an["bbox"]                     # the box is the slice, not the stripe
    '''))


def test_small_bud_is_found_and_crumbs_are_not():
    print(run('''
        assert bbox.MIN_AREA == 48
        an = model.analyze(model.prepare(model.light_fix(photo([("bud", 300, 220, 13)]))[0]))   # ~ 110 px of 128x128
        print("bud fg", an["fg_count"])
        assert an["fg_count"] < 328 and an["bbox"] is not None and an["shape"]["pieces"] == 1, an["fg_count"]
        crumbs = [("dot", 200 + 40 * i, 200 + 20 * (i % 2), 5) for i in range(6)]
        an = model.analyze(model.prepare(model.light_fix(photo(crumbs))[0]))
        assert an["bbox"] is None and an["shape"]["pieces"] == 0, (an["fg_count"], an["shape"]["boxes"])
        an = model.analyze(model.prepare(model.light_fix(photo())[0]))
        assert an["bbox"] is None and an["fg_count"] == 0
    '''))


def test_training_skips_herb_photos_without_a_herb_and_learns_brighter_and_darker():
    print(run('''
        rng = np.random.default_rng(1)
        for i in range(10):
            save("西洋參", photo([("slice", int(rng.integers(200, 330)), int(rng.integers(150, 260)), 1)],
                                 light=float(rng.uniform(0.7, 1.1))), "cam_2026112%d_10%02d00_000_a_%02d.jpg" % (1, i, i))
            save("黨參", photo([("stick", int(rng.integers(200, 330)), int(rng.integers(150, 260)), 1)],
                               light=float(rng.uniform(0.7, 1.1))), "cam_20261121_11%02d00_000_b_%02d.jpg" % (i, i))
            save("其他", photo(light=float(rng.uniform(0.6, 1.1))), "cam_20261121_12%02d00_000_c_%02d.jpg" % (i, i))
        for i in range(3):                                    # herb photos where the herb cannot be seen
            save("西洋參", photo(light=0.9), "cam_20261121_13%02d00_000_d_%02d.jpg" % (i, i))
        model.TRAIN_AUG = True        # v3.7.29: off by default; this test is about the augmentation itself
        job = model.TrainJob(sources=list(model.SOURCES), classes=["西洋參", "黨參", "其他"], epochs=300)
        job.run()
        info = model.load_info(job.slot)
        print("no_herb", info["no_herb"], "aug", info["aug_rows"], "val", info["history"][-1])
        assert info["no_herb"] == 3, info["no_herb"]
        assert info["feat_ver"] == model.FEAT_VER >= 6 and info["aug_rows"] > 0, info
        X, Xf, keep, Xa, keep_a = model.build_features(model.dataset_files(), with_aug=True)
        assert len(Xa) >= 2 * 20, len(Xa)                     # 2 brightness versions of each photo
        ok = model.herb_rows(X, keep)
        bad = {os.path.basename(p) for (l, p), g in zip(keep, ok) if not g}
        assert bad == {"cam_20261121_13%02d00_000_d_%02d.jpg" % (i, i) for i in range(3)}, bad
        assert all(g for (l, p), g in zip(keep, ok) if l == "其他")      # 其他 keeps its whole views
        # validation photos (every 5th of a class) must not come back through the augmentation
        val = set()
        for lab in ("西洋參", "黨參", "其他"):
            ph = sorted({p for (l, p), g in zip(keep, ok) if l == lab and g})
            val |= set(ph[::5])
        rec = model.Recognizer({"active_model": job.slot}); rec.use(job.slot)
        r = rec.predict(photo([("stick", 260, 200, 1)], light=0.65, tint=(1.1, 1.0, 0.85)))
        assert r["found"] and r["label"] == "黨參" and "light" in r and len(r["light"]["paper"]) == 3, r
        r = rec.predict(photo(light=0.6))
        assert not r["found"], r
        assert rec.model_problem() is None
    '''))


def test_augmented_rows_never_come_from_validation_photos():
    print(run('''
        for i in range(10):
            save("西洋參", photo([("slice", 220 + 10 * i, 200, 1)]), "cam_20261121_10%02d00_000_a_%02d.jpg" % (i, i))
            save("黨參", photo([("stick", 220 + 10 * i, 200, 1)]), "cam_20261121_11%02d00_000_b_%02d.jpg" % (i, i))
        seen = {}
        orig = model.build_features
        def spy(files, progress=None, with_aug=False):
            out = orig(files, progress, with_aug)
            seen["out"] = out
            return out
        model.build_features = spy
        model.TRAIN_AUG = True        # v3.7.29: off by default; this test is about the augmentation itself
        job = model.TrainJob(sources=list(model.SOURCES), classes=["西洋參", "黨參"], epochs=50)
        job.run()
        X, Xf, keep, Xa, keep_a = seen["out"]
        val = set()
        for lab in ("西洋參", "黨參"):
            val |= set(sorted({p for l, p in keep if l == lab})[::5])
        info = model.load_info(job.slot)
        n_aug_ok = sum(1 for (l, p) in keep_a if p not in val)
        assert info["aug_rows"] == n_aug_ok and n_aug_ok < len(keep_a), (info["aug_rows"], n_aug_ok, len(keep_a))
    '''))


def test_diagnosis_lists_herb_photos_without_a_herb():
    print(run('''
        from ego import datacheck
        for i in range(6):
            save("西洋參", photo([("slice", 220 + 15 * i, 200, 1)]), "cam_20261121_10%02d00_000_a_%02d.jpg" % (i, i))
            save("黨參", photo([("stick", 220 + 15 * i, 200, 1)]), "cam_20261121_11%02d00_000_b_%02d.jpg" % (i, i))
        save("黨參", photo(), "cam_20261121_1200_000_empty.jpg")
        class DB:
            def save_diagnosis(self, rows, what):
                self.rows = rows
        d = DB()
        out = datacheck.run(d)
        bad = [r for r in d.rows if r[1] == datacheck.NO_HERB]
        assert [r[0] for r in bad] == ["cam_20261121_1200_000_empty.jpg"] and bad[0][3] == 0.0, d.rows
        assert out["suspects"] >= 1
    '''))


def test_old_feature_version_model_is_reported_not_silent():
    print(run('''
        for i in range(6):
            save("西洋參", photo([("slice", 220 + 15 * i, 200, 1)]), "cam_20261121_10%02d00_000_a_%02d.jpg" % (i, i))
            save("黨參", photo([("stick", 220 + 15 * i, 200, 1)]), "cam_20261121_11%02d00_000_b_%02d.jpg" % (i, i))
        job = model.TrainJob(sources=list(model.SOURCES), classes=["西洋參", "黨參"], epochs=50)
        job.run()
        p = model.model_path(job.slot)
        z = dict(np.load(p, allow_pickle=False)); z["ver"] = np.array(5)           # what the board has now
        np.savez(p[:-4] + "_tmp.npz", **z); os.replace(p[:-4] + "_tmp.npz", p)
        rec = model.Recognizer({"active_model": job.slot}); rec.use(job.slot)
        msg = rec.model_problem()
        assert msg and "第 5 版" in msg and "重新訓練" in msg, msg
        r = rec.predict(photo([("slice", 250, 200, 1)]))
        assert "model" not in r or r.get("model") != rec.name or rec.model is None
    '''))
