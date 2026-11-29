# -*- coding: utf-8 -*-
"""
sim_web.py - random simulation of the board + web page, checked against the files.

    EGO_FAKE=1 python3 tests/sim_web.py [steps] [seed] [mqtt]

With "mqtt" (v3.4) a private Mosquitto broker is started and the board answers MQTT too:
page reads and web actions go randomly over HTTP or MQTT, MQTT-only steps (training,
power, record commands) are added, and every check also compares the MQTT answers.

A fake board (temporary ~/herb) runs the real database + web server. Each step does one
random thing a user could do - on the touch screen (save / delete / move photos, save /
delete results, record videos, train, delete a model, even delete a file by hand without
telling anyone) or on the web page (disable / enable / relabel / trash / restore / purge
photos, results, videos, models; switch model). After EVERY step the truth is read
straight from the folders and compared with every API the pages use.
Exit code 0 = all invariants held.
"""
import base64
import io
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter

HOME = tempfile.mkdtemp(prefix="egosim_")
os.environ["EGO_HOME"] = HOME
os.environ.setdefault("EGO_FAKE", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np                      # noqa: E402
from PIL import Image, ImageDraw        # noqa: E402
from ego import db as dbm, model, system, webserver   # noqa: E402

model.USE_HW = False
STEPS = int(sys.argv[1]) if len(sys.argv) > 1 else 300
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
MQTT = len(sys.argv) > 3 and sys.argv[3] == "mqtt"
MQ = None                                # MQTT client (mqtt mode)
BOARD = None
rnd = random.Random(SEED)
rng = np.random.default_rng(SEED)
PORT = 18000 + SEED % 1000
AUTH = "Basic " + base64.b64encode(b"ego:pw").decode()
COL = {"紅參": (110, 45, 30), "黨參": (190, 150, 90), "西洋參": (215, 200, 160), "丹參": (60, 40, 30)}
LABELS = list(system.CLASS_DIRS)


# ---------------------------------------------------------------- fake GUI thread (recognizer lives here)
class Cfg(dict):
    def save(self):
        pass


class FakeUI:
    def __init__(self):
        self.cfg = Cfg({"model": "", "live_learning": False})
        self.recognizer = model.Recognizer(self.cfg)
        from ego import hw
        self.cam = hw.Camera()                    # EGO_FAKE: test picture (remote training photos)
        self.remote = type("R", (), {})()
        self.remote.q = __import__("collections").deque()
        self.remote.rv = type("RV", (), {"heartbeat": lambda s: 1})()
        self.remote.mqtt = type("M", (), {"connected": False})()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            while self.remote.q:
                c = self.remote.q.popleft()
                if callable(c):
                    c()
            time.sleep(0.01)


def jpeg(lab):
    im = Image.new("RGB", (640, 480), (150, 155, 160))
    if lab in COL:
        d = ImageDraw.Draw(im)
        x, y = int(rng.integers(220, 320)), int(rng.integers(180, 240))
        d.ellipse((x, y, x + 95, y + 62), fill=COL[lab])
    b = io.BytesIO()
    im.save(b, "JPEG", quality=80)
    return b.getvalue()


# ---------------------------------------------------------------- HTTP
def http(path, body=None, headers=None, method=None):
    h = {"Authorization": AUTH}
    if body is not None:
        h.update({"Content-Type": "application/json", "X-Ego": "1"})
    h.update(headers or {})
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path), data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get("Content-Type", "").startswith("application/json") else raw)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def mq(method, path, body=None):
    r = MQ.request(method, path, body)
    assert r is not None, ("no MQTT answer", path)
    return r["status"], r.get("data")


def get(path):
    if MQ and rnd.random() < 0.5:                     # the same page read over MQTT
        code, j = mq("GET", path)
    else:
        code, j = http(path)
    assert code == 200, (path, code, j)
    return j


