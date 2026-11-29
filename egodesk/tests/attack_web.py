# -*- coding: utf-8 -*-
"""
attack_web.py - attack tests for the board web server. Run before every release:

    EGO_FAKE=1 python3 tests/attack_web.py

A fake board with booby-trapped data (file names and labels that contain HTML / script,
a symlink to /etc/passwd, the MQTT password in config.json) is served; then every
attack below must be refused. Exit code 0 = all refused. With --serve it keeps the server
running for the browser XSS test (tests/xss_check.js).
"""
import base64
import io
import json
import os
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

HOME = tempfile.mkdtemp(prefix="egoatk_")
os.environ["EGO_HOME"] = HOME
os.environ.setdefault("EGO_FAKE", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image                     # noqa: E402
from ego import db as dbm, model, system, webserver   # noqa: E402

model.USE_HW = False
PORT = 18890
GOOD = "Basic " + base64.b64encode(b"ego:s3cret").decode()
XSS = '"><img src=x onerror=window.__pwned=1>'


def jpg():
    b = io.BytesIO()
    Image.new("RGB", (64, 48), (120, 60, 40)).save(b, "JPEG")
    return b.getvalue()


def setup():
    system.init_folders()
    json.dump({"mqtt": {"host": "192.168.10.1", "user": "ego", "password": "s3cret"}},
              open(os.path.join(HOME, "config.json"), "w"))
    d = os.path.join(system.DIRS["dataset"], "redginseng")
    os.makedirs(d, exist_ok=True)
    for i in range(6):
        open(os.path.join(d, "cam_20261122_120000_%03d.jpg" % i), "wb").write(jpg())
    open(os.path.join(d, "cam_20261122_120001_x%s.jpg" % XSS.replace("/", "")), "wb").write(jpg())
    rd = os.path.join(system.DIRS["results"], "20261122")
    os.makedirs(rd, exist_ok=True)
    open(os.path.join(rd, "120000_x.jpg"), "wb").write(jpg())
    json.dump({"time": "2026-11-22 12:00:00", "label": "<script>window.__pwned=2</script>" + XSS, "conf": 0.9,
               "source": XSS, "model": XSS, "bbox": [1, 2, 30, 40], "found": True, "crop": [0, 0, 48],
               "top": [[XSS, 0.9]], "objects": [{"label": XSS, "conf": 0.9, "box": [1, 2, 30, 40]}]},
              open(os.path.join(rd, "120000_x.json"), "w"))
    os.symlink("/etc/passwd", os.path.join(rd, "evil.jpg"))
    os.symlink(os.path.join(HOME, "config.json"), os.path.join(rd, "cfg.json"))
    vd = system.DIRS["videos"]
    os.makedirs(vd, exist_ok=True)
    open(os.path.join(vd, "clip_<b>x<b>.mjpeg"), "wb").write(jpg() * 3)
    open(os.path.join(vd, "clip_<b>x<b>.csv"), "w").write("frame,t,label,conf,stable,stable_conf\n0,0,%s,0.9,%s,0.9\n" %
                                                           (XSS.replace(",", ""), "<i>x</i>"))


def req(path, method="GET", body=None, headers=None, auth=GOOD, raw_path=False):
    h = {}
    if auth:
        h["Authorization"] = auth
    h.update(headers or {})
    if raw_path:                                 # send the path exactly as written (no normalising)
        s = socket.create_connection(("127.0.0.1", PORT), timeout=10)
        hdr = "".join("%s: %s\r\n" % kv for kv in h.items())
        s.sendall(("%s %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n%sConnection: close\r\n\r\n" % (method, path, PORT, hdr)).encode())
        data = b""
        while True:
            c = s.recv(65536)
            if not c:
                break
            data += c
        s.close()
        code = int(data.split(b" ", 2)[1])
        return code, data.split(b"\r\n\r\n", 1)[-1]
    data = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else None)
    r = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path), data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


JS = {"Content-Type": "application/json", "X-Ego": "1"}
results = []


def expect(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("  PASS " if ok else "  FAIL ") + name + ("" if ok else "  -> " + str(detail)[:200]))


