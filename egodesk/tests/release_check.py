#!/usr/bin/env python3
"""release_check.py - install the GitHub Release files on a fresh (fake) board and use them.

    EGO_FAKE=1 python3 tests/release_check.py herb_dataset_650.zip model_v3.6.zip

Does what the README tells a new user to do, on an empty EGO_HOME:
  1. unzip both files in training/ (member by member: no absolute paths, no "..", no links)
  2. the real web server (with a password) lists the photos per class and the model
  3. "辨識改用這一代" through /api/act, then the real Recognizer.predict on every photo
  4. a fresh install without a password is not on the network (v3.6.1)
Prints PASS / FAIL per check; exit code 1 when anything failed.
"""
import base64
import json
import os
import shutil
import socket
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []


def expect(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + ("" if ok else "   <- %s" % (detail,)))
    if not ok:
        FAILS.append(name)


def safe_unzip(zpath, dest, top):
    """extract only regular files under `top`/ ; refuse anything else"""
    n = 0
    with zipfile.ZipFile(zpath) as z:
        for i in z.infolist():
            name = i.filename
            mode = i.external_attr >> 16
            parts = name.split("/")
            if (name.startswith("/") or "\\" in name or ".." in parts or ":" in name or parts[0] != top
                    or stat.S_ISLNK(mode)):
                raise ValueError("unsafe member in %s: %r" % (zpath, name))
            if name.endswith("/"):
                continue
            out = os.path.join(dest, *parts)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(i) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
            n += 1
    return n


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main(ds_zip, md_zip):
    ds_zip, md_zip = os.path.abspath(ds_zip), os.path.abspath(md_zip)
    home = tempfile.mkdtemp(prefix="egorel_")
    os.environ["EGO_HOME"] = home
    os.environ.setdefault("EGO_FAKE", "1")
    sys.path.insert(0, os.path.join(HERE, ".."))
    sys.path.insert(0, HERE)
    from ego import db as dbm, model, system, webserver
    import mqtt_harness
    system.init_folders()
    tr = os.path.join(home, "training")
    print("== 1. 解壓縮（照 README：在 training/ 裡）")
    n_ds = safe_unzip(ds_zip, tr, "dataset")
    n_md = safe_unzip(md_zip, tr, "models")
    expect("照片 650 張", n_ds == 650, n_ds)
    expect("模型 2 個檔（.npz、.json）", n_md == 2, n_md)

    print("== 2. 網頁看得到照片和模型")
    ui = mqtt_harness.FakeUI()
    d = dbm.get()
    d.start()
    port = free_port()
    web = webserver.WebApp(ui, port, "ego", "pw-release", d).start()
    auth = "Basic " + base64.b64encode(b"ego:pw-release").decode()

    def api(path, body=None):
        h = {"Authorization": auth}
        data = None
        if body is not None:
            h.update({"Content-Type": "application/json", "X-Ego": "1"})
            data = json.dumps(body).encode()
        rq = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=data, headers=h,
                                    method="POST" if body is not None else "GET")
        with urllib.request.urlopen(rq, timeout=30) as r:
            return json.loads(r.read())

    counts = api("/api/collect")["counts"]
    want = {"紅參": 100, "黨參": 100, "西洋參": 100, "丹參": 100, "玫瑰花": 100, "月季花": 100, "其他": 50}
    expect("每類張數正確", counts == want, counts)
    ms = api("/api/models")["models"]
    expect("模型列表有 1 個模型", len(ms) == 1, ms)
    slot = ms[0]["slot"] if ms else ""
    info = model.load_info(slot) or {}
    expect("模型是第 6 版特徵、238 個特徵、7 類", info.get("feat_ver") == model.FEAT_VER == 6 and info.get("features") == 238
           and len(info.get("classes", [])) == 7, (info.get("feat_ver"), info.get("features"), info.get("classes")))

    print("== 3. 辨識改用這一代，然後辨識每一張")
    r = api("/api/act", {"kind": "model", "op": "use", "keys": [slot]})
    time.sleep(0.3)
    expect("辨識使用中的模型＝這一代", r.get("active_model") == slot and ui.recognizer.active_slot() == slot,
           (r.get("active_model"), ui.recognizer.active_slot()))
    expect("沒有「模型是舊版」的提示", not ui.recognizer.model_problem(), ui.recognizer.model_problem())
    ok = tot = nf = 0
    wrong = []
    for label, path in model.dataset_files():
        res = ui.recognizer.predict(model.load_image(path))
        tot += 1
        if label != "其他" and not res.get("found"):
            nf += 1                       # not learnt either (v3.6): the diagnosis lists it as 找不到藥材
            continue
        hit = res["label"] == label
        ok += hit
        if not hit and len(wrong) < 5:
            wrong.append((os.path.basename(path), label, res["label"]))
    print("     找得到藥材的照片 %d/%d 對；找不到藥材 %d 張（訓練時記的是 %s 張）" % (ok, tot - nf, nf, info.get("no_herb")))
    expect("找得到藥材的照片全部辨識對（訓練用的照片，檢查檔案和程式對得上）", tot == 650 and ok == tot - nf, (ok, tot - nf, wrong))
    expect("找不到藥材的張數＝訓練時的 no_herb", nf == info.get("no_herb"), (nf, info.get("no_herb")))
    web.stop()

    print("== 4. 沒設密碼的新安裝：網頁不對網路開放")
    w2 = webserver.WebApp(ui, free_port(), "ego", "", d).start()
    expect("沒密碼時只開在 127.0.0.1", w2.httpd.socket.getsockname()[0] == "127.0.0.1", w2.httpd.socket.getsockname())
    w2.stop()
    d.stop() if hasattr(d, "stop") else None
    shutil.rmtree(home, ignore_errors=True)
    print()
    print("release_check: %s" % ("PASS" if not FAILS else "FAIL %d: %s" % (len(FAILS), FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