# ---------------------------------------------------------------- truth = the folders
def truth():
    T = system.TRASH
    ds = system.DIRS["dataset"]
    photos = {}
    dup = []

    def put(name, v):
        if name in photos:
            dup.append(name)
        photos[name] = v
    for lab, sub in system.CLASS_DIRS.items():
        for state, d in (("active", os.path.join(ds, sub)), ("disabled", os.path.join(ds, sub, "_disabled"))):
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.endswith(".jpg"):
                        put(f, (lab, state))
        td = os.path.join(T, "training", "dataset", sub)
        for dp, _, fs in os.walk(td):
            for f in fs:
                if f.endswith(".jpg"):
                    put(f.split("~")[0] + (".jpg" if "~" in f else ""), (lab, "trash"))
    res = {"active": set(), "trash": set()}
    for st, root in (("active", system.DIRS["results"]), ("trash", os.path.join(T, "results"))):
        for dp, _, fs in os.walk(root):
            for f in fs:
                if f.endswith(".json"):
                    res[st].add(f)
    vids = {}
    for st, root in (("active", system.DIRS["videos"]), ("trash", os.path.join(T, "videos"))):
        if os.path.isdir(root):
            for f in os.listdir(root):
                if f.endswith(".mjpeg"):
                    vids[f[:-6]] = st
    mods = {}
    for st, root in (("active", system.DIRS["models"]), ("disabled", os.path.join(system.DIRS["models"], "_disabled")),
                     ("trash", os.path.join(T, "training", "models")), ("trash", os.path.join(T, "training", "models", "_disabled"))):
        if os.path.isdir(root):
            for f in os.listdir(root):
                if f.endswith(".npz") and not f.startswith("feature_cache"):
                    mods[f[:-4]] = st
    # every photo must have a name of its own, or pages keyed by name cannot agree with the files
    assert not dup, ("two photos with one name", dup)
    return photos, res, vids, mods


def check(step, what):
    get("/api/rev")                      # any request makes the index catch up with the folders first
    photos, res, vids, mods = truth()
    pc = Counter(s for _, s in photos.values())
    st = get("/api/state")
    c = st["counts"]
    trash_total = pc["trash"] + len(res["trash"]) + sum(1 for s in vids.values() if s == "trash") + \
        sum(1 for s in mods.values() if s == "trash")
    want = {"photos": pc["active"], "disabled": pc["disabled"], "results": len(res["active"]),
            "videos": sum(1 for s in vids.values() if s == "active"),
            "models": sum(1 for s in mods.values() if s != "trash"), "trash": trash_total}
    assert c == want, ("counts", step, what, c, want)
    # every page that shows training photos
    folders = {f["label"]: f for f in get("/api/folders")}
    for lab in LABELS:
        for s in ("active", "disabled", "trash"):
            n = sum(1 for (l, s2) in photos.values() if l == lab and s2 == s)
            assert folders[lab][s] == n, ("folders", step, what, lab, s, folders[lab][s], n)
        for s in ("active", "disabled"):
            d = get("/api/dataset/%s?state=%s" % (urllib.parse.quote(lab), s))
            names = {r["name"] for r in d["rows"]}
            exp = {k for k, (l, s2) in photos.items() if l == lab and s2 == s}
            assert d["total"] == len(exp) and names == exp, ("dataset page", step, what, lab, s, names ^ exp)
            for r in d["rows"]:
                assert os.path.exists(os.path.join(HOME, r["path"])), ("dataset path", r["path"])
        for b in folders[lab]["batches"]:
            bp = get("/api/batch/" + urllib.parse.quote(b["batch"]))
            for r in bp["photos"]:
                assert photos.get(r["name"], (None, None))[1] == r["state"] != "trash", ("batch", step, what, r)
            assert len(bp["photos"]) == b["active"] + b["disabled"], ("batch count", b)
    tl = get("/api/timeline")
    assert sum(b["active"] + b["disabled"] for b in tl["batches"]) == pc["active"] + pc["disabled"], ("timeline", step, what)
    # results
    r = get("/api/results?limit=500")
    assert r["total"] == len(res["active"]), ("results total", step, what, r["total"], len(res["active"]))
    for row in r["rows"]:
        assert row["state"] == "active" and os.path.exists(os.path.join(HOME, row["jpg"])), ("results row", row["jpg"])
    ov = get("/api/overview")
    assert ov["counts"] == c and all(x["state"] == "active" for x in ov["recent"]), ("overview", step, what)
    if ov["last"]:
        assert os.path.exists(os.path.join(HOME, ov["last"]["jpg"])), ("overview last", step)
    # videos, models, recycle bin
    assert {v["name"] for v in get("/api/videos")} == {k for k, s in vids.items() if s == "active"}, ("videos", step, what)
    ml = get("/api/models")
    assert {m["slot"]: m["state"] for m in ml["models"]} == {k: s for k, s in mods.items() if s != "trash"}, \
        ("models", step, what, ml["models"], mods)
    want_active = UI.recognizer.active_slot()
    assert ml["active_model"] == want_active, ("active model", step, what, ml["active_model"], want_active)
    assert sum(m["in_use"] for m in ml["models"]) == (1 if want_active else 0), ("in_use", step, what)
    if want_active:
        assert mods.get(want_active) == "active", ("using a model that is not active", want_active, mods)
    tr = get("/api/trash")
    kinds = Counter(x["kind"] for x in tr)
    assert kinds["photo"] == pc["trash"] and kinds["result"] == len(res["trash"]), ("trash", step, what, kinds)
    for x in tr:
        assert os.path.exists(os.path.join(HOME, x["path"])), ("trash path", x)
    # SQL sees the same
    q = get("/api/sql?q=" + urllib.parse.quote("SELECT COUNT(*) FROM dataset WHERE state = 'active'"))
    assert q["rows"][0][0] == pc["active"], ("sql", step, what)
    if MQ:                                   # MQTT must give exactly the same answers as the web page
        for path in ("/api/state", "/api/folders", "/api/trash", "/api/models", "/api/videos"):
            code, j = mq("GET", path)
            assert code == 200, (path, code)
            h = http(path)[1]
            if path == "/api/state":
                j, h = j["counts"], h["counts"]
            assert j == h, ("MQTT ≠ HTTP", step, what, path)
        ev = MQ.events[-1] if MQ.events else None
        deadline = time.time() + 3                    # the live event catches up within ~1 s
        while (ev is None or ev["counts"] != c) and time.time() < deadline:
            time.sleep(0.1)
            ev = MQ.events[-1] if MQ.events else None
        assert ev and ev["counts"] == c, ("live event", step, what, ev and ev["counts"], c)


