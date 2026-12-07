"""v3.7.11: 辨識紀錄 →「加入訓練照片」: the result's photo is copied (byte for byte) into the chosen class's
training photos, once per class; the result itself is untouched; bad input is refused.

Runs in its own Python with its own EGO_HOME (system.HOME is fixed at import).
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3711.py
"""
import os
import subprocess
import sys
import textwrap

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

BODY = '''
import base64, io, json, os, socket, sys, urllib.error, urllib.request
sys.path.insert(0, %r)
from PIL import Image, ImageDraw
from ego import system, db as dbm, webserver
system.init_folders()
im = Image.new("RGB", (640, 480), (236, 240, 236))
ImageDraw.Draw(im).rectangle((260, 200, 380, 240), fill=(200, 170, 120))
b = io.BytesIO(); im.save(b, "JPEG", quality=85); JPEG = b.getvalue()
res = {"label": "月季花", "conf": 0.36, "found": True, "source": "photo", "bbox": [40, 40, 80, 60], "top": [["月季花", 0.36]],
       "objects": [{"label": "月季花", "conf": 0.36, "box": [40, 40, 80, 60]}, {"label": "黨參", "conf": 0.94, "box": [10, 10, 30, 50]}]}
system.save_result(JPEG, res, "photo")
d = dbm.get(); d.ensure_fresh()
rid = d.one("SELECT id FROM results")["id"]
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
web = webserver.WebApp(None, port, "ego", "pw-3711", d).start()
auth = "Basic " + base64.b64encode(b"ego:pw-3711").decode()

def call(path, body=None, headers=None):
    h = {"Authorization": auth}
    data = None
    if body is not None:
        h.update({"Content-Type": "application/json", "X-Ego": "1"}); data = json.dumps(body).encode()
    h.update(headers or {})
    rq = urllib.request.Request("http://127.0.0.1:%%d%%s" %% (port, path), data=data, headers=h,
                                method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(rq, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")

def photos(label):
    dd = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS[label])
    return sorted(f for f in os.listdir(dd) if f.endswith(".jpg")) if os.path.isdir(dd) else []
'''


def run(tmp_path, body):
    env = dict(os.environ, EGO_HOME=str(tmp_path), EGO_FAKE="1")
    code = BODY % ROOT + textwrap.dedent(body) + "\nweb.stop()\n"
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout


def test_add_copies_the_photo_once_per_class(tmp_path):
    run(tmp_path, '''
        st, r = call("/api/result/%d" % rid)
        assert st == 200 and r["added"] == [], r.get("added")
        st, r = call("/api/result_to_training", {"id": rid, "label": "黨參"})
        assert st == 200 and r["ok"], (st, r)
        names = photos("黨參")
        assert names == [r["name"]] and names[0].startswith("res_") and "_dangshen_" in names[0], names
        assert open(os.path.join(system.DIRS["dataset"], "dangshen", names[0]), "rb").read() == JPEG, "byte for byte"
        st, r = call("/api/result/%d" % rid)
        assert [a["label"] for a in r["added"]] == ["黨參"] and r["state"] == "active" and r["label"] == "月季花"
        row = d.one("SELECT label, state FROM dataset WHERE name = ?", (names[0],))
        assert row["label"] == "黨參" and row["state"] == "active", row
        from ego import model
        assert model.source_of(names[0]) == "photo"
        st, r = call("/api/result_to_training", {"id": rid, "label": "黨參"})
        assert st == 400 and "已經加入過" in r["error"], (st, r)
        assert photos("黨參") == names, "not copied twice"
        st, r = call("/api/result_to_training", {"id": rid, "label": "西洋參"})
        assert st == 200 and len(photos("西洋參")) == 1, "another class is a different choice"
        log = [x["op"] for x in d.query("SELECT op FROM actions")]
        assert log.count("辨識紀錄加入訓練照片") == 2, log
    ''')


def test_after_the_photo_is_removed_it_can_be_added_again(tmp_path):
    run(tmp_path, '''
        st, r = call("/api/result_to_training", {"id": rid, "label": "黨參"})
        n = r["name"]
        assert d.act("photo", "trash", [n]) == 1
        st, r = call("/api/result/%d" % rid)
        assert r["added"] == [], r["added"]
        st, r = call("/api/result_to_training", {"id": rid, "label": "黨參"})
        assert st == 200 and r["name"] != n
    ''')


def test_bad_requests_are_refused(tmp_path):
    run(tmp_path, '''
        for body, code in (({"id": rid, "label": "人參"}, 400), ({"id": str(rid), "label": "黨參"}, 400),
                           ({"id": True, "label": "黨參"}, 400), ({"id": 999999, "label": "黨參"}, 404),
                           ({"id": rid, "label": None}, 400), ({"label": "黨參"}, 400)):
            st, r = call("/api/result_to_training", body)
            assert st == code, (body, st, r)
        st, r = call("/api/result_to_training", {"id": rid, "label": "黨參"}, {"X-Ego": "0"})
        assert st == 403, "not from the page: refused"
        d.act("result", "trash", [str(rid)])
        st, r = call("/api/result_to_training", {"id": rid, "label": "黨參"})
        assert st == 400 and "回收桶" in r["error"], (st, r)
        assert photos("黨參") == [], "nothing was copied"
    ''')


def test_a_result_whose_jpg_points_outside_results_is_refused(tmp_path):
    """the jpg path comes from the index: even if it were changed to point elsewhere, nothing is copied"""
    run(tmp_path, '''
        with open(os.path.join(system.HOME, "secret.jpg"), "wb") as f:
            f.write(JPEG)
        d.con.execute("UPDATE results SET jpg = ? WHERE id = ?", ("results/../secret.jpg", rid)); d.con.commit()
        st, r = call("/api/result_to_training", {"id": rid, "label": "黨參"})
        assert st == 400 and "找不到" in r["error"], (st, r)
        assert photos("黨參") == []
    ''')