def run():
    print("== 登入")
    c = req("/api/state", auth=None)
    expect("沒帳密 -> 401", c[0] == 401, c[0])
    c = req("/", auth=None)
    expect("首頁沒帳密 -> 401", c[0] == 401, c[0])
    c = req("/api/state", auth="Basic " + base64.b64encode(b"ego:wrong").decode())
    expect("錯誤密碼 -> 401", c[0] == 401, c[0])
    c = req("/api/state", auth="Basic !!!notbase64")
    expect("壞掉的 Authorization -> 401", c[0] == 401, c[0])
    c = req("/api/state", auth="Basic " + base64.b64encode(b"ego").decode())
    expect("沒冒號的帳密 -> 401", c[0] == 401, c[0])

    print("== 讀檔（路徑穿越、敏感檔）")
    for p in ["/files/config.json", "/files/ego.db", "/files/../config.json", "/files/results/../config.json",
              "/files/results/../../../../etc/passwd", "/files/results/..%2f..%2fconfig.json",
              "/files/results/%2e%2e/config.json", "/files/%2e%2e/%2e%2e/etc/passwd", "/files//etc/passwd",
              "/files/results/20261122/evil.jpg", "/files/results/20261122/cfg.json", "/files/_trash/../config.json",
              "/files/touch_cal.json", "/files/.thumbs/x.jpg", "/files/results/20261122/120000_x.json%00.jpg",
              "/..%2fego%2fdb.py", "/../ego/db.py", "/app.js/../../ego/db.py", "/files/results\\..\\config.json"]:
        code, body = req(p, raw_path=True)
        leak = b"s3cret" in body or b"root:" in body or b"SQLite format" in body
        expect("GET %s -> 拒絕" % p, code in (400, 404) and not leak, (code, body[:80]))
    code, body, _ = req("/files/results/20261122/120000_x.jpg")
    expect("正常照片可讀", code == 200 and body[:2] == b"\xff\xd8", code)
    code, body, _ = req("/files/results/20261122/120000_x.jpg?thumb=999999")
    expect("縮圖尺寸被限制", code == 200, code)
    code, body, _ = req("/files/results/20261122/120000_x.jpg?thumb=abc")
    expect("縮圖參數亂填不會 500", code == 200, code)

    print("== 改資料（CSRF、格式）")
    body = {"kind": "photo", "op": "disable", "keys": ["cam_20261122_120000_000.jpg"]}
    c = req("/api/act", "POST", body, {"Content-Type": "application/json"})
    expect("沒有 X-Ego 標頭 -> 403", c[0] == 403, c[0])
    c = req("/api/act", "POST", body, {"Content-Type": "text/plain", "X-Ego": "1"})
    expect("text/plain（表單 CSRF）-> 403", c[0] == 403, c[0])
    c = req("/api/act", "POST", body, dict(JS, Origin="http://evil.example"))
    expect("別的網站 Origin -> 403", c[0] == 403, c[0])
    c = req("/api/act", "POST", body, dict(JS, Referer="http://evil.example/x"))
    expect("別的網站 Referer -> 403", c[0] == 403, c[0])
    c = req("/api/act", "POST", body, JS, auth=None)
    expect("沒登入 POST -> 401", c[0] == 401, c[0])
    c = req("/api/act", "POST", b"x" * (70 * 1024), JS)
    expect("超大 body -> 413", c[0] == 413, c[0])
    try:                       # the board answers 413 without reading 2.3 MB; the sender may see the pipe close
        c = req("/api/upload", "POST", b"x" * (2300 * 1024), JS)
    except Exception as e:
        c = ("refused", str(e)[:60])
    expect("上傳也有上限：超過 2.2 MB -> 413／不收", c[0] in (413, "refused"), c)
    c = req("/api/upload", "POST", json.dumps({"label": "紅參", "b64": "PGh0bWw+"}).encode(), dict(JS, Origin="http://evil.example"))
    expect("別的網站叫你上傳 -> 403", c[0] == 403, c[0])
    c = req("/api/upload", "POST", json.dumps({"label": "紅參", "b64": "PGh0bWw+PHNjcmlwdD4="}).encode(), JS)
    expect("上傳不是照片的東西 -> 400", c[0] == 400, c[0])
    c = req("/api/zip?label=..%2F..&state=active", "GET")
    expect("打包下載的路徑穿越 -> 404", c[0] == 404, c[0])
    c = req("/api/act", "POST", b"{not json", JS)
    expect("壞 JSON -> 400", c[0] == 400, c[0])

    print("== 校正時間（v3.5.4：會改板子的系統時間，所以和電源一樣嚴格）")
    now = time.time()
    for body in ({"epoch": now}, {"epoch": now, "confirm": "yes"}, {"epoch": str(int(now)), "confirm": "set"},
                 {"epoch": True, "confirm": "set"}, {"epoch": [now], "confirm": "set"}, {"epoch": None, "confirm": "set"},
                 {"epoch": 0, "confirm": "set"}, {"epoch": -1, "confirm": "set"}, {"epoch": 1e20, "confirm": "set"},
                 {"epoch": 946684800, "confirm": "set"}, {"epoch": 4102444801, "confirm": "set"},
                 {"confirm": "set"}, {"epoch": "@0; rm -rf /", "confirm": "set"}):
        c = req("/api/time", "POST", body, JS)
        expect("拒絕 %s" % json.dumps(body)[:60], c[0] == 400, (c[0], c[1][:80]))
    for raw in (b'{"epoch": NaN, "confirm": "set"}', b'{"epoch": Infinity, "confirm": "set"}', b'{"epoch": -Infinity, "confirm": "set"}'):
        c = req("/api/time", "POST", raw, JS)
        expect("拒絕 %s" % raw.decode()[:40], c[0] == 400, (c[0], c[1][:80]))
    c = req("/api/time", "POST", {"epoch": now, "confirm": "set"}, dict(JS, Origin="http://evil.example"))
    expect("別的網站叫你改時間 -> 403", c[0] == 403, c[0])
    c = req("/api/time", "POST", {"epoch": now, "confirm": "set"}, JS, auth=None)
    expect("沒登入改時間 -> 401", c[0] == 401, c[0])
    expect("以上都沒有改到時間", CLOCK_SET == [], CLOCK_SET)
    web.clock_offset = -5 * 86400
    c = req("/api/state")
    expect("板子回報自己的時間（慢 5 天）", abs(json.loads(c[1])["now"] - (time.time() - 5 * 86400)) < 5, c[1][:120])
    c = req("/api/time", "POST", {"epoch": time.time(), "confirm": "set"}, JS)
    expect("正確確認 → 改一次", c[0] == 200 and len(CLOCK_SET) == 1 and json.loads(c[1])["changed"], (c[0], c[1][:120], CLOCK_SET))
    c = req("/api/time", "POST", {"epoch": time.time(), "confirm": "set"}, JS)
    expect("時間已經對了 → 不再改", c[0] == 200 and len(CLOCK_SET) == 1 and not json.loads(c[1])["changed"], (c[1][:120], CLOCK_SET))
    web.clock_offset = 0.0
    c = req("/api/act", "POST", b"[1,2]", JS)
    expect("JSON 不是物件 -> 400", c[0] == 400, c[0])
    c = req("/api/act", "POST", {"kind": "model", "op": "trash", "keys": ["../../config"]}, JS)
    expect("模型名稱 ../ -> 沒動任何檔", os.path.exists(os.path.join(HOME, "config.json")) and c[0] in (200, 400), c)
    c = req("/api/act", "POST", {"kind": "photo", "op": "relabel", "keys": ["cam_20261122_120000_000.jpg"],
                                 "to": "../../../tmp"}, JS)
    expect("改標到不存在的類別 -> 400", c[0] == 400, c[0])
    c = req("/api/act", "POST", {"kind": "photo", "op": "trash", "keys": ["../../config.json"]}, JS)
    expect("照片名稱 ../ -> 什麼都沒動", json.loads(c[1]).get("changed", 0) == 0 and
           os.path.exists(os.path.join(HOME, "config.json")), c[1][:80])
    c = req("/api/act", "POST", {"kind": "photo", "op": "purge", "keys": ["cam_20261122_120000_000.jpg"]}, JS)
    expect("沒在回收桶的不能永久刪除", json.loads(c[1]).get("changed", 1) == 0 and
           os.path.exists(os.path.join(system.DIRS["dataset"], "redginseng", "cam_20261122_120000_000.jpg")), c[1][:80])
    c = req("/api/act", "POST", {"kind": "evil", "op": "trash", "keys": []}, JS)
    expect("不存在的資料種類 -> 400", c[0] == 400, c[0])
    c = req("/api/act", "POST", {"kind": "photo", "op": "trash", "keys": "notalist"}, JS)
    expect("keys 不是陣列 -> 400", c[0] == 400, c[0])
    c = req("/api/act", "POST", {"kind": "photo", "op": "trash", "keys": ["x"] * 5000}, JS)
    expect("一次選太多 -> 400", c[0] == 400, c[0])
    for m in ("PUT", "DELETE", "PATCH", "OPTIONS", "TRACE"):
        c = req("/api/state", m)
        expect("%s -> 405" % m, c[0] == 405, c[0])

    print("== SQL 頁")
    for sql in ["DELETE FROM results", "DROP TABLE results", "UPDATE dataset SET label='x'",
                "INSERT INTO actions(op) VALUES ('x')", "WITH x AS (SELECT 1) DELETE FROM results",
                "ATTACH DATABASE '/etc/passwd' AS e", "SELECT * FROM e.sqlite_master",
                "PRAGMA writable_schema=1", "SELECT 1; DELETE FROM results", "SELECT load_extension('/tmp/x')",
                "SELECT readfile('/etc/passwd')", "SELECT * FROM sqlite_temp_master",
                "SELECT randomblob(2000000000)", "SELECT zeroblob(2000000000)",
                "VACUUM", "REINDEX", "ANALYZE"]:
        t0 = time.time()
        c = req("/api/sql?q=" + urllib.parse.quote(sql))
        n = json.loads(req("/api/sql?q=" + urllib.parse.quote("SELECT COUNT(*) FROM results"))[1])["rows"][0][0]
        expect("SQL 擋下：%s" % sql[:50], c[0] == 400 and n == 1 and time.time() - t0 < 5, (c[0], c[1][:120]))
    c = req("/api/sql?q=" + urllib.parse.quote("SELECT printf('%.*c', 1000000000, 'x')"))
    expect("超長字串被限制（回 NULL 或錯誤，不吃光記憶體）", len(c[1]) < 2000, (c[0], len(c[1])))
    t0 = time.time()
    c = req("/api/sql?q=" + urllib.parse.quote("WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM r) SELECT COUNT(*) FROM r"))
    expect("無窮遞迴 3 秒中止", c[0] == 400 and time.time() - t0 < 6, (c[0], round(time.time() - t0, 1)))
    c = req("/api/sql?q=" + urllib.parse.quote("WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM r LIMIT 100000) SELECT * FROM r"))
    expect("大量列只回 2000", c[0] == 200 and json.loads(c[1])["truncated"] and len(json.loads(c[1])["rows"]) == 2000, c[0])
    c = req("/api/results?label=" + urllib.parse.quote("' OR 1=1 --") + "&min_conf=abc&from=2026-01-01'--&limit=-5&offset=xyz")
    expect("篩選參數注入 -> 0 筆、不 500", c[0] == 200 and json.loads(c[1])["total"] == 0, c[:2])

    print("== 其他")
    c = req("/api/video/" + urllib.parse.quote("clip_<b>x<b>") + "/frame/99999")
    expect("影片格數越界 -> 不 500", c[0] == 200, c[0])
    c = req("/api/result/abc")
    expect("壞 id -> 404", c[0] == 404, c[0])
    c = req("/api/" + "a" * 5000)
    expect("超長網址 -> 404", c[0] in (404, 414), c[0])
    c = req("/files/results/20261122/120000_x.jpg?dl=1")
    cd = c[2].get("Content-Disposition", "")
    expect("下載檔名乾淨", "\r" not in cd and "\n" not in cd and '"' not in cd, cd)
    c = req("/")
    expect("首頁有 CSP（擋 inline script）", "script-src 'self'" in c[2].get("Content-Security-Policy", ""), c[2])
    expect("nosniff", c[2].get("X-Content-Type-Options") == "nosniff", c[2])
    expect("不能被 iframe 嵌入", c[2].get("X-Frame-Options") == "DENY", c[2])
    expect("首頁沒有 inline script／事件", b"onclick" not in c[1] and b"<script>" not in c[1], "")
    js = req("/app.js")[1]
    expect("app.js 沒有用 innerHTML 塞 onclick", b'onclick="' not in js and b"onerror=" not in js, "")
    c = req("/api/csv-nope")
    expect("錯誤不洩漏程式碼", b"Traceback" not in c[1] and b"/home/" not in c[1], c[1][:100])
    csvb = req("/api/sql.csv?q=" + urllib.parse.quote("SELECT '=cmd|calc' AS x"))[1].decode("utf-8-sig")
    expect("CSV 公式注入被中和", "'=cmd" in csvb, csvb[:80])

    print("== 暴力破解")
    for i in range(9):
        c = req("/api/state", auth="Basic " + base64.b64encode(b"ego:guess%d" % i).decode())
    expect("錯 8 次後鎖住 -> 429", c[0] == 429, c[0])
    c = req("/api/state")
    expect("鎖住期間正確密碼也進不來", c[0] == 429, c[0])


CLOCK_SET = []                       # /api/time calls that reached the (test) clock

if __name__ == "__main__":
    setup()
    d = dbm.get()
    web = webserver.WebApp(None, PORT, "ego", "s3cret", d, host="127.0.0.1").start()
    web.time_hook = lambda t: (CLOCK_SET.append(t), setattr(web, "clock_offset", t - time.time()))
    if "--serve" in sys.argv:
        print("SERVING", HOME, flush=True)
        while True:
            time.sleep(1)
    run()
    bad = [r for r in results if not r[1]]
    print("\n%d 項攻擊測試：%d 擋下，%d 失敗" % (len(results), len(results) - len(bad), len(bad)))
    sys.exit(1 if bad else 0)