# ---------------------------------------------------------------- actions
def rnd_items(path, key, k=3):
    rows = get(path)
    rows = rows.get("rows", rows) if isinstance(rows, dict) else rows
    return [str(r[key]) for r in rnd.sample(rows, min(k, len(rows)))] if rows else []


def act(kind, op, keys, **kw):
    body = dict(kind=kind, op=op, keys=keys, **kw)
    code, j = mq("POST", "/api/act", body) if MQ and rnd.random() < 0.5 else http("/api/act", body)
    assert code in (200, 400), (kind, op, code, j)
    return j


def lcd_capture():
    lab = rnd.choice(LABELS)
    for _ in range(rnd.randint(1, 4)):
        system.save_training(jpeg(lab), lab)
        time.sleep(0.002)
    return "觸控：拍 %s" % lab


def lcd_delete_photos():
    ds = system.DIRS["dataset"]
    fs = [os.path.join(dp, f) for dp, _, x in os.walk(ds) for f in x if f.endswith(".jpg")]
    sel = rnd.sample(fs, min(rnd.randint(1, 3), len(fs)))
    system.move_to_trash(sel)
    return "觸控：刪 %d 張照片" % len(sel)


def lcd_move_photos():
    lab = rnd.choice(LABELS)
    src = [os.path.join(system.DIRS["dataset"], s, f) for s in system.CLASS_DIRS.values()
           if os.path.isdir(os.path.join(system.DIRS["dataset"], s)) for f in os.listdir(os.path.join(system.DIRS["dataset"], s))
           if f.endswith(".jpg")]
    for p in rnd.sample(src, min(2, len(src))):
        dst = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS[lab])
        os.makedirs(dst, exist_ok=True)
        shutil.move(p, system.free_path(os.path.join(dst, os.path.basename(p))))
    system.notify()
    return "觸控：移到 %s" % lab


