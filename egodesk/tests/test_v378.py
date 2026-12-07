"""v3.7.8: 問題資料 →「標對了，保留」: a photo the person checked and kept is no longer listed as a suspect
(while its label stays), 取消保留 lists it again, 交叉驗證 still counts it, the decision survives a rebuild
of the index tables, and 改標 / 永久刪除 forget it.

Each test runs in its own Python with its own EGO_HOME (system.HOME is fixed at import).
    EGO_FAKE=1 python3 -m pytest -q tests/test_v378.py
"""
import os
import subprocess
import sys
import textwrap

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

PRELUDE = '''
import os, sys, time
sys.path.insert(0, %r)
from PIL import Image
from ego import system, db as dbm
system.init_folders()

def add(label, name, color):
    d = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS[label])
    os.makedirs(d, exist_ok=True)
    Image.new("RGB", (64, 48), color).save(os.path.join(d, name))

add("紅參", "cam_20261130_100000_000_a.jpg", (120, 60, 40))     # looks like 黨參 to the model
add("紅參", "cam_20261130_100001_000_b.jpg", (120, 60, 40))     # fine
add("西洋參", "cam_20261130_100002_000_c.jpg", (230, 220, 190))  # looks like 月季花
d = dbm.get()
d.ensure_fresh()
DIAG = [("cam_20261130_100000_000_a.jpg", "黨參", 0.7, 0.22), ("cam_20261130_100001_000_b.jpg", "紅參", 0.9, 0.9),
        ("cam_20261130_100002_000_c.jpg", "月季花", 0.6, 0.27)]
A, B, C = (x[0] for x in DIAG)

def names(view):
    return sorted(r["name"] for r in d.query("SELECT name FROM %%s" %% view))

def batches(col):
    return sum(r[col] or 0 for r in d.query("SELECT * FROM batches"))
''' % ROOT


def run(tmp_path, body):
    env = dict(os.environ, EGO_HOME=str(tmp_path), EGO_FAKE="1")
    p = subprocess.run([sys.executable, "-c", PRELUDE + textwrap.dedent(body)], env=env, capture_output=True,
                       text=True, timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout


def test_keep_hides_a_suspect_and_unkeep_brings_it_back(tmp_path):
    run(tmp_path, '''
        assert d.save_diagnosis(DIAG, "test") == (2, 0)
        assert names("suspects") == [A, C]
        assert d.act("photo", "keep", [A]) == 1
        assert names("suspects") == [C] and names("kept") == [A]
        assert batches("wrong") == 1, "可疑 (wrong) no longer counts the kept photo"
        assert batches("miss") == 2, "交叉驗證 (miss) still counts what the model gets wrong"
        assert d.save_diagnosis(DIAG, "again") == (1, 1), "a new diagnosis keeps the decision"
        assert names("suspects") == [C]
        log = d.query("SELECT op, n FROM actions ORDER BY id")
        assert {"op": "保留訓練照片（標對了）", "n": 1} in log, log
        assert d.act("photo", "unkeep", [A]) == 1
        assert names("suspects") == [A, C] and names("kept") == []
        assert d.act("photo", "unkeep", [A]) == 0, "nothing to undo twice"
    ''')


def test_relabel_forgets_the_decision(tmp_path):
    run(tmp_path, '''
        d.save_diagnosis(DIAG, "test")
        d.act("photo", "keep", [A])
        assert d.act("photo", "relabel", [A], to="黨參") == 1
        assert names("kept") == [] and d.query("SELECT * FROM reviewed") == []
    ''')


def test_only_active_photos_can_be_kept_and_purge_forgets(tmp_path):
    run(tmp_path, '''
        d.save_diagnosis(DIAG, "test")
        d.act("photo", "disable", [C])
        assert d.act("photo", "keep", [C]) == 0, "a disabled photo is not a suspect: nothing to keep"
        d.act("photo", "enable", [C])
        d.act("photo", "keep", [C])
        d.act("photo", "trash", [C])
        assert names("kept") == [], "a photo in the recycle bin is not listed"
        d.act("photo", "purge", [C])
        assert d.query("SELECT * FROM reviewed") == []
    ''')


def test_decision_survives_rebuilding_the_index(tmp_path):
    """an older database version drops and rebuilds the index tables from the files: reviewed stays"""
    run(tmp_path, '''
        d.save_diagnosis(DIAG, "test")
        d.act("photo", "keep", [A])
        d.con.execute("PRAGMA user_version = 1")
        d.con.commit()
        d.con.close()
        d2 = dbm.DB()
        d2.ensure_fresh()
        assert [r["name"] for r in d2.query("SELECT name FROM reviewed")] == [A]
        d2.save_diagnosis(DIAG, "after rebuild")
        assert sorted(r["name"] for r in d2.query("SELECT name FROM suspects")) == [C]
    ''')


def test_old_views_are_replaced_on_start(tmp_path):
    """a board that ran v3.7.7 has the old suspects view: starting v3.7.8 must use the new one"""
    run(tmp_path, '''
        d.con.execute("DROP VIEW suspects")
        d.con.execute("CREATE VIEW suspects AS SELECT name FROM dataset WHERE pred_label <> label")
        d.con.commit()
        d.con.close()
        d2 = dbm.DB()
        d2.ensure_fresh()
        d2.save_diagnosis(DIAG, "test")
        d2.act("photo", "keep", [A])
        assert sorted(r["name"] for r in d2.query("SELECT name FROM suspects")) == [C]
    ''')


def test_web_act_keep_and_rows_carry_kept(tmp_path):
    """through the web API (same path as MQTT): keep, the folder list marks it, bad input refused"""
    run(tmp_path, '''
        import base64, json, socket, urllib.parse, urllib.request, urllib.error
        from ego import webserver
        d.save_diagnosis(DIAG, "test")
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        web = webserver.WebApp(None, port, "ego", "pw-378", d).start()
        auth = "Basic " + base64.b64encode(b"ego:pw-378").decode()
        def call(path, body=None):
            h = {"Authorization": auth}
            data = None
            if body is not None:
                h.update({"Content-Type": "application/json", "X-Ego": "1"}); data = json.dumps(body).encode()
            rq = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=data, headers=h,
                                        method="POST" if body is not None else "GET")
            try:
                with urllib.request.urlopen(rq, timeout=20) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")
        st, r = call("/api/act", {"kind": "photo", "op": "keep", "keys": [A]})
        assert st == 200 and r["changed"] == 1, (st, r)
        st, r = call("/api/dataset/" + urllib.parse.quote("紅參"))
        kept = {x["name"]: x["kept"] for x in r["rows"]}
        assert kept == {A: 1, B: 0}, kept
        st, r = call("/api/act", {"kind": "photo", "op": "keep", "keys": ["x' OR 1=1 --"]})
        assert st == 200 and r["changed"] == 0
        st, r = call("/api/act", {"kind": "result", "op": "keep", "keys": ["1"]})
        assert st == 400, "only photos can be kept"
        assert names("suspects") == [C]
        web.stop()
    ''')
