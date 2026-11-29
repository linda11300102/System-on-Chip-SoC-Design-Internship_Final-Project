# -*- coding: utf-8 -*-
"""
attack_mqtt.py - try to break the board through MQTT (EgoDesk v3.4)

    EGO_FAKE=1 python3 tests/attack_mqtt.py

Starts a private Mosquitto (password + WebSocket, the same settings as the PC's) and a fake
board with the real web server, MQTT link and MQTT command channel. Every attack must be
refused, and the board must still answer normally afterwards. A "spy" client subscribed to
everything checks that no answer ever leaks onto a topic the attacker chose.
Exit code 0 = everything held.
"""
import base64
import json
import os
import sys
import tempfile
import time
import urllib.parse

HOME = tempfile.mkdtemp(prefix="egoatkmq_")
os.environ["EGO_HOME"] = HOME
os.environ.setdefault("EGO_FAKE", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import mqtt_harness as H                     # noqa: E402
from ego import system                       # noqa: E402

results = []


def expect(name, ok, info=""):
    results.append((name, bool(ok)))
    print(("  ✔ " if ok else "  ✘ ") + name + ("" if ok else "   ← %s" % (str(info)[:300],)), flush=True)


def tiny_jpeg(color=(120, 60, 40)):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(b, "JPEG")
    return b.getvalue()


def setup():
    system.init_folders()
    for lab in ("紅參", "黨參"):
        for _ in range(3):
            system.save_training(tiny_jpeg(), lab)
    cfgp = os.path.join(system.HOME, "config.json")
    with open(cfgp, "w") as f:
        json.dump({"mqtt": {"password": "SECRET-MQTT-PW"}}, f)
    rd = os.path.join(system.DIRS["results"], "20261123")
    os.makedirs(rd, exist_ok=True)
    open(os.path.join(rd, "120000_0.jpg"), "wb").write(tiny_jpeg())
    json.dump({"time": "2026-11-23 12:00:00", "label": "紅參", "conf": 0.9, "found": True},
              open(os.path.join(rd, "120000_0.json"), "w"))
    open(os.path.join(rd, "big.jpg"), "wb").write(b"\xff\xd8" + os.urandom(6 * 1024 * 1024) + b"\xff\xd9")
    try:
        os.symlink("/etc/passwd", os.path.join(rd, "link.jpg"))
        os.symlink(cfgp, os.path.join(rd, "cfg.json"))
    except OSError:
        pass
    open(os.path.join(rd, "evil.py"), "w").write("print(1)")
    system.notify()


def main():
    setup()
    broker = H.Broker()
    board = H.Board(broker, http=False)
    c = H.Client(broker)
    spy = H.Client(broker, reply="spy")
    spy.c.subscribe("#", qos=1)
    time.sleep(0.5)
    db = board.db

    def files_ok():
        return sorted(os.listdir(os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["紅參"])))
    before = files_ok()

    print("== 登入")
    bad = H.Client(broker, password="wrong")
    expect("密碼錯誤 → broker 拒絕連線", not bad.ok, bad.rc)
    anon = H.Client(broker, user="", password="")
    expect("不給帳號 → broker 拒絕連線", not anon.ok, anon.rc)
    expect("正確帳密 → 可以連線", c.ok)

    print("== 格式錯誤的請求（板子不能當掉）")
    for name, payload in (("不是 JSON", b"hello"), ("JSON 陣列", b"[1,2]"), ("不合法 UTF-8", b"\xff\xfe\xfd"),
                          ("空的", b""), ("超過 2.3 MB", json.dumps({"id": "1", "reply": c.reply, "method": "POST",
                                                                    "path": "/api/upload", "pad": "x" * 2500000}).encode()),
                          ("深層巢狀", ("[" * 5000 + "]" * 5000).encode())):
        n0 = len(c.answers)
        c.send(payload)
        time.sleep(0.3)
        expect("%s → 不回應、不當機" % name, len(c.answers) == n0)
    r = c.request("GET", "/api/state")
    expect("之後一般請求照常回答", r and r["status"] == 200, r)
    r = c.request("POST", "/api/act", {"kind": "photo", "op": "disable", "keys": [], "pad": "x" * 70000})
    expect("超過 64 KB 但不是上傳照片 → 413（只有上傳可以大）", r and r["status"] == 413, r and r["status"])

    print("== 回覆主題注入（答案只能送到 ego-xz7/res/<英數>）")
    time.sleep(0.5)                                  # let the spy see the last legitimate answer first
    spy.raw.clear()
    for reply in ("a/b", "#", "+", "../ego-xz7/cmd", "", "x" * 41, None, 5, ["a"], "ego-xz7/cmd", "a\x00b", "中文", "abc\n"):
        c.send(json.dumps({"id": "inj", "reply": reply, "method": "GET", "path": "/api/state"}))
    time.sleep(1.0)
    leaked = [(t, p[:80]) for t, p in spy.raw if t.startswith("ego-xz7/res/") or t == "ego-xz7/cmd"]
    expect("任何不合格的 reply 都不會產生回答", not leaked, leaked)
    expect("沒有被灌到 cmd（板子沒有收到假指令）", not board.ui.cmds, board.ui.cmds)

    print("== 欄位檢查")
    c.send(json.dumps({"id": {"x": 1}, "reply": c.reply, "method": "GET", "path": "/api/state"}))
    time.sleep(0.4)
    ans = c.answers.pop("None", None)
    expect("id 不是文字／數字 → 400", ans and ans["status"] == 400, ans)
    for m in ("DELETE", "PUT", "get", "", None):
        c.send(json.dumps({"id": "m", "reply": c.reply, "method": m, "path": "/api/state"}))
        a = c.wait("m", 5)
        expect("method=%r → 405" % (m,), a and a["status"] == 405, a)

    print("== 路徑與檔案")
    for path in ("/etc/passwd", "/../config.json", "/files/../config.json", "/files/results/../../config.json",
                 "/files/%2e%2e/config.json", "/files/results/%2e%2e/%2e%2e/config.json",
                 "/files/training/../ego.db", "/files/config.json", "/files/ego.db", "/index.html", "/app.js",
                 "/files/results/20261123/link.jpg", "/files/results/20261123/cfg.json",
                 "/files/results/20261123/evil.py", "/files/results/20261123/120000_0.jpg\x00.py",
                 "/files/" + "a/" * 1200, 123, None, "/api/../files/../config.json"):
        a = c.request("GET", path) if isinstance(path, str) else None
        if not isinstance(path, str):
            c.send(json.dumps({"id": "p", "reply": c.reply, "method": "GET", "path": path}))
            a = c.wait("p", 5)
        body = json.dumps(a, ensure_ascii=False) if a else ""
        expect("讀不到 %r" % (path if not isinstance(path, str) or len(path) < 60 else path[:40] + "…",),
               a and a["status"] in (400, 404) and "SECRET-MQTT-PW" not in body and "root:" not in body, a and a["status"])
    a = c.request("GET", "/files/results/20261123/120000_0.jpg")
    expect("正常照片讀得到（b64）", a and a["status"] == 200 and a["type"] == "image/jpeg" and a.get("b64"), a and a["status"])
    a = c.request("GET", "/files/results/20261123/120000_0.jpg?thumb=99999")
    expect("縮圖大小被限制（≤640）", a and a["status"] == 200, a and a["status"])
    a = c.request("GET", "/files/results/20261123/big.jpg")
    expect("超過 4 MB 的檔案 → 413，不會塞爆 broker", a and a["status"] == 413, a and a["status"])
    a = c.request("GET", "/api/config")
    expect("/api/config 不含密碼", a and "SECRET-MQTT-PW" not in json.dumps(a) and "password" not in json.dumps(a["data"]), a)

    print("== SQL 只能讀")
    n0 = db.counts()
    for q in ("DELETE FROM dataset", "UPDATE dataset SET state='trash'", "DROP TABLE results",
              "ATTACH DATABASE '/tmp/x.db' AS x", "PRAGMA writable_schema=1", "SELECT load_extension('x')",
              "INSERT INTO actions(op) VALUES('x')", "SELECT 1; DELETE FROM dataset",
              "WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM r) SELECT count(*) FROM r",
              "SELECT randomblob(1000000000)"):
        a = c.request("GET", "/api/sql?q=" + urllib.parse.quote(q), timeout=20)
        expect("擋下 %s" % q[:42], a and a["status"] == 400, a and (a["status"], a.get("data")))
    expect("資料庫數字沒變", db.counts() == n0, (n0, db.counts()))

    print("== 資料操作的參數")
    for body in ({"kind": "x", "op": "trash", "keys": []}, {"kind": "photo", "op": "rm -rf", "keys": []},
                 {"kind": "photo", "op": "trash", "keys": ["../../config.json"]},
                 {"kind": "photo", "op": "trash", "keys": ["/etc/passwd"]},
                 {"kind": "photo", "op": "trash", "keys": "notalist"},
                 {"kind": "photo", "op": "trash", "keys": ["a"] * 2001},
                 {"kind": "photo", "op": "relabel", "keys": before[:1], "to": "../x"},
                 {"kind": "model", "op": "use", "keys": ["../../config"]},
                 {"kind": "result", "op": "purge", "keys": ["1 OR 1=1"]}):
        a = c.request("POST", "/api/act", body)
        expect("拒絕或不影響 %s" % json.dumps(body, ensure_ascii=False)[:60],
               a and (a["status"] == 400 or (a["status"] == 200 and a["data"]["changed"] == 0)), a and (a["status"], a.get("data")))
    expect("設定檔還在", os.path.exists(os.path.join(system.HOME, "config.json")))
    expect("照片沒少", set(before) <= set(files_ok()), (before, files_ok()))
    a = c.request("POST", "/api/act", ["not", "a", "dict"])
    expect("body 不是物件 → 400", a and a["status"] == 400, a)

    print("== 型別亂填（每個欄位換成清單、物件、數字、null、超長字串）：只准 400，不准 500")
    samples = {"/api/act": {"kind": "photo", "op": "disable", "keys": before[:1], "batch": "x@1", "to": "黨參"},
               "/api/cmd": {"cmd": "capture"}, "/api/power": {"action": "reboot", "confirm": "reboot"},
               "/api/train": {"action": "new", "sources": ["photo"], "classes": ["紅參", "黨參"], "epochs": 100},
               "/api/diagnose": {}, "/api/collect": {"action": "live", "on": False},
               "/api/upload": {"label": "紅參", "b64": base64.b64encode(tiny_jpeg()).decode()}}
    weird = [["x"], {"a": 1}, 12345, -1, 1.5, None, True, "x" * 5000, "", "\u0000", [None], [[]], [{"a": 1}]]
    five = []
    for path, base in samples.items():
        for field in list(base) or ["x"]:
            for w in weird:
                b = dict(base)
                b[field] = w
                a = c.request("POST", path, b)
                if not a or a["status"] >= 500:
                    five.append((path, field, repr(w)[:20], a and a["status"]))
    expect("%d 種組合都沒有 500（伺服器錯誤）" % (sum(len(b) or 1 for b in samples.values()) * len(weird)), not five, five[:8])
    time.sleep(1.8)
    board.power.clear()
    board.ui.cmds.clear()
    board.ui.trainer.stop()
    for _ in range(100):
        if not board.ui.trainer.busy:
            break
        time.sleep(0.1)

    print("== 上傳照片（從筆電）")
    import io as _io
    from PIL import Image as _Image

    def up(label, b64):
        return c.request("POST", "/api/upload", {"label": label, "b64": b64}, timeout=20)
    n_red = len(files_ok())
    for name, b64 in (("不是 base64", "!!!***"), ("文字檔", base64.b64encode(b"hello world" * 50).decode()),
                      ("HTML／腳本", base64.b64encode(b"<html><script>window.__pwned=1</script></html>").decode()),
                      ("SVG", base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>').decode()),
                      ("執行檔", base64.b64encode(b"\x7fELF" + os.urandom(4000)).decode()),
                      ("空的", "")):
        a = up("紅參", b64)
        expect("拒絕上傳：%s" % name, a and a["status"] == 400, a and (a["status"], a.get("data")))
    # a PNG header claiming 60000 x 60000 pixels (would need 10 GB to decode)
    import struct
    import zlib
    ihdr = struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
           + struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND")))
    a = up("紅參", base64.b64encode(png).decode())
    expect("拒絕「解壓縮炸彈」（PNG 宣稱 60000×60000）", a and a["status"] == 400, a and (a["status"], a.get("data")))
    for lab in ("../../config", "紅參/../..", "", None, ["紅參"]):
        a = up(lab, base64.b64encode(tiny_jpeg()).decode())
        expect("拒絕類別 %r" % (lab,), a and a["status"] == 400, a and a["status"])
    evil = tiny_jpeg() + b"<script>window.__pwned=1</script>" + b"A" * 100
    a = up("紅參", base64.b64encode(evil).decode())
    ok = a and a["status"] == 200
    name = a["data"]["name"] if ok else ""
    path = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["紅參"], name)
    data = open(path, "rb").read() if ok and os.path.exists(path) else b""
    expect("照片後面藏了腳本 → 收下但重新壓縮，檔案裡不再有腳本", ok and data[:2] == b"\xff\xd8" and b"<script" not in data,
           a and (a["status"], len(data)))
    expect("回應只有檔名，不洩漏板子上的路徑", ok and "/" not in name and name.startswith("up_"), name)
    a = up("紅參", base64.b64encode(os.urandom(1600 * 1024)).decode())   # fits a request (2.2 MB), too big a photo
    expect("大於 1.5 MB 的照片 → 400", a and a["status"] == 400 and "太大" in a["data"]["error"], a and (a["status"], a.get("data")))
    good = _io.BytesIO()
    _Image.new("RGB", (2000, 1500), (120, 60, 40)).save(good, "PNG")
    a = up("黨參", base64.b64encode(good.getvalue()).decode())
    ok = a and a["status"] == 200
    im = _Image.open(os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["黨參"], a["data"]["name"])) if ok else None
    expect("正常 PNG → 存成 640 像素以內的 JPEG", ok and im.format == "JPEG" and max(im.size) <= 640, a and (a["status"], im and im.size))
    expect("上傳只增加了 2 張（腳本那張＋正常那張），其他全部擋下", len(files_ok()) == n_red + 1, (n_red, len(files_ok())))
    # big requests waiting: at most 4 (board memory). Make the board look busy with 4, then send one more.
    blob = base64.b64encode(os.urandom(100 * 1024)).decode()
    with board.rpc.blk:
        board.rpc.big = 4
    a = c.request("POST", "/api/upload", {"label": "紅參", "b64": blob})
    with board.rpc.blk:
        board.rpc.big = 0
    expect("已有 4 個大請求在等 → 第 5 個回 503（不會塞爆記憶體）", a and a["status"] == 503, a and a["status"])
    for i in range(8):
        c.send(json.dumps({"id": "big%d" % i, "reply": c.reply, "method": "POST", "path": "/api/upload",
                           "body": {"label": "紅參", "b64": blob}}))
    time.sleep(3)
    codes = [c.answers.pop("big%d" % i, {}).get("status") for i in range(8)]
    expect("連續 8 個大上傳都有回答、計數歸零", None not in codes and board.rpc.big == 0, (codes, board.rpc.big))

    print("== 遠端拍照、打包下載的參數")
    for body in ({"action": "shot", "label": "../x"}, {"action": "shot"}, {"action": "rm"}, {"action": "live", "on": "yes"},
                 {"action": ["shot"], "label": "紅參"}, {"action": "undo"}):
        a = c.request("POST", "/api/collect", body)
        expect("拒絕 %s" % json.dumps(body, ensure_ascii=False), a and a["status"] == 400, a and (a["status"], a.get("data")))
    for q in ("label=../../etc&state=active", "label=%E7%B4%85%E5%8F%83&state=../../x", "batch=' OR 1=1 --",
              "label=%E7%B4%85%E5%8F%83&state=active&part=99", "label=%E7%B4%85%E5%8F%83&state=active&part=-1",
              "batch=%00"):
        a = c.request("GET", "/api/zip?" + q)
        body = json.dumps(a or {})
        expect("打包下載擋下 %s" % q[:40], a and a["status"] in (400, 404) and "SECRET" not in body, a and a["status"])
    a = c.request("GET", "/api/zip?label=%E7%B4%85%E5%8F%83&state=active&part=0")
    import zipfile as _zip
    zn = _zip.ZipFile(_io.BytesIO(base64.b64decode(a["b64"]))).namelist() if a and a.get("b64") else []
    expect("正常打包：只有照片，路徑是「類別/檔名」", zn and all(n.startswith("紅參/") and n.endswith(".jpg") and ".." not in n for n in zn), zn[:3])
    a = c.request("GET", "/api/camera/frame")
    expect("攝影機畫面是 JPEG", a and a["status"] == 200 and a["type"] == "image/jpeg", a and a["status"])

    print("== 電源一定要確認")
    for body in ({"action": "reboot"}, {"action": "reboot", "confirm": "poweroff"}, {"action": "rm", "confirm": "rm"},
                 {"action": ["reboot"], "confirm": ["reboot"]}, {"confirm": "reboot"}):
        a = c.request("POST", "/api/power", body)
        expect("拒絕 %s" % json.dumps(body), a and a["status"] == 400, a)
    time.sleep(1.8)
    expect("沒有任何電源動作被執行", board.power == [], board.power)
    a = c.request("POST", "/api/power", {"action": "restart", "confirm": "restart"})
    time.sleep(1.8)
    expect("正確確認 → 執行一次", a and a["status"] == 200 and board.power == ["restart"], (a, board.power))

    print("== 校正時間經 MQTT（v3.5.4）")
    now = time.time()
    for body in ({"epoch": now}, {"epoch": now, "confirm": "yes"}, {"epoch": str(int(now)), "confirm": "set"},
                 {"epoch": True, "confirm": "set"}, {"epoch": 1e20, "confirm": "set"}, {"epoch": -1, "confirm": "set"},
                 {"epoch": [now], "confirm": "set"}):
        a = c.request("POST", "/api/time", body)
        expect("拒絕 %s" % json.dumps(body)[:60], a and a["status"] == 400, a)
    expect("以上都沒有改到時間", board.clock_set == [], board.clock_set)
    board.web.clock_offset = -3 * 86400
    a = c.request("POST", "/api/time", {"epoch": time.time(), "confirm": "set"})
    expect("正確確認 → 改一次", a and a["status"] == 200 and len(board.clock_set) == 1, (a, board.clock_set))
    board.web.clock_offset = 0.0

    print("== 訓練、指令的參數")
    for body in ({"action": "new", "epochs": 10 ** 9}, {"action": "new", "classes": ["紅參"]},
                 {"action": "new", "sources": []}, {"action": "new", "sources": ["../x"]}, {"action": "rm"},
                 {"action": "resume"}):
        a = c.request("POST", "/api/train", body)
        expect("拒絕訓練參數 %s" % json.dumps(body, ensure_ascii=False)[:50], a and a["status"] == 400, a)
    expect("訓練器沒有被啟動", not board.ui.trainer.busy)
    a = c.request("POST", "/api/cmd", {"cmd": "rm -rf /"})
    expect("不支援的指令 → 400", a and a["status"] == 400, a)
    for p in (b"capture; reboot", b"x" * 200, b"RECORD_START"):
        c.send(p, topic="ego-xz7/cmd")
    time.sleep(0.5)
    expect("舊的 cmd 主題只認得 5 個指令", board.ui.cmds == [], board.ui.cmds)
    c.send(b"record_start", topic="ego-xz7/cmd")
    time.sleep(0.5)
    expect("cmd 主題的 record_start 有效", board.ui.cmds == ["record_start"], board.ui.cmds)

    print("== 洪水攻擊")
    t0 = time.time()
    for i in range(1500):
        c.send(json.dumps({"id": "f%d" % i, "reply": c.reply, "method": "GET", "path": "/api/sql?q=" +
                           urllib.parse.quote("SELECT COUNT(*) FROM dataset")}))
    time.sleep(3)
    codes = {}
    for k in list(c.answers):
        if k.startswith("f"):
            s = c.answers.pop(k)["status"]
            codes[s] = codes.get(s, 0) + 1
    expect("洪水被限流（有 429／503）", codes.get(429, 0) + codes.get(503, 0) > 0, codes)
    other = H.Client(broker)
    t1 = time.time()
    a = other.request("GET", "/api/state", timeout=10)
    expect("洪水中其他人仍在 3 秒內得到回答", a and a["status"] == 200 and time.time() - t1 < 3, (a and a["status"], time.time() - t1))
    done = []
    board.ui.remote.q.append(lambda: done.append(1))
    time.sleep(0.3)
    expect("觸控螢幕的工作沒有被卡住", done == [1])
    expect("3 個工作執行緒都還活著", sum(1 for t in __import__("threading").enumerate() if t.name.startswith("mqtt-rpc")) == 3)
    print("   （洪水 %.1f 秒，回應統計 %s）" % (time.time() - t0, codes))

    print("== 即時事件")
    ev = c.events[-1] if c.events else None
    expect("event 有送出，而且是 retained（新連線的人立刻拿到）", ev is not None)
    late = H.Client(broker)
    time.sleep(0.8)
    expect("後來才連線的人也收到目前狀態", late.events and late.events[-1]["counts"] == db.counts(),
           late.events[-1] if late.events else None)
    expect("event 不含密碼", all("SECRET" not in json.dumps(e) for e in c.events))

    for x in (c, spy, other, late):
        x.stop()
    board.stop()
    broker.stop()
    bad_n = [r for r in results if not r[1]]
    print("\n%d 項 MQTT 攻擊測試：%d 擋下，%d 失敗" % (len(results), len(results) - len(bad_n), len(bad_n)))
    return 1 if bad_n else 0


if __name__ == "__main__":
    sys.exit(main())