def legacy_duplicates():
    """photos from older versions / SD imports: the same file name in several places"""
    ds = system.DIRS["dataset"]
    subs = list(system.CLASS_DIRS.values())
    name = rnd.choice(["sd_1.jpg", "cam_20260101_120000_000.jpg", "IMG_0001.jpg"])
    for _ in range(rnd.randint(2, 3)):
        where = rnd.choice(["a", "d", "t"])
        d = os.path.join(ds, rnd.choice(subs))
        if where == "d":
            d = os.path.join(d, "_disabled")
        elif where == "t":
            d = system.trash_path(d)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, name if where != "t" or rnd.random() < .5 else name[:-4] + "~ab12.jpg"), "wb").write(
            jpeg(rnd.choice(LABELS)))
    if rnd.random() < .5:
        system.notify()
    return "舊版同名照片 %s" % name


def by_hand_delete():
    """somebody deletes a file over ssh - nobody calls notify()"""
    ds = system.DIRS["dataset"]
    fs = [os.path.join(dp, f) for dp, _, x in os.walk(ds) for f in x if f.endswith(".jpg")]
    if fs:
        os.remove(rnd.choice(fs))
    return "手動 rm 一張照片（沒通知）"


def lcd_result():
    lab = rnd.choice(list(COL) + [None])
    j = jpeg(lab)
    res = UI.recognizer.predict(Image.open(io.BytesIO(j)))
    system.save_result(j, res, rnd.choice(["photo", "btnc", "mqtt", "web"]))
    time.sleep(1.01)                       # result file names have 1 s resolution
    return "觸控：辨識一張"


def lcd_delete_result():
    items = system.list_results()
    if items:
        system.delete_result(rnd.choice(items))
    return "觸控：刪一筆結果"


def lcd_video():
    name = "clip_%s_%03d" % (time.strftime("%Y%m%d_%H%M%S"), rnd.randint(0, 999))
    os.makedirs(system.DIRS["videos"], exist_ok=True)
    with open(os.path.join(system.DIRS["videos"], name + ".mjpeg"), "wb") as f, \
            open(os.path.join(system.DIRS["videos"], name + ".csv"), "w", encoding="utf-8-sig") as c:
        c.write("frame,t,label,conf,stable,stable_conf\n")
        for k in range(5):
            f.write(jpeg("黨參"))
            c.write("%d,%.1f,黨參,0.9,黨參,0.9\n" % (k, k * 0.2))
    system.notify()
    return "觸控：錄影"


def by_hand_delete_video():
    d = system.DIRS["videos"]
    vs = [f for f in os.listdir(d) if f.endswith(".mjpeg")] if os.path.isdir(d) else []
    if vs:
        v = rnd.choice(vs)
        os.remove(os.path.join(d, v))
        if os.path.exists(os.path.join(d, v[:-6] + ".csv")):
            os.remove(os.path.join(d, v[:-6] + ".csv"))
    return "手動 rm 一部影片"


def lcd_train():
    labs = [l for l, n in Counter(s for s, st in [(v[0], v[1]) for v in truth()[0].values()] if st == "active").items() if n >= 5]
    if len(labs) < 2:
        return "訓練（照片不夠，略過）"
    model.TrainJob(["photo", "video", "web"], labs, 30).run()
    time.sleep(1.01)                       # model slots have 1 s resolution
    return "觸控：訓練新模型"


def lcd_delete_model():
    ms = model.list_models()
    if ms:
        model.delete_model(rnd.choice(ms)[0])
    return "觸控：刪模型"


def web_photo():
    op = rnd.choice(["disable", "enable", "relabel", "trash", "restore", "purge"])
    pool = {"disable": "active", "relabel": rnd.choice(["active", "disabled"]), "enable": "disabled"}.get(op)
    if pool:
        keys = rnd_items("/api/sql?q=" + urllib.parse.quote("SELECT name FROM dataset WHERE state = '%s'" % pool), 0)
        keys = [k for k in keys]
    else:
        keys = [x["key"] for x in get("/api/trash") if x["kind"] == "photo"][:3] if op in ("restore", "purge") else \
            rnd_items("/api/sql?q=" + urllib.parse.quote("SELECT name FROM dataset WHERE state <> 'trash'"), 0)
    if op != "purge" and rnd.random() < 0.3:
        bs = get("/api/timeline")["batches"]
        if bs:
            act("photo", op, [], batch=rnd.choice(bs)["batch"], to=rnd.choice(LABELS))
            return "網頁：整批%s" % op
    act("photo", op, keys, to=rnd.choice(LABELS))
    return "網頁：照片%s %d" % (op, len(keys))


