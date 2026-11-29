"""The database index must hold exactly what the result files hold (EgoDesk v3.4.2).

Each test runs in its own Python with its own EGO_HOME (system.HOME is fixed at import).
    EGO_FAKE=1 python3 -m pytest -q tests/test_db_index.py
"""
import os
import subprocess
import sys
import textwrap

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

PRELUDE = '''
import io, json, os, sqlite3, sys
sys.path.insert(0, %r)
import numpy as np
from PIL import Image, ImageDraw
from ego import model, system, db as dbm
model.USE_HW = False
system.init_folders()

def photo(items):
    im = Image.new("RGB", (640, 480), (150, 155, 160))
    d = ImageDraw.Draw(im)
    for kind, x, y in items:
        if kind == "slice":
            d.ellipse((x, y, x + 90, y + 60), fill=(205, 185, 140))
        else:
            d.line((x, y + 70, x + 110, y), fill=(70, 40, 25), width=20)
    return im

def recognizer():
    rng = np.random.default_rng(0)
    X, y = [], []
    for k, kind in enumerate(("slice", "stick")):
        for _ in range(6):
            v, vf = model.image_vectors(photo([(kind, int(rng.integers(200, 330)), int(rng.integers(150, 260)))]))
            X += v + vf
            y += [k] * (len(v) + len(vf))
    X = np.array(X)
    mu, sd = X.mean(0), X.std(0) + 1e-6
    W, b = model.train_softmax((X - mu) / sd, np.array(y), 2, iters=200)
    rec = model.Recognizer({"model": "demo"})
    rec.reload = lambda: None
    rec.model = {"W": W, "b": b, "mu": mu, "sd": sd, "classes": ["西洋參", "丹參"]}
    rec.info = {"label": "test"}
    return rec

def jpeg(im):
    b = io.BytesIO(); im.save(b, "JPEG"); return b.getvalue()

def boxes_in_db(con, rid):
    return [[r[0], r[1], r[2], r[3]] for r in con.execute(
        "SELECT x0, y0, x1, y1 FROM objects WHERE result_id = ? ORDER BY idx", (rid,))]
''' % ROOT


def run(tmp_path, body):
    env = dict(os.environ, EGO_HOME=str(tmp_path), EGO_FAKE="1")
    code = PRELUDE + textwrap.dedent(body)
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout


def test_photo_result_boxes_reach_the_database(tmp_path):
    """the real path: recognize -> save_result (indexed at once from memory) -> boxes not empty"""
    out = run(tmp_path, '''
        rec = recognizer()
        im = photo([("slice", 180, 200), ("stick", 380, 190)])
        r = rec.predict(im)
        assert r["found"] and len(r["objects"]) == 2, r
        print("box type:", type(r["objects"][0]["box"]).__name__)
        jp = system.save_result(jpeg(im), r, "photo")
        file_info = json.load(open(jp[:-4] + ".json", encoding="utf-8"))
        d = dbm.get()
        row = d.one("SELECT id FROM results ORDER BY id DESC LIMIT 1")
        got = boxes_in_db(d.con, row["id"])
        want = [list(o["box"]) for o in file_info["objects"]]
        assert got == want, (got, want)
        assert all(v is not None for b in got for v in b), got
        print("ok", got)
    ''')
    assert "ok" in out


def test_single_herb_without_objects_uses_bbox(tmp_path):
    run(tmp_path, '''
        rec = model.Recognizer({"model": "demo"})
        im = Image.new("RGB", (640, 480), (150, 155, 160))
        ImageDraw.Draw(im).ellipse((250, 180, 400, 290), fill=(110, 45, 30))
        r = rec.predict(im)
        assert r["found"], r
        system.save_result(jpeg(im), r, "photo")
        d = dbm.get()
        rid = d.one("SELECT id FROM results")["id"]
        got = boxes_in_db(d.con, rid)
        assert len(got) == 1 and got[0] == list(r["bbox"]) and None not in got[0], (got, r["bbox"])
    ''')


def test_old_database_with_empty_boxes_is_repaired(tmp_path):
    """a v5 database (before the fix): boxes NULL -> repaired from the .json, same id, log kept"""
    run(tmp_path, '''
        rec = recognizer()
        im = photo([("slice", 180, 200), ("stick", 380, 190)])
        r = rec.predict(im)
        jp = system.save_result(jpeg(im), r, "photo")
        d = dbm.get()
        rid = d.one("SELECT id FROM results")["id"]
        d.log("測試紀錄", "x")
        want = boxes_in_db(d.con, rid)
        d.con.execute("UPDATE objects SET x0 = NULL, y0 = NULL, x1 = NULL, y1 = NULL")
        d.con.execute("PRAGMA user_version = 5")
        d.con.commit()
        d.con.close()
        d2 = dbm.DB()                                     # what happens when the board starts v3.4.2
        assert d2.con.execute("PRAGMA user_version").fetchone()[0] == dbm.SCHEMA_VER
        assert d2.one("SELECT id FROM results")["id"] == rid, "result id must stay the same"
        assert boxes_in_db(d2.con, rid) == want, (boxes_in_db(d2.con, rid), want)
        assert d2.one("SELECT COUNT(*) AS n FROM actions WHERE op = '測試紀錄'")["n"] == 1, "action log lost"
    ''')
