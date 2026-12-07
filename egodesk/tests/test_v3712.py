"""v3.7.12: every result says which model made it (slot + training time), so two results of the same
scene can be told apart when 即時學習 changed the model between them.

Runs in its own Python with its own EGO_HOME (system.HOME is fixed at import).
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3712.py
"""
import os
import subprocess
import sys
import textwrap

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

PRELUDE = '''
import base64, json, os, socket, sys, time, urllib.request
sys.path.insert(0, %r)
import numpy as np
from PIL import Image, ImageDraw
from ego import system, model, db as dbm, webserver
system.init_folders()
CL = list(system.CLASS_DIRS)

def make_model(slot, when):
    rng = np.random.default_rng(1)
    p = {"W": rng.normal(size=(model.N_FEAT, len(CL))), "b": np.zeros(len(CL)), "mu": np.zeros(model.N_FEAT),
         "sd": np.ones(model.N_FEAT)}
    info = {"slot": slot, "label": "照片｜" + "、".join(CL), "classes": CL, "time": when, "feat_ver": model.FEAT_VER,
            "features": model.N_FEAT, "sources": ["photo"]}
    model.save_model(slot, p, info)

class Cfg(dict):
    def save(self): pass

im = Image.new("RGB", (320, 240), (236, 240, 236))
ImageDraw.Draw(im).rectangle((140, 100, 190, 130), fill=(200, 170, 120))
''' % ROOT


def run(tmp_path, body):
    env = dict(os.environ, EGO_HOME=str(tmp_path), EGO_FAKE="1")
    p = subprocess.run([sys.executable, "-c", PRELUDE + textwrap.dedent(body)], env=env, capture_output=True,
                       text=True, timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout


def test_result_carries_slot_and_training_time(tmp_path):
    run(tmp_path, '''
        make_model("model_live", "2026-12-01 14:30:00")
        rec = model.Recognizer(Cfg(model="model_live"))
        r = rec.predict(im)
        assert r["model_slot"] == "model_live" and r["model_time"] == "2026-12-01 14:30:00", r
        time.sleep(1.1)                                   # 即時學習 writes the same slot again
        make_model("model_live", "2026-12-01 14:30:25")
        r2 = rec.predict(im)
        assert r2["model_slot"] == "model_live" and r2["model_time"] == "2026-12-01 14:30:25", r2
        demo = model.Recognizer(Cfg(model="demo")).predict(im)
        assert demo["model_slot"] == "demo" and demo["model_time"] is None, demo
    ''')


def test_web_shows_it_and_old_results_have_none(tmp_path):
    run(tmp_path, '''
        import io
        make_model("model_20261201_143000", "2026-12-01 14:30:00")
        rec = model.Recognizer(Cfg(model="model_20261201_143000"))
        b = io.BytesIO(); im.resize((640, 480)).save(b, "JPEG")
        old = {"label": "黨參", "conf": 0.9, "found": True, "top": [["黨參", 0.9]], "objects": []}   # like v3.7.11
        system.save_result(b.getvalue(), old, "photo")
        time.sleep(1.1)
        system.save_result(b.getvalue(), rec.predict(im), "photo")
        d = dbm.get(); d.ensure_fresh()
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        web = webserver.WebApp(None, port, "ego", "pw-3712", d).start()
        auth = "Basic " + base64.b64encode(b"ego:pw-3712").decode()
        get = lambda p: json.loads(urllib.request.urlopen(urllib.request.Request(
            "http://127.0.0.1:%d%s" % (port, p), headers={"Authorization": auth}), timeout=20).read())
        ids = [r["id"] for r in d.query("SELECT id FROM results ORDER BY time")]
        r_old, r_new = get("/api/result/%d" % ids[0]), get("/api/result/%d" % ids[1])
        assert r_old["model_slot"] is None and r_old["model_time"] is None, r_old
        assert r_new["model_slot"] == "model_20261201_143000" and r_new["model_time"] == "2026-12-01 14:30:00", r_new
        last = get("/api/overview")["last"]
        assert last["id"] == ids[1] and last["model_slot"] == "model_20261201_143000", last
        web.stop()
    ''')