def web_other():
    kind = rnd.choice(["result", "video", "model", "model"])
    op = rnd.choice({"result": ["trash", "restore", "purge"], "video": ["trash", "restore", "purge"],
                     "model": ["disable", "enable", "trash", "restore", "purge", "use"]}[kind])
    trash = [x["key"] for x in get("/api/trash") if x["kind"] == kind]
    if op in ("restore", "purge"):
        keys = trash[:2]
    elif kind == "result":
        keys = rnd_items("/api/results?limit=100", "id", 2)
    elif kind == "video":
        keys = [v["name"] for v in get("/api/videos")][:1]
    else:
        keys = [m["slot"] for m in get("/api/models")["models"]]
        keys = rnd.sample(keys, min(1, len(keys)))
    if op == "use":
        keys = keys[:1] if keys and rnd.random() < 0.8 else [""]
    act(kind, op, keys)
    return "網頁：%s %s" % (kind, op)


def mqtt_train():
    tr = mq("GET", "/api/train")[1]
    if tr["busy"]:
        return "MQTT：訓練中略過"
    bad = rnd.random() < 0.3
    body = {"action": "new", "sources": ["photo"], "classes": LABELS[:2] if not bad else ["不存在"], "epochs": 100}
    code, j = mq("POST", "/api/train", body)
    assert (code == 400) if bad else (code == 200), ("train", code, j)
    for _ in range(600):                          # wait for the model to be written
        if not mq("GET", "/api/train")[1]["busy"]:
            break
        time.sleep(0.1)
    return "MQTT：訓練" + ("（錯誤參數被擋）" if bad else "新模型")


def mqtt_misc():
    n = len(BOARD.power)
    a = rnd.choice(["reboot", "poweroff", "restart"])
    code, j = mq("POST", "/api/power", {"action": a})                      # no confirm -> refused
    assert code == 400, j
    code, j = mq("POST", "/api/power", {"action": a, "confirm": "reboot" if a != "reboot" else "poweroff"})
    assert code == 400, j
    time.sleep(1.7)
    assert len(BOARD.power) == n, "power ran without the right confirm"
    c = rnd.choice(["capture", "video_start", "video_stop", "record_start", "record_stop"])
    k = len(BOARD.ui.cmds)
    assert mq("POST", "/api/cmd", {"cmd": c})[0] == 200
    time.sleep(0.1)
    assert BOARD.ui.cmds[k:] == [{"capture": "web_capture"}.get(c, c)], (c, BOARD.ui.cmds[k:])
    return "MQTT：電源確認＋指令 " + c


OPS_MQTT = [(mqtt_train, 1), (mqtt_misc, 1)]
def post(path, body):
    """a change over HTTP or (mqtt mode) MQTT - same answers either way"""
    return mq("POST", path, body) if MQ and rnd.random() < 0.5 else http(path, body)


def remote_collect():
    """v3.5: training photos from the web page / MQTT (the touch screen's 訓練資料)"""
    lab = rnd.choice(LABELS)
    act = rnd.choice(["shot", "shot", "shot", "burst", "video", "undo", "live"])
    if act == "live":
        code, j = post("/api/collect", {"action": "live", "on": False})
        assert code == 200, j
        return "遠端：即時學習關"
    if act == "undo":
        code, j = post("/api/collect", {"action": "undo"})
        assert code in (200, 400), j                      # 400 = nothing to undo
        return "遠端：復原上一批" + ("" if code == 200 else "（沒有可復原）")
    code, j = post("/api/collect", {"action": act, "label": lab})
    assert code == 200, (act, j)
    if act == "video":
        time.sleep(rnd.uniform(0.4, 1.2))
        assert post("/api/collect", {"action": "stop"})[0] == 200
    t_end = time.time() + 15
    while time.time() < t_end and get("/api/collect")["busy"]:
        time.sleep(0.2)
    assert not get("/api/collect")["busy"], "collect never finished"
    return "遠端：%s %s" % ({"shot": "拍 1 張", "burst": "連拍 10", "video": "錄影擷取（中途停止）"}[act], lab)


def remote_upload():
    lab = rnd.choice(LABELS)
    bad = rnd.random() < 0.3
    if bad:
        b64 = rnd.choice([base64.b64encode(b"<html><script>x</script></html>").decode(), "!!!notbase64", ""])
    else:
        b64 = base64.b64encode(jpeg(lab)).decode()
    code, j = post("/api/upload", {"label": lab, "b64": b64})
    assert (code == 400) if bad else (code == 200 and j["name"].startswith("up_") and "/" not in j["name"]), (code, j)
    return "上傳筆電照片 %s%s" % (lab, "（壞檔被擋）" if bad else "")


def zip_check():
    """the zip download holds exactly the photos the folder has"""
    lab, st = rnd.choice(LABELS), rnd.choice(["active", "disabled"])
    q = "label=%s&state=%s" % (urllib.parse.quote(lab), st)
    code, info = (mq if MQ and rnd.random() < 0.5 else (lambda m, p: http(p)))("GET", "/api/zipinfo?" + q)
    photos = truth()[0]
    want = sum(1 for v in photos.values() if v == (lab, st))
    if want == 0:
        assert code == 404, (code, info)
        return "zip：%s %s 沒有照片" % (lab, st)
    assert code == 200 and info["files"] == want, ("zipinfo", lab, st, info, want)
    names = set()
    for i in range(info["parts"]):
        code, j = http("/api/zip?%s&part=%d" % (q, i))
        assert code == 200, code
        names |= set(zipfile.ZipFile(io.BytesIO(j)).namelist())
    assert len(names) == want, ("zip files", len(names), want)
    return "zip：%s %s %d 張 %d 段" % (lab, st, want, info["parts"])


OPS = [(remote_collect, 3), (remote_upload, 2), (zip_check, 1), (lcd_capture, 6), (lcd_delete_photos, 2), (lcd_move_photos, 1), (legacy_duplicates, 1), (by_hand_delete, 1), (lcd_result, 3),
       (lcd_delete_result, 1), (lcd_video, 1), (by_hand_delete_video, 1), (lcd_train, 1), (lcd_delete_model, 1),
       (web_photo, 6), (web_other, 4)]


if __name__ == "__main__":
    system.init_folders() if hasattr(system, "init_folders") else None
    DB = dbm.get()
    DB.start()
    if MQTT:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import mqtt_harness as H
        AUTH = "Basic " + base64.b64encode(("%s:%s" % (H.USER, H.PASSWORD)).encode()).decode()
        BROKER = H.Broker()
        BOARD = H.Board(BROKER, web_port=PORT)
        UI, web, MQ = BOARD.ui, BOARD.web, H.Client(BROKER)
        UI.cfg["live_learning"] = False      # model files must not change behind the checks
        assert MQ.ok, "test client cannot log in"
        OPS = OPS + OPS_MQTT
    else:
        UI = FakeUI()
        web = webserver.WebApp(UI, PORT, "ego", "pw", DB, host="127.0.0.1").start()
        web.time_hook = lambda t: None
    for lab in list(COL) + ["其他"]:
        for _ in range(6):
            system.save_training(jpeg(lab), lab)
    model.TrainJob(["photo"], list(COL) + ["其他"], 30).run()
    time.sleep(1.01)
    check(0, "起始")
    hist = Counter()
    t0 = time.time()
    funcs, weights = zip(*OPS)
    for step in range(1, STEPS + 1):
        f = rnd.choices(funcs, weights)[0]
        what = f()
        hist[f.__name__] += 1
        try:
            check(step, what)
        except AssertionError as e:
            print("FAIL at step %d (%s): %s" % (step, what, e))
            print("home:", HOME)
            sys.exit(1)
    print("PASS %d steps in %.0f s, seed %d%s" % (STEPS, time.time() - t0, SEED, "（含 MQTT）" if MQTT else ""))
    print("  " + "  ".join("%s×%d" % kv for kv in sorted(hist.items())))
    if MQTT:
        MQ.stop()
        BOARD.stop()
        BROKER.stop()
    else:
        web.stop()
    shutil.rmtree(HOME, ignore_errors=True)
