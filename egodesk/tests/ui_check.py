# -*- coding: utf-8 -*-
"""
ui_check.py - the web page in a real browser (Chromium via Playwright) on a fake board.

    EGO_FAKE=1 python3 tests/ui_check.py [screenshot folder] [mqtt]

Without "mqtt": the board's web page over HTTP. With "mqtt" (v3.4): the PC's pc/dashboard.html
opened as a local file, logged in to a private Mosquitto over WebSocket - every request, picture,
download and video frame goes over MQTT. The same checks run in both modes, plus remote
recording, power (with confirm), training from the page and downloads.

What is checked:
  * XSS: file names, labels, JSON fields and video CSVs carry script payloads; no dialog may
    open, window.__pwned must stay unset, no CSP violation, no JS error on any page.
  * every page has breadcrumbs ("位置：…") and the right menu item lit; missing items show
    "已經不存在" instead of a blank page.
  * clicking through the real buttons: disable / enable / relabel / trash / restore / purge for
    photos, trash / restore for results, disable / switch for models, SQL select + act.
    After each click the page, the other pages and the files must agree, and the state colours
    must be the ones of that state (disabled = grey dashed, recycle bin = red).
  * live: a file changed on the board (not through the page) shows up without reloading.
  * phone width: no sideways scrolling.
Exit code 0 = everything passed.
"""
import base64
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
import zipfile
import collections

HOME = tempfile.mkdtemp(prefix="egoui_")
os.environ["EGO_HOME"] = HOME
SD = tempfile.mkdtemp(prefix="egosd_")              # a fake SD card for 「從 SD 卡匯入」
os.environ["EGO_SD"] = SD
os.environ.setdefault("EGO_FAKE", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np                      # noqa: E402
from PIL import Image, ImageDraw        # noqa: E402
from playwright.sync_api import sync_playwright   # noqa: E402
from ego import hw, model, system, webserver  # noqa: E402
import mqtt_harness as H                 # noqa: E402

model.USE_HW = False
# test only: make one training slow enough to press 停止 (the test data trains in about a second)
SLOW_TRAIN = {"on": False}
_softmax = model.softmax


def _slow_softmax(x):
    if SLOW_TRAIN["on"]:
        time.sleep(0.002)
    return _softmax(x)


model.softmax = _slow_softmax
PORT = 18950
MQTT = "mqtt" in sys.argv[1:]
HTTP_BASE = "http://127.0.0.1:%d/" % PORT
DASH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pc", "dashboard.html")
BASE = ("file://" + DASH) if MQTT else HTTP_BASE
SHOTS = ([a for a in sys.argv[1:] if a != "mqtt"] or [os.path.join(tempfile.gettempdir(), "ego_ui_shots")])[0]
XSS = '"><img src=x onerror=window.__pwned=1>'
COL = {"紅參": (110, 45, 30), "黨參": (190, 150, 90), "西洋參": (215, 200, 160), "丹參": (60, 40, 30)}
rng = np.random.default_rng(7)
results = []
REAL = {}                                 # the result made by the real recognizer in setup()



# v3.6.2: the red square (where the recognizer looks) sits exactly on the centre square of the picture
AREA_JS = """([a, im, f]) => { const A = document.querySelector(a), I0 = document.querySelector(im);
  if (!A || !I0) return 'missing'; if (A.hidden || getComputedStyle(A).display === 'none') return 'hidden';
  const r = A.getBoundingClientRect(), I = I0.getBoundingClientRect(), W = I.width, H = I.height, sd = Math.min(W, H) * f;
  const d = [r.left - I.left - (W - sd) / 2, r.top - I.top - (H - sd) / 2, r.width - sd, r.height - sd];
  return d.every(x => Math.abs(x) <= 2) ? 'ok' : d.map(x => Math.round(x)).join(','); }"""

def expect(name, ok, info=""):
    results.append((name, bool(ok)))
    print(("  ✔ " if ok else "  ✘ ") + name + ("" if ok else "   ← %s" % (str(info)[:300],)), flush=True)


class Cfg(dict):
    def save(self):
        pass


class FakeUI:
    def __init__(self):
        self.cfg = Cfg({"model": ""})
        self.recognizer = model.Recognizer(self.cfg)
        self.remote = type("R", (), {})()
        self.remote.q = collections.deque()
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


def setup():
    system.init_folders()
    for lab in list(COL) + ["其他"]:
        for _ in range(6):
            system.save_training(jpeg(lab), lab)
    # hostile names and contents
    d = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["紅參"])
    open(os.path.join(d, "cam_20261122_120001_x%s.jpg" % XSS.replace("/", "")), "wb").write(jpeg("紅參"))
    model.TrainJob(["photo"], list(COL) + ["其他"], 30).run()
    rd = os.path.join(system.DIRS["results"], time.strftime("%Y%m%d"))
    os.makedirs(rd, exist_ok=True)
    for i in range(5):
        stem = time.strftime("%H%M%S") + "_%d" % i
        open(os.path.join(rd, stem + ".jpg"), "wb").write(jpeg("紅參"))
        json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "label": "紅參" if i else "<script>window.__pwned=2</script>" + XSS,
                   "conf": 0.9, "source": "photo" if i else XSS, "model": XSS, "bbox": [40, 40, 80, 80], "found": True,
                   "top": [["紅參", 0.9], [XSS, 0.05]],
                   "objects": [{"label": "紅參" if i else XSS, "conf": 0.9, "box": [40, 40, 80, 80]}]},
                  open(os.path.join(rd, stem + ".json"), "w"))
    # an older photo where the herb was not found: no box, and the page must say why
    json.dump({"time": "2026-01-01 08:00:00", "label": "西洋參", "conf": 0.55, "source": "photo", "found": False,
               "bbox": None, "crop": [116, 36, 408], "objects": []}, open(os.path.join(rd, "000001_nf.json"), "w"))
    open(os.path.join(rd, "000001_nf.jpg"), "wb").write(jpeg("黨參"))
    for sub, n in (("redginseng", 2), ("dangshen", 1)):        # pictures on the "SD card"
        os.makedirs(os.path.join(SD, "herb_images", sub), exist_ok=True)
        for i in range(n):
            Image.new("RGB", (800, 600), COL["紅參" if sub == "redginseng" else "黨參"]).save(
                os.path.join(SD, "herb_images", sub, "sd%d.jpg" % i), "JPEG")
    # the newest result goes the real way: recognize -> system.save_result (indexed at once from memory)
    real = Image.new("RGB", (640, 480), (150, 155, 160))
    ImageDraw.Draw(real).ellipse((250, 180, 400, 290), fill=(110, 45, 30))
    rb = io.BytesIO()
    real.save(rb, "JPEG", quality=85)
    time.sleep(1.1)                                   # newer than the hand-made ones
    # exactly like the board: recognize the 320x240 copy (hw.decode_jpeg), save the camera's 640x480 photo
    small = Image.open(io.BytesIO(rb.getvalue()))
    small.draft("RGB", (320, 240))
    small = small.convert("RGB").resize((320, 240))
    REAL.update(model.Recognizer(H.Cfg({"model": "demo"})).predict(small))
    system.save_result(rb.getvalue(), REAL, "photo")
    vd = system.DIRS["videos"]
    open(os.path.join(vd, "clip_<b>x<b>.mjpeg"), "wb").write(jpeg("紅參") * 3)
    open(os.path.join(vd, "clip_<b>x<b>.csv"), "w").write(
        "frame,t,label,conf,stable,stable_conf\n0,0,%s,0.9,<i>x</i>,0.9\n1,0.1,紅參,0.8,紅參,0.8\n" % XSS.replace(",", ""))
    open(os.path.join(vd, "clip_20261123_101010.mjpeg"), "wb").write(jpeg("黨參") + jpeg("黨參") + jpeg("紅參"))
    open(os.path.join(vd, "clip_20261123_101010.csv"), "w").write(
        "frame,t,label,conf,stable,stable_conf\n0,0,黨參,0.9,黨參,0.9\n1,0.2,黨參,0.8,黨參,0.8\n2,0.4,紅參,0.7,黨參,0.7\n")
    system.notify()


def api(path):
    import urllib.request
    rq = urllib.request.Request(HTTP_BASE.rstrip("/") + path, headers={
        "Authorization": "Basic " + base64.b64encode(("%s:%s" % (H.USER, H.PASSWORD)).encode()).decode()})
    with urllib.request.urlopen(rq, timeout=20) as r:
        return json.loads(r.read())


def post_api(path, body):
    import urllib.request
    rq = urllib.request.Request(HTTP_BASE.rstrip("/") + path, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": "Basic " + base64.b64encode(("%s:%s" % (H.USER, H.PASSWORD)).encode()).decode(),
        "Content-Type": "application/json", "X-Ego": "1"})
    with urllib.request.urlopen(rq, timeout=20) as r:
        return json.loads(r.read())


def files_truth():
    ds = system.DIRS["dataset"]
    out = {}
    for lab, sub in system.CLASS_DIRS.items():
        a = os.path.join(ds, sub)
        out[lab] = {"active": len([f for f in os.listdir(a) if f.endswith(".jpg")]) if os.path.isdir(a) else 0,
                    "disabled": len([f for f in os.listdir(os.path.join(a, "_disabled")) if f.endswith(".jpg")])
                    if os.path.isdir(os.path.join(a, "_disabled")) else 0}
    return out


def main():
    setup()
    broker = H.Broker()
    board = H.Board(broker, web_port=PORT)              # real web server + real MQTT channel
    UI = board.ui
    print("模式：%s" % ("筆電 dashboard（全部經過 MQTT）" if MQTT else "板子網頁（HTTP）"))
    os.makedirs(SHOTS, exist_ok=True)
    dialogs, errors, csp = [], [], []

    with sync_playwright() as p:
        br = p.chromium.launch(headless=not os.environ.get("DISPLAY"), ignore_default_args=["--hide-scrollbars"])   # real scroll bars, like Chrome on Windows
        ctx = br.new_context(http_credentials={"username": H.USER, "password": H.PASSWORD},
                             viewport={"width": 1280, "height": 900}, accept_downloads=True)
        # test hook: window.__slow = {"/api/folders": 1500} delays those answers (a slow board / Wi-Fi),
        # so a page switch while the old page is still loading can be tested every time, not by luck
        ctx.add_init_script("""(() => { const f = window.fetch.bind(window);
          window.fetch = async (u, o) => { const r = await f(u, o); const s = window.__slow || {};
            for (const k in s) if (String(u).includes(k)) await new Promise(ok => setTimeout(ok, s[k]));
            return r; }; })();""")
        # the same delay for MQTT requests: wrap EGO_T.request when dashboard.js installs it
        ctx.add_init_script("""(() => { let t; Object.defineProperty(window, "EGO_T", { configurable: true,
          get() { return t; },
          set(v) { const r = v.request; v.request = async (m, p, b, to) => { const res = await r(m, p, b, to);
            const s = window.__slow || {}; for (const k in s) if (String(p).includes(k)) await new Promise(ok => setTimeout(ok, s[k]));
            return res; }; t = v; } }); })();""")
        # count every toast, so "wait for the answer to THIS click" never sees the previous click's toast
        ctx.add_init_script("""document.addEventListener('DOMContentLoaded', () => { window.__toasts = 0;
          const t = document.getElementById('toast'); window.__toastLog = [];
          if (t) new MutationObserver(() => { window.__toasts++; window.__toastLog.push((performance.now() / 1000).toFixed(2) + " " + t.textContent); })
            .observe(t, {childList: true, characterData: true, subtree: true}); });""")
        ctx.add_init_script("document.addEventListener('securitypolicyviolation', e => "
                            "(window.__csp = window.__csp || []).push(e.violatedDirective + ' ' + e.blockedURI));")
        pg = ctx.new_page()
        pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
        pg.on("response", lambda r: r.status >= 400 and errors.append("HTTP %d %s" % (r.status, r.url)))

        def wait_js(page, expr, timeout=10000):
            """poll from Python: the page's CSP (no eval) also blocks Playwright's wait_for_function"""
            t = time.time() + timeout / 1000
            while time.time() < t:
                if page.evaluate(expr):
                    return
                page.wait_for_timeout(100)
            raise AssertionError("timeout waiting for " + expr)

        def login(page):
            """dashboard: log in to the broker once per tab (like a person would)"""
            if not MQTT:
                return
            page.wait_for_selector("#lg-pw", state="attached", timeout=10000)
            try:            # after a reload the same tab logs in again by itself (password kept for the tab)
                page.wait_for_selector("#login", state="hidden", timeout=3000)
            except Exception:
                pass
            if page.locator("#login").is_visible():
                page.fill("#lg-url", "ws://127.0.0.1:%d" % broker.ws_port)
                page.fill("#lg-user", H.USER)
                page.fill("#lg-pw", H.PASSWORD)
                page.click("#lg-go")
                page.wait_for_selector("#login", state="hidden", timeout=10000)

        def go(hash_, wait=None):
            pg.goto(BASE + hash_)
            login(pg)
            wait_js(pg, "document.getElementById('crumbs').textContent.startsWith('位置')", 10000)
            if wait:
                pg.wait_for_selector(wait, timeout=10000)
            pg.wait_for_timeout(250)

        LAST = {"n": 0}

        def click(sel):
            """click, remembering how many toasts there were before it"""
            LAST["n"] = pg.evaluate("window.__toasts || 0")
            pg.click(sel)

        def settle():
            """wait for the toast of the last click (not an older one still on screen), then the redraw"""
            wait_js(pg, "(window.__toasts || 0) > %d" % LAST["n"], 15000)
            pg.wait_for_timeout(150)               # the toast comes first, then the page reloads ...
            wait_js(pg, "!window.EGO_RENDERING", 15000)   # ... wait until it is really drawn (v3.5.3)
            pg.wait_for_timeout(150)

        def shot(name):
            pg.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=True)

        def page_ok(name, sec):
            crumbs = pg.inner_text("#crumbs")
            lit = pg.eval_on_selector_all("#nav a.on", "a => a.map(x => x.dataset.sec)")
            expect("%s：有麵包屑（%s）" % (name, crumbs.replace("\n", "")), crumbs.startswith("位置：") and len(crumbs) > 4, crumbs)
            expect("%s：選單亮的是「%s」" % (name, sec), lit == [sec], lit)
            expect("%s：沒有被注入" % name, not pg.evaluate("window.__pwned") and not pg.evaluate("window.__csp"),
                   (pg.evaluate("window.__pwned"), pg.evaluate("window.__csp")))
            expect("%s：沒有讀取失敗" % name, pg.locator("main .card.err").count() == 0, pg.inner_text("#main")[:200])
            if MQTT:
                expect("%s：沒有版本不一致警告" % name, pg.locator("#vwarn").is_hidden(), pg.inner_text("#vwarn"))

        print("== 每一頁")
        slot = api("/api/models")["models"][0]["slot"]
        rid = api("/api/results?limit=5")["rows"][0]["id"]
        bad_rid = [r for r in api("/api/results?limit=50")["rows"] if r["source"] == XSS][0]["id"]
        lab_batch = api("/api/folders")[0]["batches"][0]["batch"]
        pages = [("首頁", "#/", "home", "#camimg"), ("辨識紀錄", "#/history", "history", "table"),
                 ("結果（含攻擊字串）", "#/result/%d" % bad_rid, "history", ".photo svg"),
                 ("結果", "#/result/%d" % rid, "history", ".photo"),
                 ("資料管理・SQL", "#/data", "data", "#fit .kv"), ("訓練照片", "#/folders", "folders", ".tree"),
                 ("紅參已停用", "#/folders/紅參/disabled", "folders", ".tree"),
                 ("批次", "#/folders/紅參/active/" + lab_batch, "folders", ".thumbs"),
                 ("模型", "#/models", "models", "table"), ("模型詳細", "#/models/" + slot, "models", "svg"),
                 ("影片", "#/videos", "videos", "table"), ("影片詳細", "#/video/clip_<b>x<b>", "videos", "table"),
                 ("回收桶", "#/trash", "trash", ".tabs"), ("系統", "#/system", "system", "main .kv"),
                 ("儲存空間", "#/storage", "system", "table")]
        for i, (name, h, sec, sel) in enumerate(pages, 1):
            go(h, sel)
            page_ok(name, sec)
            shot("page_%02d_%s" % (i, sec))
        for name, h in (("不存在的結果", "#/result/999999"), ("不存在的模型", "#/models/model_nope"),
                        ("不存在的影片", "#/video/nope"), ("不存在的批次", "#/folders/紅參/active/xx@1")):
            go(h, ".gone")
            expect(name + "：顯示「已經不存在」並有返回連結",
                   "已經不存在" in pg.inner_text("#main") and pg.locator(".gone a").count() == 1, pg.inner_text("#main")[:120])
            expect(name + "：仍有麵包屑", pg.inner_text("#crumbs").startswith("位置："), pg.inner_text("#crumbs"))

        print("== 畫框：框的座標系＝照片的實際大小，框在照片裡面（不只是「有一層 svg」）")
        geo = """() => { const ph = document.querySelector('%s .photo'); if (!ph) return null;
            const im = ph.querySelector('img'), svg = ph.querySelector('svg'); if (!svg || !im.naturalWidth) return null;
            const vb = svg.getAttribute('viewBox').split(' ').map(Number), r = svg.querySelector('rect');
            return {w: im.naturalWidth, h: im.naturalHeight, vb, src: im.src.slice(0, 5), rects: svg.querySelectorAll('rect').length,
                    x: r && +r.getAttribute('x'), y: r && +r.getAttribute('y'), rw: r && +r.getAttribute('width')}; }"""
        for name, h, scope in (("結果頁", "#/result/%d" % rid, "#bigphoto"),):     # v3.5.4: no 最新照片 on the home page
            if MQTT:       # like a real board: the placeholder is ready long before the photo arrives
                pg.evaluate("MQ.cache.clear(); window.__slow = {'/files/': 1500}")
            go(h, scope + " .photo img")
            g = None
            t_end = time.time() + 10
            while time.time() < t_end:
                g = pg.evaluate(geo % scope)
                if g and g["vb"][2] > 1:
                    break
                pg.wait_for_timeout(200)
            expect("%s：框的座標系是照片大小（%s）" % (name, g and "%dx%d" % (g["w"], g["h"])),
                   g and g["w"] > 1 and g["vb"][2] == g["w"] and g["vb"][3] == g["h"], g)
            expect("%s：框畫在照片範圍內" % name, g and g["rects"] >= 2 and 0 <= g["x"] < g["w"] and 0 <= g["y"] < g["h"]
                   and 2 < g["rw"] <= g["w"], g)
            l, t, sd = REAL["crop"]                     # in the 320x240 copy's pixels
            x0, y0, x1, y1 = REAL["bbox"]
            k = 640 / (2 * l + sd)                       # -> the saved 640x480 photo
            ex, ey = (l + x0 * sd / 128) * k, (t + y0 * sd / 128) * k
            expect("%s：真的拍照結果，框對準藥材（左上角 %.0f,%.0f）" % (name, ex, ey),
                   g and abs(g["x"] - ex) < 3 and abs(g["y"] - ey) < 3 and abs(ex - 250) < 12 and abs(ey - 180) < 12,
                   (g, ex, ey))
            if MQTT:
                expect("%s：照片是經 MQTT 載入的" % name, g and g["src"] == "blob:", g)
            pg.evaluate("window.__slow = {}")
        nf = api("/api/results?found=0&limit=5")["rows"]
        expect("測試資料有一筆「未偵測到」", len(nf) == 1, nf)
        go("#/result/%d" % nf[0]["id"], "#bigphoto .photo img")
        pg.wait_for_timeout(800)
        expect("未偵測到：照片上寫出「沒有找到藥材的位置，所以沒有框」", pg.locator("#bigphoto .nobox").is_visible() and
               "沒有找到藥材" in pg.inner_text("#bigphoto"), pg.inner_text("#bigphoto"))
        expect("未偵測到：沒有畫任何框", pg.locator("#bigphoto svg rect").count() == 0)
        expect("說明只出現一次", pg.evaluate("document.querySelectorAll('#bigphoto .nobox').length") == 1)
        go("#/result/%d" % rid, "#bigphoto .photo img")
        expect("有框的照片沒有「沒有找到」字樣", pg.locator("#bigphoto .nobox").count() == 0)
        expect("詳細頁「模型」寫出是哪一個模型（v3.7.12；這筆是示範規則辨識的）",
               pg.locator("#modelid").count() == 1 and pg.inner_text("#modelid") == "示範規則",
               pg.locator("#modelid").count() and pg.inner_text("#modelid"))
        h = pg.evaluate("""[modelTag({model_slot: 'model_live', model_time: '2026-12-01 14:30:25'}),
                            modelTag({model_slot: 'model_20261201_140113', model_time: '2026-12-01 14:01:13'}),
                            modelTag({model_slot: null}), modelTag({model_slot: '<b>x</b>'})]""")
        expect("模型名稱的寫法：即時學習標出來、附訓練時間；舊的結果不顯示；名稱會跳脫",
               h == ["model_live（即時學習），2026-12-01 14:30:25 訓練", "model_20261201_140113，2026-12-01 14:01:13 訓練", "",
                     "&#60;b&#62;x&#60;/b&#62;"], h)
        shot("boxes")

        print("== 訓練照片頁版面：照片放在右邊寬的那一欄（v3.5.3，以前排到左下窄欄，右邊空一大片）")
        go("#/folders/其他/active", ".thumbs")
        g = pg.evaluate("""() => { const c = [...document.querySelectorAll('#main section.card')].map(e => e.getBoundingClientRect());
            return c.map(r => [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.bottom)]); }""")
        tree, add, photos = g[0], g[1], g[2]
        expect("照片卡片在資料夾樹的右邊、和「增加訓練照片」同一欄、比樹寬", photos[0] > tree[0] + tree[2] and abs(photos[0] - add[0]) <= 1
               and photos[2] >= 600 and photos[2] > 2 * tree[2], g)
        expect("照片卡片排在「增加訓練照片」下面", photos[1] >= add[3], g)
        shot("folders_layout")
        print("== 訓練照片：停用（點真的按鈕）")
        go("#/folders/紅參/active", ".thumbs")
        before = files_truth()
        boxes = pg.locator(".thumbs [data-sel]")
        names = [boxes.nth(i).get_attribute("data-sel") for i in range(2)]
        boxes.nth(0).check()
        boxes.nth(1).check()
        expect("勾選後「已選 2 張」", pg.inner_text(".actbar [data-selcount]") == "2", pg.inner_text(".actbar"))
        expect("勾選的縮圖有外框", pg.locator(".th.sel").count() == 2, pg.locator(".th.sel").count())
        click(".actbar [data-act=disable]")
        settle()
        now = files_truth()
        expect("檔案：紅參 使用中 -2、停用 +2", now["紅參"]["active"] == before["紅參"]["active"] - 2 and
               now["紅參"]["disabled"] == before["紅參"]["disabled"] + 2, (before["紅參"], now["紅參"]))
        expect("頁面：停用的照片已不在「使用中」", all(pg.locator('[data-sel="%s"]' % n).count() == 0 for n in names))
        tree = pg.inner_text(".tree")
        expect("左邊資料夾樹數字跟檔案一致", ("%d" % now["紅參"]["active"]) in tree and ("%d" % now["紅參"]["disabled"]) in tree, tree[:200])
        go("#/folders/紅參/disabled", ".thumbs")
        th = pg.locator(".th.s-disabled")
        expect("停用資料夾裡是這 2 張", th.count() == 2 and all(pg.locator('[data-sel="%s"]' % n).count() == 1 for n in names))
        try:                       # read it from the element that is on screen (a redraw may replace it)
            wait_js(pg, "(() => { const e = document.querySelector('.th.s-disabled img'); return e && e.isConnected && getComputedStyle(e).filter.includes('grayscale'); })()", 3000)
        except AssertionError:
            pass
        for _ in range(10):        # both values from one element that is on screen at that moment
            f, bs = pg.evaluate("""() => { const e = document.querySelector('.th.s-disabled');
                return e && e.isConnected ? [getComputedStyle(e.querySelector('img')).filter, getComputedStyle(e).borderStyle] : ['', '']; }""")
            if f:
                break
            pg.wait_for_timeout(200)
        expect("停用的縮圖是灰階＋虛線框", "grayscale" in f and bs == "dashed", (f, bs))
        expect("停用標籤 .st-disabled 存在", pg.locator(".th.s-disabled .st-disabled").count() == 2)
        expect("麵包屑：首頁 › 訓練照片 › 紅參 › 已停用", pg.inner_text("#crumbs").replace("\n", "").endswith("紅參›已停用"),
               pg.inner_text("#crumbs"))
        expect("路徑框寫出 _disabled 資料夾", "_disabled" in pg.inner_text(".where"), pg.inner_text(".where"))
        shot("act_disabled")

        print("== 啟用其中一張、另一張改標成黨參")
        pg.locator('[data-sel="%s"]' % names[0]).check()
        click(".actbar [data-act=enable]")
        settle()
        pg.locator('[data-sel="%s"]' % names[1]).check()
        pg.select_option(".actbar select.relabel", "黨參")
        click(".actbar [data-act=relabel]")
        settle()
        t_end = time.time() + 5
        while True:
            p_lab = api("/api/sql?q=" + __import__("urllib.parse").parse.quote(
                "SELECT name, label, state FROM dataset WHERE name IN ('%s','%s')" % tuple(names)))["rows"]
            got = {r[0]: (r[1], r[2]) for r in p_lab}
            if got.get(names[1]) == ("黨參", "disabled") or time.time() > t_end:
                break
            time.sleep(0.2)
        if got.get(names[1]) != ("黨參", "disabled"):
            print("    toasts:", pg.evaluate("window.__toastLog.slice(-8)"))
        expect("資料庫：一張回到紅參使用中", got.get(names[0]) == ("紅參", "active"), got)
        expect("資料庫：一張變成黨參（仍停用）", got.get(names[1]) == ("黨參", "disabled"), got)
        expect("檔案：黨參/_disabled 裡有那張",
               os.path.exists(os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["黨參"], "_disabled", names[1])))

        print("== 選到一半時板子有變動（頁面在背景重畫）：已選的類別、勾選不能被清掉")
        def redraw_now():
            """change something on the board (like a new photo) and wait until the page has redrawn"""
            pg.evaluate("document.querySelector('#main > *').dataset.old = '1'")
            system.save_training(jpeg("其他"), "其他")
            wait_js(pg, "!document.querySelector('#main > *').dataset.old", 8000)
            pg.wait_for_timeout(200)
        go("#/folders/西洋參/active", ".thumbs")        # 紅參/黨參 are needed later for training (5+ each)
        k3 = pg.locator(".thumbs [data-sel]").nth(0).get_attribute("data-sel")
        pg.locator('[data-sel="%s"]' % k3).check()
        pg.select_option(".actbar select.relabel", "丹參")
        redraw_now()
        expect("重畫後「改標到」仍是丹參", pg.eval_on_selector(".actbar select.relabel", "e => e.value") == "丹參",
               pg.eval_on_selector(".actbar select.relabel", "e => e.value"))
        expect("重畫後勾選仍在", pg.locator('[data-sel="%s"]' % k3).is_checked())
        click(".actbar [data-act=relabel]")
        settle()
        expect("重畫後按「改標類別」真的改了", os.path.exists(os.path.join(
            system.DIRS["dataset"], system.CLASS_DIRS["丹參"], k3)), k3)
        print("== 頁面正在重新載入時改選「改標到」：載入完成後要留著剛選的，不能蓋回舊值（v3.5.3）")
        go("#/folders/西洋參/active", ".thumbs")
        k4 = pg.locator(".thumbs [data-sel]").nth(0).get_attribute("data-sel")
        pg.locator('[data-sel="%s"]' % k4).check()
        pg.select_option(".actbar select.relabel", "紅參")             # the old choice
        pg.evaluate("window.__slow = {'/api/dataset/': 1500, '/api/folders': 1500}")
        pg.evaluate("document.querySelector('#main > *').dataset.old = '1'")
        system.save_training(jpeg("其他"), "其他")                      # the board changes -> slow redraw starts
        wait_js(pg, "window.EGO_RENDERING > 0", 8000)
        pg.select_option(".actbar select.relabel", "丹參")             # ... changed while it is loading
        wait_js(pg, "!document.querySelector('#main > *').dataset.old && !window.EGO_RENDERING", 12000)
        pg.evaluate("window.__slow = {}")
        expect("載入中改選丹參：載入完成後仍是丹參（以前會被蓋回紅參）",
               pg.eval_on_selector(".actbar select.relabel", "e => e.value") == "丹參",
               pg.eval_on_selector(".actbar select.relabel", "e => e.value"))
        expect("載入中勾的照片仍勾著", pg.locator('[data-sel="%s"]' % k4).is_checked())
        pg.locator('[data-sel="%s"]' % k4).uncheck()
        go("#/models", "#traincard")
        for box in pg.locator("#trainf input[name=cls]").all():
            if box.get_attribute("value") in ("西洋參", "其他"):
                box.uncheck()
        pg.select_option("#trainf select[name=epochs]", "600")
        redraw_now()
        kept = pg.evaluate("[...document.querySelectorAll('#trainf input[name=cls]')].filter(x => !x.checked).map(x => x.value)")
        expect("重畫後訓練表單的取消勾選仍在", {"西洋參", "其他"} <= set(kept), kept)
        expect("重畫後迭代次數仍是 600", pg.eval_on_selector("#trainf select[name=epochs]", "e => e.value") == "600")
        go("#/", "#camimg")
        go("#/models", "#traincard")
        expect("換頁再回來：表單回到板子上的設定（只有背景重畫才保留）",
               pg.eval_on_selector("#trainf select[name=epochs]", "e => e.value") == str(api("/api/train")["epochs"]))

        print("== 移到回收桶（確認視窗是頁面內的，不是瀏覽器的）")
        go("#/folders/紅參/active", ".thumbs")
        victim = pg.locator(".thumbs [data-sel]").nth(0).get_attribute("data-sel")
        pg.locator('[data-sel="%s"]' % victim).check()
        click(".actbar [data-act=trash]")
        pg.wait_for_selector("#confirm:not([hidden])")
        shot("confirm_modal")
        click("#confirm-yes")
        settle()
        expect("頁面：那張不見了", pg.locator('[data-sel="%s"]' % victim).count() == 0)
        trash_n = api("/api/state")["counts"]["trash"]
        expect("上方「回收桶」數字＝資料庫", pg.inner_text("#trashn") == str(trash_n), (pg.inner_text("#trashn"), trash_n))
        go("#/history", "table")
        expect("訓練照片刪除後不會出現在辨識紀錄", victim not in pg.inner_text("#main"))
        go("#/data?tab=sql", "#sqlout table")
        pg.fill("#sqlbox", "SELECT name, path, label, state FROM dataset WHERE name = '%s'" % victim)
        click("[data-runsql]")
        pg.wait_for_timeout(600)
        expect("SQL：那張的 state＝trash，整列紅色", pg.locator("#sqlout tr.row-trash").count() == 1 and
               pg.locator("#sqlout .st-trash").count() == 1, pg.inner_text("#sqlout")[:200])
        bg = pg.eval_on_selector("#sqlout tr.row-trash td", "e => getComputedStyle(e).backgroundColor")
        expect("回收桶列的底色是紅色系", bg not in ("rgba(0, 0, 0, 0)", "transparent") and
               int(bg.split("(")[1].split(",")[0]) > int(bg.split(",")[2].strip(" )")), bg)
        go("#/trash?kind=photo", ".thumbs")
        tc = pg.eval_on_selector(".th.s-trash", "e => getComputedStyle(e).borderTopColor")
        expect("回收桶頁：縮圖是紅框", tc.startswith("rgb(") and int(tc[4:].split(",")[0]) > 150, tc)
        expect("回收桶頁：有那張", pg.locator('[data-sel="%s"]' % victim).count() == 1)
        expect("回收桶頁：麵包屑 首頁 › 回收桶 › 訓練照片", pg.inner_text("#crumbs").replace("\n", "").endswith("回收桶›訓練照片"))
        shot("trash_photos")
        pg.locator('[data-sel="%s"]' % victim).check()
        click(".actbar [data-act=restore]")
        settle()
        expect("還原後：檔案回到紅參資料夾",
               os.path.exists(os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["紅參"], victim)))
        expect("還原後：回收桶頁沒有它", pg.locator('[data-sel="%s"]' % victim).count() == 0)

        print("== 永久刪除")
        go("#/folders/黨參/active", ".thumbs")
        v2 = pg.locator(".thumbs [data-sel]").nth(0).get_attribute("data-sel")
        pg.locator('[data-sel="%s"]' % v2).check()
        click(".actbar [data-act=trash]")
        click("#confirm-yes")
        settle()
        go("#/trash?kind=photo", ".thumbs")
        pg.locator('[data-sel="%s"]' % v2).check()
        click(".actbar [data-act=purge]")
        pg.wait_for_selector("#confirm:not([hidden])")
        expect("永久刪除會先問", "救不回來" in pg.inner_text("#confirm-msg"))
        click("#confirm-no")
        pg.wait_for_timeout(400)
        expect("按取消＝什麼都沒做", os.path.exists(system.trash_path(os.path.join(
            system.DIRS["dataset"], system.CLASS_DIRS["黨參"], v2))))
        click(".actbar [data-act=purge]")
        click("#confirm-yes")
        settle()
        cnt = api("/api/sql?q=" + __import__("urllib.parse").parse.quote("SELECT count(*) FROM dataset WHERE name = '%s'" % v2))
        expect("永久刪除：檔案和資料庫都沒有了", cnt["rows"][0][0] == 0 and not os.path.exists(system.trash_path(
            os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["黨參"], v2))), cnt)

        print("== 辨識結果：移到回收桶 → 紀錄、首頁都不再出現；結果頁有紅色提示")
        go("#/result/%d" % rid, ".photo")
        click("[data-act1=trash]")
        click("#confirm-yes")
        settle()
        expect("結果頁變成「回收桶」提示", pg.locator(".st-trash").count() >= 1 and "回收桶" in pg.inner_text("#crumbs"),
               pg.inner_text("#crumbs"))
        go("#/history", "table")
        expect("辨識紀錄沒有它", pg.locator('[data-go="#/result/%d"]' % rid).count() == 0)
        go("#/", "#camimg")
        expect("首頁最近 20 筆沒有它", pg.locator('tr[data-go="#/result/%d"]' % rid).count() == 0)
        c = api("/api/state")["counts"]
        home = pg.inner_text("main")
        expect("首頁資料總覽數字＝資料庫", ("%d 筆" % c["results"]) in home and ("%d 張使用中" % c["photos"]) in home and
               ("%d 項" % c["trash"]) in home, (c, home[:300]))
        go("#/trash?kind=result", ".thumbs")
        pg.locator('[data-sel="%d"]' % rid).check()
        click(".actbar [data-act=restore]")
        settle()
        go("#/history", "table")
        expect("還原後回到辨識紀錄", pg.locator('[data-go="#/result/%d"]' % rid).count() == 1)

        print("== 模型：使用中的模型被停用 → 辨識自動改回示範，頁面同步")
        UI.remote.q.append(lambda: UI.recognizer.use(slot) if hasattr(UI.recognizer, "use") else None)
        time.sleep(0.3)
        go("#/models", "table")
        pg.locator('[data-sel="%s"]' % slot).check()
        click(".actbar [data-act=disable]")
        settle()
        ml = api("/api/models")
        row = pg.locator('tr[data-go="#/models/%s"]' % slot)
        expect("模型列變成停用（條紋列＋停用標籤）", "row-disabled" in (row.get_attribute("class") or "") and
               row.locator(".st-disabled").count() == 1, row.inner_html()[:200])
        expect("停用的模型不再是「辨識使用中」", ml["active_model"] != slot and UI.recognizer.active_slot() != slot,
               (ml["active_model"], UI.recognizer.active_slot()))
        expect("頁面上方寫的使用中模型＝實際", (ml["active_model"] or "示範") in pg.inner_text("main section:not(#traincard) h2"),
               pg.inner_text("main section:not(#traincard) h2"))
        pg.locator('[data-sel="%s"]' % slot).check()
        click(".actbar [data-act=enable]")
        settle()
        go("#/models/" + slot, "svg")
        click("[data-use]")
        pg.wait_for_timeout(800)
        expect("按「辨識改用這一代」後真的換了", UI.recognizer.active_slot() == slot, UI.recognizer.active_slot())
        expect("模型頁顯示「辨識使用中」", pg.locator(".st-inuse").count() >= 1)

        print("== v3.6：舊版特徵的模型要說出來（以前悄悄改用示範規則）、模型頁寫找不到藥材幾張")
        info = model.load_info(slot) or {}
        # v3.7.29: brightness copies only when model.TRAIN_AUG is on (off by default: the display box is lit the same)
        expect("新訓練的模型是目前的特徵版本（model.FEAT_VER）、亮度擴增照 model.TRAIN_AUG", info.get("feat_ver") == model.FEAT_VER
               and (info.get("aug_rows", 0) > 0) == bool(model.TRAIN_AUG),
               {k: info.get(k) for k in ("feat_ver", "aug_rows", "no_herb")})
        go("#/models/" + slot, "svg")
        kv = pg.inner_text("#main .kv")
        expect("模型頁顯示「找不到藥材」和「亮度擴增」", "找不到藥材" in kv and "亮度擴增" in kv, kv[-200:])
        mp = model.model_path(slot)
        backup = open(mp, "rb").read()
        z = dict(np.load(mp, allow_pickle=False)); z["ver"] = np.array(5)
        np.savez(mp[:-4] + "_t.npz", **z); os.replace(mp[:-4] + "_t.npz", mp)        # like the board right after the update
        go("#/", "#camimg")
        wait_js(pg, "!!document.getElementById('modelwarn')", 12000)
        mw = pg.inner_text("#modelwarn")
        expect("每一頁上方提示：模型是第 5 版、暫時用示範規則、去重新訓練", "第 5 版" in mw and "示範規則" in mw and "重新訓練" in mw, mw)
        go("#/history", "table")
        expect("換頁後提示還在", pg.locator("#modelwarn").count() == 1)
        click("#modelwarn a")
        wait_js(pg, "location.hash === '#/models'", 5000)
        expect("提示的連結帶到模型頁", True)
        open(mp + ".tmp", "wb").write(backup); os.replace(mp + ".tmp", mp)
        wait_js(pg, "!document.getElementById('modelwarn')", 15000)
        expect("重新訓練（換回第 6 版）後提示自己消失", pg.locator("#modelwarn").count() == 0)

        print("== SQL 查到的照片直接處理")
        go("#/data?tab=sql", "#sqlout table")
        pg.fill("#sqlbox", "SELECT name, path, label, state, batch FROM dataset WHERE label = '西洋參' ORDER BY name LIMIT 3")
        click("[data-runsql]")
        wait_js(pg, "document.querySelectorAll('#sqlout [data-sel]').length === 3 && "
                    "[...document.querySelectorAll('#sqlout tr')].slice(1).every(r => r.textContent.includes('西洋參'))")
        sq = [pg.locator("#sqlout [data-sel]").nth(i).get_attribute("data-sel") for i in range(3)]
        click("#sqlout [data-selall]")
        click("#sqlout [data-act=disable]")
        settle()
        expect("SQL 停用後，結果表自動更新成停用（條紋列）", pg.locator("#sqlout tr.row-disabled").count() == 3,
               pg.inner_text("#sqlout")[:300])
        expect("檔案：3 張都在 西洋參/_disabled", all(os.path.exists(os.path.join(
            system.DIRS["dataset"], system.CLASS_DIRS["西洋參"], "_disabled", n)) for n in sq),
            (sq, os.listdir(os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["西洋參"], "_disabled"))))
        go("#/data?tab=acts", "#acts table")
        expect("操作紀錄有這筆", "停用訓練照片" in pg.inner_text("#acts"), pg.inner_text("#acts")[:200])
        go("#/data?tab=timeline", "#tl svg")
        expect("時間軸畫出停用的條紋", pg.locator('#tl rect[fill="url(#stripe)"]').count() >= 1)
        shot("data_page")

        print("== 資料管理（v3.7.1）：整頁不捲、分頁、擬合度")
        DG = """() => { const b = document.getElementById('rscroll'), r = document.getElementById('rrail'), c = document.getElementById('datacard');
            const br = b.getBoundingClientRect(), rr = r.getBoundingClientRect(), cr = c.getBoundingClientRect();
            return {page: document.documentElement.scrollHeight - innerHeight, sh: b.scrollHeight, ch: b.clientHeight, top: b.scrollTop,
                    rail: [Math.round(rr.left - br.right), Math.round(rr.height - br.height)], vis: getComputedStyle(r).visibility,
                    bottom: cr.bottom, ih: innerHeight,
                    shown: [...document.querySelectorAll('#datacard [data-pane]')].filter(e => !e.hidden).map(e => e.dataset.pane),
                    on: [...document.querySelectorAll('#datatabs a.on')].map(a => a.dataset.tab)}; }"""
        for tab, sel in (("fit", "#fit .kv"), ("timeline", "#tl svg"), ("suspects", "#diagbtn"), ("sql", "#sqlout table"), ("acts", "#acts table")):
            go("#/data?tab=" + tab, sel)
            g = pg.evaluate(DG)
            expect("資料管理「%s」：整頁不捲、只顯示這一頁、分頁標籤亮對" % tab, g["page"] <= 1 and g["shown"] == [tab] and g["on"] == [tab]
                   and g["bottom"] <= g["ih"], g)
        go("#/data", "#fit .kv")
        expect("資料管理預設打開「擬合度」", pg.evaluate(DG)["shown"] == ["fit"])
        mi = api("/api/models")["models"]
        act = api("/api/state")["active_model"]
        mslot = act or mi[0]["slot"]
        md = api("/api/model/" + urllib.parse.quote(mslot))
        kv = pg.inner_text("#fit .kv")
        pc = lambda v: "%.1f%%" % (v * 100)
        expect("擬合度：訓練、驗證準確率＝模型檔裡的數字", pc(md["train_acc"]) in kv and pc(md["val_acc"]) in kv, (kv, md["train_acc"], md["val_acc"]))
        gap = "%.1f 個百分點" % ((md["train_acc"] - md["val_acc"]) * 100)
        expect("擬合度：差距＝訓練－驗證", gap in kv, (gap, kv))
        badge = pg.inner_text("#fit .fitbadge")
        want = "欠擬合" if md["train_acc"] < 0.9 else "可能過擬合" if md["train_acc"] - md["val_acc"] > 0.05 else None
        expect("擬合度：判斷標籤符合規則", badge in ("良好", "欠擬合", "可能過擬合", "驗證偏樂觀") and (want is None or badge == want), (badge, want))
        expect("擬合度：學習曲線有訓練、驗證兩條線，另有損失曲線",
               pg.locator("#fit svg").count() == 2 and pg.locator("#fit svg").nth(0).locator("path").count() == 2, pg.locator("#fit svg").count())
        expect("模型世代表多了「訓練」「擬合」欄", "擬合" in pg.inner_text("#gens table tr >> nth=0") and "訓練" in pg.inner_text("#gens table tr >> nth=0"))
        go("#/data?tab=sql", "#sqlout table")
        pg.fill("#sqlbox", "SELECT name, path, label, state FROM dataset ORDER BY name")
        click("[data-runsql]")
        wait_js(pg, "document.querySelectorAll('#sqlout tr').length > 20", 8000)
        g = pg.evaluate(DG)
        expect("SQL 結果很長：在框裡捲，捲動條在框右邊，整頁不捲", g["sh"] > g["ch"] + 100 and g["vis"] == "visible"
               and 0 <= g["rail"][0] <= 12 and abs(g["rail"][1]) <= 2 and g["page"] <= 1, g)
        pg.mouse.move(*pg.evaluate("() => { const r = document.getElementById('rscroll').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }"))
        for _ in range(3):
            pg.mouse.wheel(0, 300)
            pg.wait_for_timeout(60)
        t0 = pg.evaluate(DG)["top"]
        one = api("/api/dataset/" + urllib.parse.quote("丹參") + "?state=active")["rows"][0]["name"]
        post_api("/api/act", {"kind": "photo", "op": "disable", "keys": [one]})   # someone else changes data (no training)
        pg.wait_for_timeout(2500)                                   # the redraw comes within ~2 s
        wait_js(pg, "!window.EGO_RENDERING", 10000)
        g = pg.evaluate(DG)
        post_api("/api/act", {"kind": "photo", "op": "enable", "keys": [one]})
        pg.wait_for_timeout(2500)                                   # let that redraw finish before the next part
        wait_js(pg, "!window.EGO_RENDERING", 10000)
        expect("SQL 頁自己更新後：還在 SQL 分頁、框沒有跳回頂端", g["shown"] == ["sql"] and t0 > 0 and abs(g["top"] - t0) <= 40, (t0, g))
        shot("data_fit")

        print("== 問題資料（v3.7.8）：標對了，保留 → 不再列為可疑；取消保留 → 再列出來")
        from ego import db as dbm
        dd = dbm.get()
        s1 = api("/api/dataset/" + urllib.parse.quote("紅參") + "?state=active")["rows"][0]["name"]
        s2 = api("/api/dataset/" + urllib.parse.quote("黨參") + "?state=active")["rows"][0]["name"]
        dd.save_diagnosis([(s1, "黨參", 0.7, 0.22), (s2, "月季花", 0.6, 0.27)], "畫面測試")
        go("#/data?tab=suspects", "#sus .thumbs")
        wait_js(pg, "document.querySelectorAll('#sus [data-sel]').length === 2", 8000)
        expect("問題資料有「標對了，保留」按鈕和說明", pg.locator("#sus [data-act=keep]").count() == 1 and "標對了，保留＝" in pg.inner_text("#sus"))
        pg.locator('#sus [data-sel="%s"]' % s1).check()
        click("#sus [data-act=keep]")
        settle()
        wait_js(pg, "document.querySelectorAll('#sus [data-sel]').length === 1", 8000)
        expect("保留後：可疑只剩 1 張、下面「已保留」有它（綠色標籤）",
               pg.locator('#sus [data-sel="%s"]' % s1).count() == 0 and pg.locator('#kept [data-sel="%s"]' % s1).count() == 1
               and "已保留（1 張）" in pg.inner_text("#kept") and pg.locator("#kept .st-kept").count() == 1, pg.inner_text("#kept")[:200])
        shot("data_kept")
        expect("資料庫：suspects 不含它、reviewed 記了它的類別",
               [r["name"] for r in dd.query("SELECT name FROM suspects")] == [s2]
               and dd.one("SELECT label FROM reviewed WHERE name = ?", (s1,))["label"] == "紅參")
        go("#/data?tab=acts", "#acts table")
        expect("操作紀錄有「保留訓練照片（標對了）」", "保留訓練照片（標對了）" in pg.inner_text("#acts"))
        go("#/folders/紅參/active", "#rscroll .thumbs")
        th = pg.locator('#rscroll .th:has([data-sel="%s"])' % s1)
        expect("訓練照片頁：這張顯示「已保留」、不顯示「像 黨參」", th.locator(".st-kept").count() == 1 and th.locator(".st-wrong").count() == 0)
        go("#/data?tab=suspects", "#kept .thumbs")
        click("#kept [data-selall]")
        click("#kept [data-act=unkeep]")
        settle()
        wait_js(pg, "document.querySelectorAll('#sus [data-sel]').length === 2", 8000)
        expect("取消保留：回到可疑清單，「已保留」消失", pg.locator('#sus [data-sel="%s"]' % s1).count() == 1 and pg.inner_text("#kept").strip() == "")
        g = pg.evaluate(DG)
        expect("問題資料頁整頁不捲", g["page"] <= 1, g)
        shot("data_keep")
        if not MQTT:                                      # a board still on v3.7.7: no `kept` view
            dd.save_diagnosis([(s1, "黨參", 0.7, 0.22)], "畫面測試：舊板子")
            n_err = len(errors)
            pg.route(lambda u: "/api/sql" in u and "kept" in urllib.parse.unquote(u),
                     lambda rt: rt.fulfill(status=400, content_type="application/json", body='{"error": "no such table: kept"}'))
            go("#/data?tab=suspects", "#sus .thumbs")
            wait_js(pg, "document.getElementById('kept').textContent.includes('比較舊')", 8000)
            expect("板子是舊版（沒有 kept）：資料管理照常顯示，可疑照片還在，沒有保留按鈕、提示更新板子",
                   pg.locator('#sus [data-sel="%s"]' % s1).count() == 1 and pg.locator("#sus [data-act=keep]").count() == 0
                   and "deploy_to_board.bat" in pg.inner_text("#kept") and "讀取失敗" not in pg.inner_text("#main"), pg.inner_text("#main")[:300])
            go("#/data?tab=fit", "#fit .kv")
            expect("舊板子：擬合度分頁也照常", "讀取失敗" not in pg.inner_text("#main"))
            pg.unroute_all()
            errors[n_err:] = [e for e in errors[n_err:]                # the 400s this part made on purpose
                              if not (e.startswith("HTTP 400") and "kept" in urllib.parse.unquote(e))]
        dd.save_diagnosis([], "畫面測試：清除")             # back to "not diagnosed" for the rest of the test

        print("== 板子上直接動檔案（不經網頁）→ 開著的頁面自己更新")
        go("#/folders/丹參/active", ".thumbs")
        n0 = pg.locator(".thumbs [data-sel]").count()
        d = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["丹參"])
        system.move_to_trash([os.path.join(d, sorted(f for f in os.listdir(d) if f.endswith(".jpg"))[0])])   # a photo, not _disabled/
        wait_js(pg, "document.querySelectorAll('.thumbs [data-sel]').length === %d" % (n0 - 1), 6000)
        expect("觸控螢幕刪照片 → 網頁 2 秒內少一張", True)
        system.save_training(jpeg("丹參"), "丹參")
        wait_js(pg, "document.querySelectorAll('.thumbs [data-sel]').length === %d" % n0, 6000)
        expect("觸控螢幕拍照 → 網頁自己多一張", True)

        print("== 所有頁面的數字一致")
        c = api("/api/state")["counts"]
        ft = files_truth()
        folders = {x["label"]: x for x in api("/api/folders")}
        expect("資料夾頁＝檔案", all(folders[l]["active"] == ft[l]["active"] and folders[l]["disabled"] == ft[l]["disabled"]
                                     for l in ft), (folders, ft))
        expect("總數＝檔案", c["photos"] == sum(v["active"] for v in ft.values()) and
               c["disabled"] == sum(v["disabled"] for v in ft.values()), (c, ft))
        tl = api("/api/timeline")
        expect("時間軸張數＝檔案", sum(b["active"] + b["disabled"] for b in tl["batches"]) ==
               sum(v["active"] + v["disabled"] for v in ft.values()))

        print("== 板子／網路很慢時換頁：畫面一定是網址那一頁（舊頁面晚到的資料不能蓋掉新頁面）")
        def page_is_history():
            return ("辨識紀錄（不含回收桶裡的）" in pg.inner_text("#main") and
                    pg.eval_on_selector_all("#nav a.on", "a => a.map(x => x.dataset.sec)") == ["history"] and
                    pg.inner_text("#crumbs").replace("\n", "").endswith("辨識紀錄") and pg.locator(".tree").count() == 0)
        slow = "window.__slow = {'/api/folders': 1500, '/api/dataset/': 1500, '/api/state': 1500}"
        for k in range(3):
            go("#/folders/其他/active", ".thumbs")
            pg.locator(".thumbs [data-sel]").nth(0).check()
            pg.evaluate(slow)
            click(".actbar [data-act=disable]")
            pg.wait_for_timeout(300)                       # the old page is now waiting for its slow data
            pg.evaluate("location.hash = '#/history'")
            pg.wait_for_timeout(3500)
            ok1 = page_is_history()
            pg.evaluate("window.__slow = {}")
            if not ok1:
                break
        expect("按「停用」後馬上換頁（3 次）：畫面＝辨識紀錄", ok1, (pg.inner_text("#crumbs"), pg.inner_text("#main")[:80]))
        go("#/folders/其他/active", ".thumbs")
        pg.evaluate(slow)
        system.save_training(jpeg("其他"), "其他")        # the board changes -> the open page reloads itself (slowly)
        pg.wait_for_timeout(2600)
        pg.evaluate("location.hash = '#/history'")
        pg.wait_for_timeout(3500)
        ok2 = page_is_history()
        pg.evaluate("window.__slow = {}")
        expect("板子自己更新時換頁：畫面＝辨識紀錄", ok2, (pg.inner_text("#crumbs"), pg.inner_text("#main")[:80]))
        ft = files_truth()
        expect("那 3 張真的停用了，資料夾頁也一致", ft["其他"]["disabled"] == {x["label"]: x for x in api("/api/folders")}["其他"]["disabled"] >= 3,
               (ft["其他"],))

        print("== 首頁（v3.5.4）：攝影機取代最新照片，整頁剛好一個畫面，最近 20 筆在自己的框裡捲")
        go("#/", "#camimg")
        wait_js(pg, "document.getElementById('camimg').src.startsWith('blob:')", 10000)
        s1 = pg.evaluate("document.getElementById('camimg').src")
        pg.wait_for_timeout(1500)
        expect("首頁攝影機畫面會一直更新", pg.evaluate("document.getElementById('camimg').src") != s1)
        wait_js(pg, "document.getElementById('campred').textContent.length > 0", 8000)
        expect("攝影機畫面上顯示目前模型的判斷", "目前模型" in pg.inner_text("#campred"), pg.inner_text("#campred"))
        f_area = api("/api/state")["recog_area"]
        expect("/api/state 給的辨識範圍＝程式實際用的 model.CENTER", f_area == model.CENTER, f_area)
        wait_js(pg, "!document.getElementById('camarea').hidden", 8000)
        r = pg.evaluate(AREA_JS, ["#camarea", "#camimg", f_area])
        expect("首頁攝影機畫面上有紅框，位置＝辨識看的中央正方形", r == "ok", r)
        expect("紅框上寫「辨識範圍」", pg.inner_text("#camarea") == "辨識範圍", pg.inner_text("#camarea"))
        heads = pg.eval_on_selector_all("#main h2", "a => a.map(x => x.firstChild.textContent.trim())")
        expect("首頁沒有「最新照片」，第一張卡片是攝影機", "最新照片" not in heads and heads[0] == "攝影機", heads)
        tops = pg.eval_on_selector_all(".homegrid > .card", "a => a.map(e => Math.round(e.getBoundingClientRect().top))")
        expect("上排 4 張卡片頂端對齊", len(tops) == 4 and max(tops) - min(tops) <= 1, tops)
        expect("遠端拍照等按鈕在攝影機下面", pg.locator(".camcard [data-cmd=capture]").count() == 1 and
               pg.locator(".camcard [data-cmd=record_stop]").count() == 1)
        for vw, vh in ((1280, 900), (1920, 910), (1440, 860)):
            pg.set_viewport_size({"width": vw, "height": vh})
            pg.wait_for_timeout(400)
            g = pg.evaluate("""() => { const r = document.querySelector('.recentcard').getBoundingClientRect(),
                c = document.querySelector('.camcard img').getBoundingClientRect(), sc = document.querySelector('.recentcard .scroll');
                return {page: document.documentElement.scrollHeight - innerHeight, bottom: Math.round(r.bottom), h: innerHeight,
                        camw: Math.round(c.width), camh: Math.round(c.height), box: sc ? [sc.scrollHeight, sc.clientHeight] : null}; }""")
            expect("%dx%d：整頁不用往下捲，最近 20 筆的框在畫面內" % (vw, vh), g["page"] <= 1 and g["bottom"] <= g["h"], g)
            expect("%dx%d：攝影機畫面夠大（寬 %d px）" % (vw, vh, g["camw"]), g["camw"] >= 380, g)
        pg.set_viewport_size({"width": 1280, "height": 900})
        rd = os.path.join(system.DIRS["results"], time.strftime("%Y%m%d"))      # more results than fit
        os.makedirs(rd, exist_ok=True)                    # the test may run past midnight: a new day's folder
        for i in range(25):
            when = time.localtime(time.time() + (2 if i == 24 else 0))   # the two-herb one is the latest
            stem = time.strftime("%H%M%S", when) + "_home%02d" % i
            open(os.path.join(rd, stem + ".jpg"), "wb").write(jpeg("丹參"))
            json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S", when), "label": "丹參", "conf": 0.8, "source": "photo",
                       "bbox": [40, 40, 80, 80], "found": True, "top": [["丹參", 0.8]],
                       "objects": [{"label": "丹參", "conf": 0.8, "box": [40, 40, 80, 80]}] + (
                           [{"label": "丹參", "conf": 0.6, "box": [90, 60, 115, 90]}] if i == 24 else [])},
                      open(os.path.join(rd, stem + ".json"), "w"))
        go("#/", "#camimg")
        wait_js(pg, "document.querySelectorAll('.recentcard tr[data-go]').length === 20", 10000)
        pg.wait_for_timeout(300)
        g = pg.evaluate("""() => { const sc = document.querySelector('.recentcard .scroll');
            return {page: document.documentElement.scrollHeight - innerHeight, sh: sc.scrollHeight, ch: sc.clientHeight}; }""")
        expect("20 筆塞不下：在框裡捲，整頁不捲", g["page"] <= 1 and g["sh"] > g["ch"] + 50, g)
        pg.mouse.move(640, 800)
        pg.mouse.wheel(0, 600)
        pg.wait_for_timeout(300)
        expect("滾輪捲的是最近 20 筆的框", pg.evaluate("document.querySelector('.recentcard .scroll').scrollTop") > 0
               and pg.evaluate("scrollY") == 0)
        # v3.7.7: the latest result's photo with its herb boxes in the 辨識結果 card
        last = api("/api/overview")["last"]
        wait_js(pg, "document.querySelector('#homephoto svg') !== null", 10000)
        hp = pg.evaluate("""() => { const p = document.getElementById('homephoto'), im = p.querySelector('img');
            return {src: im.getAttribute('src') || '', boxes: p.querySelectorAll('svg > g').length,
                    w: Math.round(p.getBoundingClientRect().width), inres: !!p.closest('[data-go^="#/result/"]')}; }""")
        expect("首頁辨識結果卡片有最新一筆的照片（兩塊藥材），框數＝物件數", len(last["objects"]) == 2 and hp["boxes"] == 2 and hp["inres"]
               and (MQTT or urllib.parse.unquote(hp["src"]).endswith(last["jpg"])), (hp, last["jpg"], len(last["objects"])))
        expect("首頁照片不會太大（寬 ≤ 320 px）", 100 <= hp["w"] <= 320, hp)
        for vw, vh in ((1280, 900), (1920, 910), (1440, 860), (1366, 768)):
            pg.set_viewport_size({"width": vw, "height": vh})
            pg.wait_for_timeout(400)
            g = pg.evaluate("""() => { const r = document.querySelector('.recentcard').getBoundingClientRect(), sc = document.querySelector('.recentcard .scroll'),
                cards = [...document.querySelectorAll('.homegrid > .card')].map(e => Math.round(e.getBoundingClientRect().height));
                return {page: document.documentElement.scrollHeight - innerHeight, bottom: Math.round(r.bottom), h: innerHeight,
                        box: sc.clientHeight, cards}; }""")
            expect("%dx%d（有照片）：整頁不捲，最近 20 筆的框還有 ≥ 120 px" % (vw, vh), g["page"] <= 1 and g["bottom"] <= g["h"]
                   and g["box"] >= 120, g)
            expect("%dx%d：辨識結果卡片沒有比攝影機卡片高" % (vw, vh), g["cards"][1] <= g["cards"][0] + 1, g)
        pg.set_viewport_size({"width": 1280, "height": 900})
        pg.wait_for_timeout(300)
        shot("home_fit")
        click("#homephoto")
        pg.wait_for_selector("#bigphoto", timeout=8000)
        h = pg.evaluate("location.hash")
        expect("點首頁照片＝打開這一筆的詳細頁", h == "#/result/%d" % last["id"], h)

        print("== 辨識紀錄 →「加入訓練照片」（v3.7.11）")
        pg.wait_for_selector("#totrainbox select", timeout=8000)
        expect("詳細頁有「加入訓練照片」：類別預設＝這筆的結果、同一種藥材沒有警告",
               pg.eval_on_selector("#totrain", "e => e.value") == "丹參" and pg.locator("#totrainbox .err").count() == 0
               and "照片裡只能有同一種藥材" in pg.inner_text("#totrainbox"), pg.inner_text("#totrainbox")[:200])
        h = pg.evaluate("""toTraining({id: 1, label: '月季花', added: [], objects: [{label: '月季花', conf: 0.36},
                           {label: '黨參', conf: 0.94}]})""")
        expect("結果有兩種（月季花 36%、黨參 94%）：預設選信心總和高的黨參，並提醒確認是同一種",
               "<option selected>黨參</option>" in h and "這張的結果有月季花、黨參" in h, h[:300])
        n0 = api("/api/collect")["counts"]["丹參"]
        click("[data-totrain]")
        pg.wait_for_selector("#totrainbox .ok", timeout=8000)
        n1 = api("/api/collect")["counts"]["丹參"]
        expect("按下去：丹參訓練照片多 1 張，頁面顯示「已加入：丹參」、辨識紀錄還在",
               n1 == n0 + 1 and "已加入：丹參" in pg.inner_text("#totrainbox") and pg.locator("#bigphoto img").count() == 1,
               (n0, n1, pg.inner_text("#totrainbox")[:120]))
        n_err = len(errors)
        click("[data-totrain]")
        pg.wait_for_timeout(800)
        errors[n_err:] = [e for e in errors[n_err:] if not (e.startswith("HTTP 400") and "result_to_training" in e)]   # on purpose
        expect("再按一次同一類：不會重複加入（提示已經加入過）", api("/api/collect")["counts"]["丹參"] == n1
               and "已經加入過" in pg.inner_text("#toast"), pg.inner_text("#toast"))
        added = api("/api/result/%d" % last["id"])["added"]
        post_api("/api/act", {"kind": "photo", "op": "trash", "keys": [a["name"] for a in added]})   # leave the counts as they were
        expect("移到回收桶後恢復原本張數", api("/api/collect")["counts"]["丹參"] == n0)
        shot("result_totrain")
        go("#/models", "table")       # v3.7.2: 辨識紀錄、訓練照片 now fill the window too; 模型 still scrolls as a page
        expect("其他頁面照常可以整頁捲（不受首頁影響）", not pg.evaluate("document.getElementById('main').classList.contains('fit')"))

        print("== 板子時間不對（v3.5.4：板子沒有電池時鐘、也沒有網路對時）")
        board.web.clock_offset = -(4 * 86400 + 18 * 3600)          # like the board: 11/21 while it is 11/26
        pg.goto(BASE + "#/")
        pg.reload()                                                # the clock is checked when the page starts
        login(pg)
        pg.wait_for_selector("#clockwarn", timeout=15000)
        cw = pg.inner_text("#clockwarn")
        expect("上方提示板子時間不對、慢了幾天", "慢了 4 天 18 小時" in cw and "用這台電腦的時間校正" in cw, cw)
        click("[data-fixclock]")
        pg.wait_for_selector("#confirm:not([hidden])")
        click("#confirm-no")
        pg.wait_for_timeout(500)
        expect("按取消＝不改時間", board.clock_set == [] and pg.locator("#clockwarn").count() == 1)
        click("[data-fixclock]")
        pg.wait_for_selector("#confirm:not([hidden])")
        click("#confirm-yes")
        settle()
        expect("按確定＝板子收到這台電腦的時間（差不到 5 秒）", len(board.clock_set) == 1 and abs(board.clock_set[0] - time.time()) < 5,
               board.clock_set)
        wait_js(pg, "!document.getElementById('clockwarn')", 8000)
        expect("校正後提示消失", pg.locator("#clockwarn").count() == 0)
        log = api("/api/sql?q=" + urllib.parse.quote("SELECT op, detail FROM actions WHERE op = '校正時間' ORDER BY id DESC LIMIT 1"))["rows"]
        expect("操作紀錄有「校正時間」", log and "→" in log[0][1], log)
        board.web.clock_offset = 0.0
        pg.goto(BASE + "#/")
        pg.reload()
        login(pg)
        pg.wait_for_selector("#camimg")
        pg.wait_for_timeout(800)
        expect("時間正確時不顯示提示", pg.locator("#clockwarn").count() == 0)

        print("== 遠端錄影、電源（和觸控螢幕一樣，電源要確認）")
        go("#/", "#camimg")
        k = len(UI.cmds)
        click("[data-cmd=record_start]")
        settle()
        click("[data-cmd=record_stop]")
        settle()
        expect("開始／停止錄影送到板子", UI.cmds[k:] == ["record_start", "record_stop"], UI.cmds[k:])
        # v3.7.21: video results box the herbs on the live camera (gone 2 s after the last one)
        objs = [{"label": "丹參", "conf": 0.97, "box": [40, 50, 80, 70]},
                {"label": "<img src=x onerror=window.__pwned=1>", "conf": 0.5, "box": [10, 10, 20, 20]}]

        def vidres(mode):
            # over MQTT: the real ego-xz7/result from the board's link; the board's own page here has no
            # MQTT login (not set up in this test), so the same message goes straight to its handler
            if MQTT:
                board.link.publish_result([["丹參", 0.97]], [40, 50, 80, 70], mode, force=True, objects=objs)
            else:
                from ego import mqtt_link
                pg.evaluate("m => camBoxes(m.mode === 'video' ? m : null)",
                            mqtt_link.make_result([["丹參", 0.97]], [40, 50, 80, 70], mode, objects=objs))
        vidres("video")
        wait_js(pg, "document.querySelectorAll('#camimg ~ svg.camboxes rect').length === 4", 8000)
        geo = pg.evaluate("""() => { const s = document.querySelector('svg.camboxes'), r = s.querySelector('rect');
            return {vb: s.getAttribute('viewBox'), x: +r.getAttribute('x'), y: +r.getAttribute('y'), w: +r.getAttribute('width'),
                    t: [...s.querySelectorAll('text')].map(e => e.textContent)}; }""")
        W, H_ = [float(v) for v in geo["vb"].split()[2:]]
        sd = min(W, H_) * model.CENTER
        f = sd / 128
        expect("影片辨識：即時畫面框出藥材（框在辨識範圍裡的正確位置）",
               abs(geo["x"] - ((W - sd) / 2 + 40 * f)) < 0.5 and abs(geo["y"] - ((H_ - sd) / 2 + 50 * f)) < 0.5
               and abs(geo["w"] - 41 * f) < 0.5, geo)
        expect("影片辨識框的文字（標籤是純文字）", geo["t"][0] == "1. 丹參 97%" and geo["t"][1].startswith("2. <img"), geo["t"])
        pg.wait_for_timeout(2600)
        expect("影片辨識停止後框自動消失", pg.locator("svg.camboxes").count() == 0)
        vidres("video")
        wait_js(pg, "document.querySelectorAll('svg.camboxes').length === 1", 8000)
        vidres("photo")
        wait_js(pg, "document.querySelectorAll('svg.camboxes').length === 0", 8000)
        expect("拍照結果不畫在即時畫面上", pg.locator("svg.camboxes").count() == 0)
        click("[data-cmd=capture]")
        settle()
        expect("遠端拍照送到板子", UI.cmds[-1:] == ["web_capture"], UI.cmds[-1:])
        go("#/system", "main .kv")
        ver = pg.inner_text("#verline")              # v3.7.6
        expect("系統頁顯示網頁和板子的版本，兩個一樣、沒有警告", ver.strip() == "網頁 %s・板子 %s" % (webserver.VERSION, webserver.VERSION), ver)
        vp = [int(x) for x in webserver.VERSION.split(".")]
        older = ["%d.%d.%d" % (vp[0], vp[1], vp[2] - 1), "%d.%d.5" % (vp[0], vp[1] - 1)]          # e.g. 3.7.9, 3.6.5
        newer = ["%d.%d.%d" % (vp[0], vp[1], vp[2] + 1), "%d.%d.%d" % (vp[0], vp[1], vp[2] + 10)]  # 3.7.11, 3.7.20
        ver = pg.evaluate("v => v.map(verLine)", older)
        expect("板子比網頁舊（%s）：提示重新部署" % "、".join(older), all("板子是舊的" in v and "deploy_to_board.bat" in v for v in ver), ver)
        ver = pg.evaluate("v => v.map(verLine)", newer)
        expect("網頁比板子舊（%s，版本號照數字比）：提示 Ctrl+F5" % "、".join(newer), all("網頁是舊的" in v for v in ver), ver)
        click("[data-power=reboot]")
        pg.wait_for_selector("#confirm:not([hidden])")
        expect("重新開機會先問", "重新開機" in pg.inner_text("#confirm-msg"))
        click("#confirm-no")
        pg.wait_for_timeout(2000)
        expect("按取消＝板子沒有重開", board.power == [], board.power)
        click("[data-power=poweroff]")
        click("#confirm-yes")
        settle()
        pg.wait_for_timeout(1800)
        expect("按確定＝關機（只一次）", board.power == ["poweroff"], board.power)

        print("== 從網頁訓練（和觸控螢幕的「模型訓練」同一個訓練器）")
        go("#/models", "#traincard")
        n_models = len(api("/api/models")["models"])
        for box in pg.locator("#trainf input[name=cls]").all():
            if box.get_attribute("value") not in ("紅參", "黨參"):
                box.uncheck()
            else:
                box.check()
        # 1) a long training: progress shows, 停止 asks first and keeps what was trained
        SLOW_TRAIN["on"] = True
        pg.select_option("#trainf select[name=epochs]", "2000")
        click("[data-train=new]")
        settle()
        try:
            wait_js(pg, "!document.getElementById('trainbadge').hidden", 8000)
        except AssertionError:
            print("DEBUG toast:", pg.inner_text("#toast"), "| train:", api("/api/train")["busy"], api("/api/train")["msg"],
                  "| form:", pg.evaluate("[...document.querySelectorAll('#trainf input:checked')].map(x=>x.value)"),
                  pg.eval_on_selector("#trainf select[name=epochs]", "e => e.value"))
            raise
        expect("訓練中：上方出現「訓練中 %」", "訓練中" in pg.inner_text("#trainbadge"), pg.inner_text("#trainbadge"))
        wait_js(pg, "document.querySelector('#trainprog .bar') !== null", 5000)
        expect("訓練中：進度條和「訓練新模型」鎖住", pg.locator("[data-train=new][disabled]").count() == 1)
        click("[data-train=stop]")
        pg.wait_for_selector("#confirm:not([hidden])")
        click("#confirm-yes")
        t_end = time.time() + 60
        while time.time() < t_end and (api("/api/train")["busy"] or len(api("/api/models")["models"]) <= n_models):
            pg.wait_for_timeout(300)
        wait_js(pg, "document.getElementById('trainbadge').hidden", 8000)
        wait_js(pg, "document.querySelectorAll('tr[data-go^=\"#/models/\"]').length === %d" % (n_models + 1), 8000)
        expect("停止後：已訓練的部分存成一代，訊息「已停止」", "已停止" in pg.inner_text("#trainprog") and
               len(api("/api/models")["models"]) == n_models + 1, pg.inner_text("#trainprog"))
        SLOW_TRAIN["on"] = False
        # 2) a short training to the end
        pg.select_option("#trainf select[name=epochs]", "100")
        click("[data-train=new]")
        settle()
        t_end = time.time() + 90
        while time.time() < t_end and (api("/api/train")["busy"] or len(api("/api/models")["models"]) <= n_models + 1):
            pg.wait_for_timeout(300)
        wait_js(pg, "document.querySelectorAll('tr[data-go^=\"#/models/\"]').length === %d" % (n_models + 2), 8000)
        ms = api("/api/models")
        expect("訓練完成：多一代模型，頁面＝資料庫", len(ms["models"]) == n_models + 2, (n_models, len(ms["models"])))
        expect("新模型只用了勾選的 2 類", set(str(ms["models"][0]["classes"]).replace("、", ",").split(",")) == {"紅參", "黨參"},
               ms["models"][0]["classes"])
        expect("訓練完自動改用新模型（和觸控螢幕一樣）", ms["active_model"] == ms["models"][0]["slot"], ms["active_model"])
        wait_js(pg, "document.getElementById('trainprog').textContent.includes('訓練完成')", 5000)
        expect("訓練訊息顯示完成", "訓練完成" in pg.inner_text("#trainprog"), pg.inner_text("#trainprog"))
        expect("訓練完成的同時，上方「訓練中」也消失（頁面與標頭一致）", pg.locator("#trainbadge").is_hidden(),
               (pg.inner_text("#trainbadge"), pg.inner_text("#trainprog"), {k: v for k, v in api("/api/train").items() if k in ("busy", "i", "n", "slot", "label", "message", "kind")}))
        shot("training")

        print("== 下載與影片" + ("（經過 MQTT）" if MQTT else ""))
        rid2 = api("/api/results?limit=5")["rows"][0]["id"]
        go("#/result/%d" % rid2, ".photo")
        with pg.expect_download(timeout=10000) as dl:
            click("text=下載照片")
        expect("下載照片：檔名是 .jpg", dl.value.suggested_filename.endswith(".jpg"), dl.value.suggested_filename)
        with pg.expect_download(timeout=10000) as dl:
            click("text=下載 JSON")
        expect("下載 JSON：檔名是 .json", dl.value.suggested_filename.endswith(".json"), dl.value.suggested_filename)
        go("#/history", "table")
        with pg.expect_download(timeout=10000) as dl:
            click("text=匯出 CSV")
        expect("匯出 CSV", dl.value.suggested_filename.endswith(".csv"), dl.value.suggested_filename)
        go("#/video/" + "clip_<b>x<b>", "table")
        if MQTT:
            wait_js(pg, "document.getElementById('vplay').src.startsWith('blob:')", 8000)
            expect("影片一格一格經 MQTT 播放", True)
            go("#/video/clip_20261123_101010", "table")
            wait_js(pg, "document.getElementById('vplay').src.startsWith('blob:')", 8000)
            click("text=看這格 >> nth=0")
            pg.wait_for_selector("#viewer:not([hidden]) img", timeout=8000)
            wait_js(pg, "document.querySelector('#viewer img').src.startsWith('blob:')", 8000)
            expect("「看這格」在頁面內的框顯示（不開新視窗）", True)
            click("[data-closeview]")
            pg.wait_for_selector("#viewer", state="hidden")
            go("#/folders/紅參/active", ".thumbs")
            wait_js(pg, "[...document.querySelectorAll('.thumbs img')].every(i => i.src.startsWith('blob:'))", 15000)
            expect("訓練照片縮圖全部經 MQTT 載入", pg.locator(".thumbs img.broken").count() == 0)
        else:
            expect("影片串流播放", "/stream" in pg.get_attribute("#vplay", "src"))
            go("#/folders/紅參/active", ".thumbs")
        n_pages = len(pg.context.pages)
        pg.locator(".thumbs a[href^='/files/training/dataset/']").first.click()
        pg.wait_for_selector("#viewer:not([hidden]) .areawrap img", timeout=8000)
        wait_js(pg, "!document.querySelector('#viewer .recogarea').hidden", 8000)
        expect("點訓練照片：在頁面內的框打開（不開新分頁）", len(pg.context.pages) == n_pages, len(pg.context.pages))
        r = pg.evaluate(AREA_JS, ["#viewer .recogarea", "#viewer .areawrap img", api("/api/state")["recog_area"]])
        expect("訓練照片上有紅框，位置＝辨識看的中央正方形", r == "ok", r)
        shot("viewer_area")
        pg.click("#areachk")
        expect("取消「顯示辨識範圍」紅框就消失", pg.evaluate(AREA_JS, ["#viewer .recogarea", "#viewer .areawrap img", 0.85]) == "hidden")
        pg.click("#areachk")
        expect("再勾回來紅框又出現", pg.evaluate(AREA_JS, ["#viewer .recogarea", "#viewer .areawrap img", api("/api/state")["recog_area"]]) == "ok")
        click("[data-closeview]")
        pg.wait_for_selector("#viewer", state="hidden")

        print("== 遠端拍訓練照片（和觸控螢幕的「訓練資料」一樣）")
        UI.cfg["live_learning"] = False
        go("#/collect", "#camimg")
        wait_js(pg, "document.getElementById('camimg').src.startsWith('blob:')", 10000)
        expect("攝影機預覽有畫面" + ("（經 MQTT）" if MQTT else ""), True)
        wait_js(pg, "!document.getElementById('camarea').hidden", 8000)
        r = pg.evaluate(AREA_JS, ["#camarea", "#camimg", api("/api/state")["recog_area"]])
        expect("拍訓練照片的攝影機畫面上有紅框，位置正確", r == "ok", r)
        # v3.7.3: the page does not scroll; 最近拍的 takes the rest of the right card; the camera shrinks on low windows
        CG = """() => { const pg = document.getElementById('colpage'), cam = document.getElementById('colcam'), side = document.getElementById('colside');
            const b = document.getElementById('rscroll'), r = document.getElementById('rrail'), a = side.querySelector('.actbar');
            const ph = cam.querySelector('.photo.cam').getBoundingClientRect();
            return {page: document.documentElement.scrollHeight - innerHeight, ih: innerHeight,
                    cam: Math.round(cam.getBoundingClientRect().bottom), side: Math.round(side.getBoundingClientRect().bottom),
                    photo: [Math.round(ph.width), Math.round(ph.height), Math.round(ph.bottom)],
                    box: b ? [b.scrollHeight, b.clientHeight] : null, rail: b && r ? [Math.round(r.getBoundingClientRect().left - b.getBoundingClientRect().right),
                    Math.round(r.getBoundingClientRect().height - b.getBoundingClientRect().height)] : null,
                    act: a ? Math.round(a.getBoundingClientRect().bottom) : null}; }"""
        for vw, vh in ((1280, 900), (1920, 950), (1366, 768)):
            pg.set_viewport_size({"width": vw, "height": vh})
            pg.wait_for_timeout(400)
            g = pg.evaluate(CG)
            expect("遠端拍訓練照片 %dx%d：整頁不捲，兩張卡片都在視窗內" % (vw, vh), g["page"] <= 1 and g["cam"] <= g["ih"] and g["side"] <= g["ih"], g)
            expect("遠端拍訓練照片 %dx%d：攝影機畫面完整（4:3、在卡片內）" % (vw, vh),
                   abs(g["photo"][0] * 3 - g["photo"][1] * 4) <= 8 and g["photo"][2] <= g["cam"] and g["photo"][0] >= 300, g)
            if g["box"]:
                expect("遠端拍訓練照片 %dx%d：最近拍的在框裡捲，捲動條在框右邊、同高；操作列看得到" % (vw, vh),
                       0 <= g["rail"][0] <= 12 and abs(g["rail"][1]) <= 2 and g["act"] <= g["ih"] and g["box"][1] >= 150, g)
            r = pg.evaluate(AREA_JS, ["#camarea", "#camimg", api("/api/state")["recog_area"]])
            expect("遠端拍訓練照片 %dx%d：紅框仍在攝影機畫面的中央正方形" % (vw, vh), r == "ok", r)
        pg.set_viewport_size({"width": 1366, "height": 700})        # too low: a normal page that scrolls, 最近拍的 keeps its size
        pg.wait_for_timeout(400)
        g = pg.evaluate(CG)
        expect("遠端拍訓練照片 1366x700（太矮）：改回一般可捲的頁面，最近拍的框不會被壓扁",
               not pg.evaluate("document.getElementById('colpage').classList.contains('colfit')") and g["box"][1] >= min(300, g["box"][0]), g)
        pg.set_viewport_size({"width": 1280, "height": 900})
        pg.wait_for_timeout(300)
        expect("選單亮在「訓練照片」、位置列正確", pg.eval_on_selector_all("#nav a.on", "a => a.map(x => x.dataset.sec)") == ["folders"]
               and pg.inner_text("#crumbs").replace("\n", "").endswith("訓練照片›遠端拍訓練照片"), pg.inner_text("#crumbs"))
        wait_js(pg, "document.getElementById('campred').textContent.startsWith('目前模型')", 6000)
        expect("預覽上顯示目前模型的判斷", pg.inner_text("#campred").startswith("目前模型"), pg.inner_text("#campred"))
        print("== 攝影機送來壞掉的畫面（v3.5.3：以前會顯示「伺服器錯誤：OSError」）")
        real_latest, BAD = UI.cam.latest, {"v": "mix"}
        def broken_latest():
            j, c = real_latest()
            if j is not None and (BAD["v"] == "all" or (BAD["v"] == "mix" and c % 2)):
                return j[:len(j) // 2], c                    # cut short, like a frame USB lost half of
            return j, c
        UI.cam.latest = broken_latest
        UI.cam.control_result = {"power_line_frequency": "ok", "auto_exposure": "ok", "exposure_time_absolute": "ok"}
        wait_js(pg, "document.getElementById('camhealth').textContent.includes('壞畫面')", 10000)
        bad_seen = []
        for _ in range(16):
            bad_seen.append(pg.inner_text("#camfps"))
            pg.wait_for_timeout(250)
        expect("一半畫面是壞的：預覽照常更新，不出現伺服器錯誤", not any("錯誤" in x for x in bad_seen) and any("張／秒" in x for x in bad_seen), bad_seen)
        expect("頁面寫出跳過了幾張壞畫面", "已自動跳過" in pg.inner_text("#camhealth"), pg.inner_text("#camhealth"))
        hl = pg.inner_text("#camhealth")
        UI.cam.control_actual = {"power_line_frequency": 2, "auto_exposure": 1, "exposure_time_absolute": 83}
        wait_js(pg, "document.getElementById('camhealth').textContent.includes('攝影機實際')", 6000)
        hl = pg.inner_text("#camhealth")
        expect("顯示防閃爍 60 Hz、手動曝光 8.3 ms 已設定，攝影機實際 8.3 ms", "防閃爍：60 Hz（已設定）" in hl
               and "曝光：手動 8.3 ms（已設定），攝影機實際 8.3 ms" in hl and "橫紋" not in hl, hl)
        UI.cam.control_actual = dict(UI.cam.control_actual, exposure_time_absolute=88)   # what the board showed on 11/26
        wait_js(pg, "document.getElementById('camhealth').textContent.includes('實際 8.8 ms')", 6000)
        expect("攝影機實際用 8.8 ms（設 83 卻變 88）：頁面照實寫出並提醒可能有橫紋",
               "可能有橫紋" in pg.inner_text("#camhealth"), pg.inner_text("#camhealth"))
        UI.cam.controls, UI.cam.control_actual = hw.camera_controls(2, 100), {}
        wait_js(pg, "document.getElementById('camhealth').textContent.includes('10.0 ms')", 6000)
        expect("曝光設成不是 1/120 秒的倍數：頁面提醒可能有橫紋", "可能有橫紋" in pg.inner_text("#camhealth"))
        UI.cam.controls, UI.cam.control_result = hw.camera_controls(2, 0), {"power_line_frequency": "ok", "auto_exposure": "ok"}
        wait_js(pg, "document.getElementById('camhealth').textContent.includes('曝光：自動')", 6000)
        expect("設成自動曝光：頁面寫自動，並提醒可能有橫紋", "可能出現橫紋" in pg.inner_text("#camhealth"))
        UI.cam.controls = hw.camera_controls(2, 83)
        UI.cam.control_result = {"power_line_frequency": "ok", "auto_exposure": "ok", "exposure_time_absolute": "Invalid argument"}
        wait_js(pg, "document.getElementById('camhealth').textContent.includes('攝影機不接受')", 6000)
        expect("攝影機不接受曝光設定：照實寫出來", "攝影機不接受：Invalid argument" in pg.inner_text("#camhealth"))
        UI.cam.control_result = {"power_line_frequency": "ok", "auto_exposure": "ok", "exposure_time_absolute": "ok"}
        ds_dir = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["丹參"])
        before = set(os.listdir(ds_dir))
        pg.click("[data-cl=丹參]")
        click("[data-col=burst]")
        t_end = time.time() + 25                  # over MQTT the request arrives a moment later: wait for the photos
        while time.time() < t_end and (len(set(os.listdir(ds_dir)) - before) < 10 or api("/api/collect")["busy"]):
            time.sleep(0.2)
        new = sorted(set(os.listdir(ds_dir)) - before)
        def opens(f):
            try:
                Image.open(os.path.join(ds_dir, f)).convert("RGB"); return True
            except Exception:
                return False
        expect("壞畫面時連拍：存下的 %d 張全部是好照片" % len(new), len(new) == 10 and all(opens(f) for f in new), (len(new), [f for f in new if not opens(f)]))
        api_trash = lambda names: post_api("/api/act", {"kind": "photo", "op": "trash", "keys": names})
        api_trash(new)                                     # back to how it was for the checks below
        n_err = len(errors)
        BAD["v"] = "all"
        wait_js(pg, "document.getElementById('camfps').textContent.includes('壞的')", 12000)
        expect("全部是壞畫面：說清楚是攝影機的問題（不是伺服器錯誤）", "USB" in pg.inner_text("#camfps") and "伺服器錯誤" not in pg.inner_text("#camfps"),
               pg.inner_text("#camfps"))
        from urllib.error import HTTPError
        try:
            api("/api/camera/frame")
            code, body = 200, {}
        except HTTPError as e:
            code, body = e.code, json.loads(e.read() or b"{}")
        expect("直接要畫面：HTTP 400 和說明（不是 500）", code == 400 and "壞的" in body.get("error", ""), (code, body))
        BAD["v"] = "none"
        wait_js(pg, "document.getElementById('camfps').textContent.includes('張／秒')", 12000)
        expect("攝影機恢復正常：預覽自己恢復", True)
        UI.cam.latest = real_latest
        planned400 = [e for e in errors[n_err:] if e.startswith("HTTP 400") and e.endswith("/api/camera/frame")]
        errors[n_err:] = [e for e in errors[n_err:] if e not in planned400]     # only the all-broken seconds are allowed a 400
        if not MQTT:                              # over MQTT the picture is not an HTTP request
            expect("只有全壞的那幾秒有 400（%d 次）" % len(planned400), len(planned400) >= 1)
        cnt = lambda: api("/api/collect")["counts"]["丹參"]
        c0 = cnt()
        pg.click("[data-cl=丹參]")
        click("[data-col=shot]")
        settle()
        expect("拍 1 張：丹參 +1（檔案）", cnt() == c0 + 1, (c0, cnt()))
        wait_js(pg, "[...document.querySelectorAll('[data-cl]')].some(b => b.textContent.includes('丹參') && b.textContent.includes('%d'))" % (c0 + 1), 5000)
        expect("頁面上的數字跟著變", True)
        click("[data-col=burst]")
        wait_js(pg, "document.getElementById('colbusy').textContent.includes('連拍中')", 4000)
        expect("連拍中：顯示剩幾張、拍照按鈕鎖住", pg.locator("[data-col=shot][disabled]").count() == 1)
        t_end = time.time() + 15
        while time.time() < t_end and api("/api/collect")["busy"]:
            pg.wait_for_timeout(300)
        expect("連拍 10 張：丹參 +10", cnt() == c0 + 11, (c0, cnt()))
        click("#vidbtn")
        pg.wait_for_timeout(1600)
        wait_js(pg, "document.getElementById('vidbtn').textContent.includes('停止')", 3000)
        click("#vidbtn")
        t_end = time.time() + 8
        while time.time() < t_end and api("/api/collect")["busy"]:
            pg.wait_for_timeout(200)
        k = cnt() - (c0 + 11)
        expect("錄影擷取中途按停止：有擷取到照片，而且停下來了", 3 <= k <= 12 and not api("/api/collect")["busy"], k)
        wait_js(pg, "document.getElementById('lastbatch').textContent.includes('錄影擷取')", 5000)
        trash0 = api("/api/state")["counts"]["trash"]
        # the just-captured photos are still loading into 最近拍的; undo moves them away -> those few loads
        # end in 404 (a person sees the photos before pressing undo): press it once they are on the page
        wait_js(pg, "[...document.querySelectorAll('#recent img')].every(i => i.complete)", 10000)
        click("#undobtn")
        settle()
        expect("復原上一批：那 %d 張移到回收桶（可還原）" % k, cnt() == c0 + 11 and api("/api/state")["counts"]["trash"] == trash0 + k,
               (cnt(), api("/api/state")["counts"]["trash"], trash0))
        vids = [r for r in api("/api/dataset/" + urllib.parse.quote("丹參"))["rows"] if r["source"] == "video"]
        expect("連拍＝照片來源、錄影擷取（已復原）不在使用中", not vids, len(vids))
        print("== 拍照頁下方：最近拍的照片，拍壞的直接刪")
        def newest(lab, n=None):                  # v3.7.13: every photo of the class, newest first (all pages)
            rows, off = [], 0
            while True:
                d = api("/api/dataset/" + urllib.parse.quote(lab) + "?state=active&offset=%d" % off)
                rows += d["rows"]
                off = len(rows)
                if not d["rows"] or off >= d["total"]:
                    break
            return [r["name"] for r in sorted(rows, key=lambda r: (str(r["time"]), r["name"]), reverse=True)][:n]
        wait_js(pg, "document.querySelectorAll('#recent [data-sel]').length === %d" % cnt(), 8000)
        shown = pg.eval_on_selector_all("#recent [data-sel]", "a => a.map(x => x.dataset.sel)")
        expect("顯示丹參的全部照片，最新的排第一", shown == newest("丹參"), (shown[:3], newest("丹參")[:3]))
        if MQTT:
            wait_js(pg, "[...document.querySelectorAll('#recent img')].every(i => i.src.startsWith('blob:'))", 10000)
            expect("縮圖經 MQTT 載入", True)
        victim = shown[0]
        pg.locator('#recent [data-sel="%s"]' % victim).check()
        click("#recent [data-act=trash]")
        pg.wait_for_selector("#confirm:not([hidden])")
        click("#confirm-yes")
        settle()
        wait_js(pg, "!document.querySelector('#recent [data-sel=\"%s\"]')" % victim, 6000)
        expect("勾選拍壞的那張 → 移到回收桶：檔案進回收桶、張數 -1", cnt() == c0 + 10 and os.path.exists(system.trash_path(
            os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["丹參"], victim))), (cnt(), c0))
        wait_js(pg, "document.querySelectorAll('#recent [data-sel]').length === %d" % cnt(), 6000)
        expect("刪掉後清單跟著更新", pg.eval_on_selector_all("#recent [data-sel]", "a => a.map(x => x.dataset.sel)") == newest("丹參"))
        click("[data-col=shot]")
        settle()
        wait_js(pg, "document.querySelector('#recent [data-sel]').dataset.sel === %s" % json.dumps(newest("丹參")[0]), 6000)
        expect("再拍一張：馬上出現在最前面", True)
        pg.click("[data-cl=黨參]")
        wait_js(pg, "document.querySelector('#recent h3').textContent.includes('黨參')", 6000)
        expect("換類別：最近照片換成黨參的", pg.eval_on_selector_all("#recent [data-sel]", "a => a.map(x => x.dataset.sel)") == newest("黨參"))
        print("== 最近拍的照片：右邊有捲軸，可以往下捲到更早的")
        for _ in range(70):                       # 黨參 now has far more than fits in the box
            system.save_training(jpeg("黨參"), "黨參", "cam")
            time.sleep(0.002)
        n_d = lambda: api("/api/collect")["counts"]["黨參"]
        # a redraw can land in the middle of the 70 saves (MQTT is slower): wait for the one after the last save
        wait_js(pg, "document.querySelector('#recent h3').textContent.includes(%s)" % json.dumps("共 %d 張" % n_d()), 15000)
        wait_js(pg, "document.querySelectorAll('#recent [data-sel]').length === %d" % n_d(), 10000)
        settle()
        expect("照片很多時（黨參 %d 張）全部都放，最新的排第一（v3.7.13：以前只放最新 60 張）" % n_d(),
               pg.eval_on_selector_all("#recent [data-sel]", "a => a.map(x => x.dataset.sel)") == newest("黨參"))
        for _ in range(205 - n_d()):              # more than one page of the folder API (200)
            system.save_training(jpeg("黨參"), "黨參", "cam")
            time.sleep(0.002)
        wait_js(pg, "document.querySelector('#recent h3').textContent.includes(%s)" % json.dumps("共 %d 張" % n_d()), 20000)
        wait_js(pg, "document.querySelectorAll('#recent [data-sel]').length === %d" % n_d(), 15000)
        settle()
        expect("超過 200 張（黨參 %d 張）也全部放進來（分頁讀完）" % n_d(),
               pg.eval_on_selector_all("#recent [data-sel]", "a => a.map(x => x.dataset.sel)") == newest("黨參"))
        RAIL = """() => { const b = document.getElementById('rscroll'), r = document.getElementById('rrail'), t = document.getElementById('rthumb');
            const br = b.getBoundingClientRect(), rr = r.getBoundingClientRect(), tr = t.getBoundingClientRect(), cs = getComputedStyle(b);
            return {sh: b.scrollHeight, ch: b.clientHeight, h: br.height, oy: cs.overflowY, top: b.scrollTop, max: b.scrollHeight - b.clientHeight,
                    rail: [rr.left, rr.top, rr.width, rr.height], vis: getComputedStyle(r).visibility, bright: br.right,
                    th: [tr.top - rr.top, tr.height], head: document.querySelector('#recent h3').textContent}; }"""
        geo = pg.evaluate(RAIL)
        expect("照片放在自己的捲動框裡（框高 ≤ 422 px，內容比框高）", geo["oy"] == "auto" and geo["h"] <= 422 and geo["sh"] > geo["ch"] + 50, geo)
        expect("框的右邊有一條看得到的捲動條，和框一樣高", geo["vis"] == "visible" and geo["rail"][0] >= geo["bright"] and geo["rail"][2] >= 14
               and abs(geo["rail"][3] - geo["h"]) <= 2, geo)
        expect("捲動條的把手在最上面、長度＝看得到的比例", geo["th"][0] <= 2 and 28 <= geo["th"][1] < geo["rail"][3] * 0.5, geo)
        expect("標題提示可以往下捲", "往下捲看更早的" in geo["head"] and "共 %d 張" % n_d() in geo["head"], geo["head"])
        pg.mouse.move(*pg.evaluate("() => { const r = document.getElementById('rscroll').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }"))
        y0 = pg.evaluate("scrollY")
        for _ in range(80):                       # until the bottom (205 photos: about 10000 px)
            pg.mouse.wheel(0, 400)
            pg.wait_for_timeout(40)
            if pg.evaluate("() => { const b = document.getElementById('rscroll'); return b.scrollTop >= b.scrollHeight - b.clientHeight - 2; }"):
                break
        st = pg.evaluate("() => { const b = document.getElementById('rscroll'); return [b.scrollTop, b.scrollHeight - b.clientHeight]; }")
        expect("用滑鼠滾輪在框裡捲：框捲到底，整頁不跟著捲", st[0] >= st[1] - 2 and st[0] > 0 and pg.evaluate("scrollY") == y0, (st, y0, pg.evaluate("scrollY")))
        g2 = pg.evaluate(RAIL)
        expect("捲到底時把手跟著到最下面", abs(g2["th"][0] + g2["th"][1] - g2["rail"][3]) <= 4, g2)
        tx, ty = g2["rail"][0] + g2["rail"][2] / 2, g2["rail"][1] + g2["th"][0] + g2["th"][1] / 2
        pg.mouse.move(tx, ty); pg.mouse.down(); pg.mouse.move(tx, ty - 1000, steps=8); pg.mouse.up()
        expect("把手往上拖到頂：框回到最上面", pg.evaluate(RAIL)["top"] <= 1, pg.evaluate(RAIL))
        g3 = pg.evaluate(RAIL)
        pg.mouse.click(g3["rail"][0] + g3["rail"][2] / 2, g3["rail"][1] + g3["rail"][3] - 10)
        g4 = pg.evaluate(RAIL)
        expect("點把手下面的空白：往下捲一頁", g4["ch"] * 0.8 <= g4["top"] <= g4["ch"], g4)
        pg.mouse.click(g3["rail"][0] + g3["rail"][2] / 2, g3["rail"][1] + 4)
        pg.wait_for_timeout(100)
        g7 = pg.evaluate(RAIL)
        expect("點把手上面的空白：往上捲一頁", abs(g7["top"] - max(0, g4["top"] - g4["ch"] * 0.9)) <= 2, (g4, g7))
        pg.mouse.move(*pg.evaluate("() => { const r = document.getElementById('rscroll').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }"))
        for _ in range(80):                       # until the bottom (205 photos: about 10000 px)
            pg.mouse.wheel(0, 400)
            pg.wait_for_timeout(40)
            if pg.evaluate("() => { const b = document.getElementById('rscroll'); return b.scrollTop >= b.scrollHeight - b.clientHeight - 2; }"):
                break
        st = pg.evaluate("() => { const b = document.getElementById('rscroll'); return [b.scrollTop, b.scrollHeight - b.clientHeight]; }")
        old = newest("黨參")[-1]                  # the oldest one shown, at the very bottom of the box
        vis = pg.evaluate("""(n) => { const e = document.querySelector('#recent [data-sel="' + n + '"]').closest('.th').getBoundingClientRect(),
            b = document.getElementById('rscroll').getBoundingClientRect(); return e.top >= b.top - 1 && e.bottom <= b.bottom + 1; }""", old)
        expect("捲到底看得到最早的那張", vis)
        pg.locator('#recent [data-sel="%s"]' % old).check()
        click("#recent [data-act=trash]")
        pg.wait_for_selector("#confirm:not([hidden])")
        click("#confirm-yes")
        settle()
        wait_js(pg, "!document.querySelector('#recent [data-sel=\"%s\"]')" % old, 6000)
        wait_js(pg, "document.querySelectorAll('#recent [data-sel]').length === %d" % n_d(), 6000)
        expect("捲到底刪掉最早那張：進回收桶，清單少一張", os.path.exists(system.trash_path(os.path.join(
            system.DIRS["dataset"], system.CLASS_DIRS["黨參"], old))) and
            pg.eval_on_selector_all("#recent [data-sel]", "a => a.map(x => x.dataset.sel)") == newest("黨參"))
        st2, mx2 = pg.evaluate("() => { const b = document.getElementById('rscroll'); return [b.scrollTop, b.scrollHeight - b.clientHeight]; }")
        # the list is one photo shorter: if that emptied the last row, the box can only go as far as its new bottom
        expect("重畫之後還停在原本捲到的位置（不會跳回最上面）", st2 > st[0] - 150 or (st2 >= mx2 - 2 and st2 > 0), (st2, mx2, st[0]))
        system.save_training(jpeg("黨參"), "黨參", "cam")          # a new photo arrives in the background
        wait_js(pg, "document.querySelector('#recent [data-sel]').dataset.sel === %s" % json.dumps(newest("黨參")[0]), 8000)
        st3 = pg.evaluate("document.getElementById('rscroll').scrollTop")   # compared with just before the new photo
        expect("背景來了新照片：排到第一張，捲動位置不變", st3 > st2 - 150, (st3, st2, st[0]))   # the browser may keep the shown photos in place
        g5 = pg.evaluate(RAIL)
        expect("重畫之後捲動條還在、把手位置對得上", g5["vis"] == "visible" and abs(g5["th"][0] - (g5["rail"][3] - g5["th"][1]) * g5["top"] / g5["max"]) <= 3, g5)
        pg.click("[data-cl=丹參]")
        wait_js(pg, "document.querySelector('#recent h3').textContent.includes('丹參')", 6000)
        g6 = pg.evaluate(RAIL)
        expect("換類別時框回到最上面；照片少時捲動條自動藏起來（丹參 %d 張）" % cnt(), g6["top"] == 0 and
               (g6["vis"] == "hidden") == (g6["sh"] <= g6["ch"] + 1), g6)
        pg.click("[data-cl=黨參]")
        wait_js(pg, "document.querySelector('#recent h3').textContent.includes('黨參')", 6000)
        if MQTT:
            wait_js(pg, "[...document.querySelectorAll('#recent img')].every(i => i.src.startsWith('blob:'))", 20000)
            expect("全部縮圖都經 MQTT 載入", pg.locator("#recent img.broken").count() == 0)
        shot("collect_scroll")
        pg.click("[data-cl=丹參]")
        pg.click("#livechk")
        pg.wait_for_timeout(800)
        expect("即時學習開關會改板子的設定", UI.cfg.get("live_learning") is True)
        pg.click("#livechk")
        pg.wait_for_timeout(800)
        expect("再按一次關掉", UI.cfg.get("live_learning") is False)
        shot("collect")

        print("== 從筆電上傳照片")
        go("#/folders/其他/active", ".thumbs")
        up_dir = tempfile.mkdtemp(prefix="egoup_")
        Image.new("RGB", (1600, 1200), (90, 140, 60)).save(os.path.join(up_dir, "a.jpg"), "JPEG")
        Image.new("RGB", (500, 400), (60, 90, 140)).save(os.path.join(up_dir, "b.png"), "PNG")
        open(os.path.join(up_dir, "notes.txt"), "w").write("不是照片")
        jpgs = lambda: [f for f in os.listdir(os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["其他"])) if f.endswith(".jpg")]
        n_other = len(jpgs())
        with pg.expect_file_chooser() as fc:
            pg.click("[data-upload]")
        LAST["n"] = pg.evaluate("window.__toasts || 0")
        fc.value.set_files([os.path.join(up_dir, f) for f in ("a.jpg", "b.png", "notes.txt")])
        wait_js(pg, "document.getElementById('toast').textContent.includes('上傳完成')", 20000)
        msg = pg.inner_text("#toast")
        expect("上傳結果：2 張成功、1 張（文字檔）沒有上傳", "上傳完成：2 張" in msg and "1 張沒有上傳" in msg, msg)
        ups = [f for f in os.listdir(os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["其他"])) if f.startswith("up_")]
        expect("板子上多 2 張 up_ 開頭的照片", len(ups) == 2 and len(jpgs()) == n_other + 2, (ups, n_other, len(jpgs())))
        rows = api("/api/dataset/" + urllib.parse.quote("其他"))["rows"]
        expect("上傳的照片來源記為「網路」", sorted(r["source"] for r in rows if r["name"].startswith("up_")) == ["web", "web"])
        big = Image.open(os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["其他"], sorted(ups)[0]))
        expect("上傳的照片縮成 640 像素以內", max(big.size) <= 640, big.size)
        wait_js(pg, "document.querySelectorAll('.thumbs [data-sel]').length === %d" % (n_other + 2), 6000)
        expect("頁面自己多出 2 張", True)

        print("== 打包下載訓練照片")
        # the upload above makes the page redraw a few times; a click that lands while the button is being
        # replaced is lost (the same happens to a person, who clicks again) -> click on a drawn page
        wait_js(pg, "!window.EGO_RENDERING", 15000)
        pg.wait_for_timeout(300)
        wait_js(pg, "!window.EGO_RENDERING", 15000)
        try:
            with pg.expect_download(timeout=15000) as dl:
                pg.click("[data-zip]")
            dl.value.path()
        except Exception as e:
            info = pg.evaluate("() => ({toast: (document.getElementById('toast') || {}).textContent, rendering: window.EGO_RENDERING,"
                               " button: !!document.querySelector('[data-zip]')})")
            expect("下載 zip：按一次就開始下載", False, (type(e).__name__, info))
            with pg.expect_download(timeout=15000) as dl:   # go on with the rest of the checks
                pg.click("[data-zip]")
        zn = zipfile.ZipFile(dl.value.path()).namelist()
        total = api("/api/dataset/" + urllib.parse.quote("其他"))["total"]
        expect("zip 裡的照片數＝資料夾的張數（%d）" % total, len(zn) == total and all(n.startswith("其他/") for n in zn), (len(zn), total))
        expect("zip 檔名", dl.value.suggested_filename.endswith(".zip"), dl.value.suggested_filename)

        print("== 從 SD 卡匯入")
        r0, d0 = api("/api/collect")["counts"]["紅參"], api("/api/collect")["counts"]["黨參"]
        go("#/folders", ".tree")
        pg.click("[data-importsd]")
        pg.wait_for_selector("#confirm:not([hidden])")
        click("#confirm-yes")
        settle()
        t_end = time.time() + 20
        while time.time() < t_end and api("/api/train")["busy"]:
            pg.wait_for_timeout(300)
        tr = api("/api/train")
        cc = api("/api/collect")["counts"]
        expect("SD 匯入：紅參 +2、黨參 +1", cc["紅參"] == r0 + 2 and cc["黨參"] == d0 + 1, (r0, d0, cc["紅參"], cc["黨參"]))
        expect("匯入完成的訊息", "匯入完成" in (tr["msg"] or ""), tr["msg"])
        api_before = (cc["紅參"], cc["黨參"])
        click("[data-importsd]")
        click("#confirm-yes")
        settle()
        t_end = time.time() + 20
        while time.time() < t_end and api("/api/train")["busy"]:
            pg.wait_for_timeout(300)
        cc = api("/api/collect")["counts"]
        expect("再匯入一次不會重複", (cc["紅參"], cc["黨參"]) == api_before, (api_before, cc))

        print("== 辨識紀錄、訓練照片（v3.7.2）：整頁不捲，清單在自己的框裡捲；照片框裡畫出找到的藥材")
        FG = """(card) => { const b = document.getElementById('rscroll'), r = document.getElementById('rrail'), c = document.getElementById(card);
            const br = b.getBoundingClientRect(), rr = r.getBoundingClientRect(), cr = c.getBoundingClientRect();
            return {page: document.documentElement.scrollHeight - innerHeight, sh: b.scrollHeight, ch: b.clientHeight,
                    rail: [Math.round(rr.left - br.right), Math.round(rr.height - br.height)], vis: getComputedStyle(r).visibility,
                    bottom: Math.round(cr.bottom), ih: innerHeight}; }"""
        for name, h, sel, card in (("辨識紀錄", "#/history", "#rscroll table", "histcard"),
                                   ("訓練照片（黨參，照片很多）", "#/folders/黨參/active", "#rscroll .thumbs", "folderpage")):
            go(h, sel)
            g = pg.evaluate(FG, card)
            expect("%s：整頁不捲、卡片在視窗內" % name, g["page"] <= 1 and g["bottom"] <= g["ih"], g)
            expect("%s：清單在自己的框裡捲，捲動條在框右邊、和框同高" % name, g["sh"] > g["ch"] and g["vis"] == "visible"
                   and 0 <= g["rail"][0] <= 12 and abs(g["rail"][1]) <= 2, g)
            pg.mouse.move(*pg.evaluate("() => { const r = document.getElementById('rscroll').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }"))
            pg.mouse.wheel(0, 400)
            pg.wait_for_timeout(200)
            expect("%s：滾輪捲的是框，整頁不動" % name, pg.evaluate("document.getElementById('rscroll').scrollTop") > 0 and pg.evaluate("scrollY") == 0)
        shot("folders_fit")
        expect("訓練照片：操作列（停用、移到回收桶）不用捲就看得到",
               pg.evaluate("document.querySelector('#photocard .actbar').getBoundingClientRect().bottom") <= pg.evaluate("innerHeight"))
        go("#/folders/紅參/active", "#rscroll .thumbs")
        links = pg.locator("#rscroll .thumbs a[href^='/files/training/dataset/']")
        for k in range(links.count()):                       # a photo in which the recognizer does find the herb
            href = links.nth(k).get_attribute("href")
            rel = "/".join(urllib.parse.unquote(x) for x in href[len("/files/"):].split("/"))
            truth = model.find_herbs(os.path.join(system.HOME, rel))
            if truth["found"]:
                break
        one = pg.locator("#rscroll .thumbs a[href='%s']" % href)   # by href: the list may be redrawn meanwhile
        one.scroll_into_view_if_needed()
        one.click()
        pg.wait_for_selector("#viewer:not([hidden]) .areawrap img", timeout=8000)
        wait_js(pg, "document.getElementById('herbinfo') && !document.getElementById('herbinfo').textContent.includes('中')", 10000)
        hb = pg.evaluate("""() => { const im = document.querySelector('#viewer .areawrap img').getBoundingClientRect();
            return [...document.querySelectorAll('#viewer .herbbox')].map(e => { const r = e.getBoundingClientRect();
              return [(r.left - im.left) / im.width, (r.top - im.top) / im.height, (r.right - im.left) / im.width, (r.bottom - im.top) / im.height]; }); }""")
        want = [[x[0] / truth["w"], x[1] / truth["h"], x[2] / truth["w"], x[3] / truth["h"]] for x in truth["boxes"]]
        expect("照片框：綠框＝辨識程式在這張照片找到的藥材（位置誤差 < 1%）", truth["found"] and len(hb) == len(want) and
               all(abs(a - b) < 0.01 for u, v in zip(hb, want) for a, b in zip(u, v)), (hb, want))
        expect("照片框：寫出找到幾塊", ("找到 %d 塊藥材" % len(want)) in pg.inner_text("#herbinfo"), pg.inner_text("#herbinfo"))
        shot("viewer_herbbox")
        # v3.7.28: the page redrawn in the background while the boxes are on their way (the board busy
        # training): the boxes still come, no "讀不到藥材框：undefined"
        pg.click("[data-closeview]")
        pg.wait_for_selector("#viewer", state="hidden")
        pg.route("**/api/photobox*", lambda route: (time.sleep(1.2), route.continue_()))
        one.click()
        pg.wait_for_selector("#viewer:not([hidden]) .areawrap img", timeout=8000)
        pg.wait_for_timeout(300)
        pg.evaluate("render(true)")
        wait_js(pg, "document.getElementById('herbinfo') && !document.getElementById('herbinfo').textContent.includes('中')", 10000)
        pg.unroute("**/api/photobox*")
        expect("照片框：背景重畫頁面時藥材框照樣出來（不會「讀不到藥材框：undefined」）",
               "undefined" not in pg.inner_text("#herbinfo") and pg.locator("#viewer .herbbox").count() == len(want),
               (pg.inner_text("#herbinfo"), pg.locator("#viewer .herbbox").count()))
        pg.click("#areachk")
        expect("照片框：取消勾選，紅框和綠框都消失", pg.evaluate("[...document.querySelectorAll('#viewer .recogarea, #viewer .herbbox')].every(e => e.hidden)"))
        pg.click("[data-closeview]")
        pg.wait_for_selector("#viewer", state="hidden")

        print("== 回收桶（v3.6.3）：整頁不捲，照片在自己的框裡捲，捲動條在框的右邊")
        many = newest("黨參", 60)
        post_api("/api/act", {"kind": "photo", "op": "trash", "keys": many})
        go("#/trash?kind=photo", "#rscroll .thumbs")
        settle()
        TG = """() => { const b = document.getElementById('rscroll'), r = document.getElementById('rrail'), t = document.getElementById('rthumb'),
            c = document.getElementById('trashcard'), a = c.querySelector('.actbar');
            const br = b.getBoundingClientRect(), rr = r.getBoundingClientRect(), cr = c.getBoundingClientRect(), ar = a.getBoundingClientRect();
            return {page: document.documentElement.scrollHeight - innerHeight, sh: b.scrollHeight, ch: b.clientHeight, top: b.scrollTop,
                    oy: getComputedStyle(b).overflowY, rail: [rr.left - br.right, rr.width, Math.round(rr.height - br.height)],
                    vis: getComputedStyle(r).visibility, cardBottom: cr.bottom, act: ar.bottom, ih: innerHeight, th: t.getBoundingClientRect().height}; }"""
        g = pg.evaluate(TG)
        expect("回收桶：整頁不會上下捲（瀏覽器右邊沒有捲軸）", g["page"] <= 1, g)
        expect("回收桶：照片在自己的框裡捲（內容比框高）", g["oy"] == "auto" and g["sh"] > g["ch"] + 100, g)
        expect("回收桶：捲動條在框的右邊、看得到、和框一樣高", g["vis"] == "visible" and 0 <= g["rail"][0] <= 12 and g["rail"][1] >= 14
               and abs(g["rail"][2]) <= 2, g)
        expect("回收桶：卡片剛好到視窗底，操作列（還原、永久刪除）不用捲就看得到", g["cardBottom"] <= g["ih"] and g["act"] <= g["ih"], g)
        pg.mouse.move(*pg.evaluate("() => { const r = document.getElementById('rscroll').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }"))
        for _ in range(4):
            pg.mouse.wheel(0, 300)
            pg.wait_for_timeout(60)
        g2 = pg.evaluate(TG)
        expect("回收桶：滾輪捲的是框，整頁不動", g2["top"] > 0 and pg.evaluate("scrollY") == 0, (g2["top"], pg.evaluate("scrollY")))
        pg.evaluate("() => { const b = document.getElementById('rscroll'); b.scrollTop = 0; b.dispatchEvent(new Event('scroll')); }")
        pg.wait_for_timeout(100)
        rail = pg.evaluate("() => { const r = document.getElementById('rrail').getBoundingClientRect(); return [r.x + r.width / 2, r.bottom - 6]; }")
        pg.mouse.click(*rail)
        pg.wait_for_timeout(150)
        g4 = pg.evaluate(TG)
        expect("回收桶：點捲動條下方，框往下捲一頁", g4["ch"] * 0.8 <= g4["top"] < g4["sh"] - g4["ch"], g4)
        ANCH = """() => { const b = document.getElementById('rscroll'), bt = b.getBoundingClientRect().top;
            const e = [...b.querySelectorAll('[data-sel]')].map(x => x.closest('.th')).find(e => e.getBoundingClientRect().bottom > bt + 1);
            return [e.querySelector('[data-sel]').dataset.sel, Math.round(e.getBoundingClientRect().top - bt)]; }"""
        a0 = pg.evaluate(ANCH)
        post_api("/api/act", {"kind": "photo", "op": "trash", "keys": newest("黨參", 1)})      # someone else adds to the bin (at the top)
        wait_js(pg, "document.querySelector('#trashcard .tabs a.on').textContent.includes('（%d）')" % sum(1 for x in api("/api/trash") if x["kind"] == "photo"), 10000)
        settle()
        a1 = pg.evaluate("""(k) => { const b = document.getElementById('rscroll'), c = [...b.querySelectorAll('[data-sel]')].find(x => x.dataset.sel === k);
            return c ? Math.round(c.closest('.th').getBoundingClientRect().top - b.getBoundingClientRect().top) : null; }""", a0[0])
        expect("回收桶：頁面自己更新後（上面多了一張），框裡原本那張照片還在同一個高度", a1 is not None and abs(a1 - a0[1]) <= 2
               and pg.evaluate(TG)["page"] <= 1, (a0, a1))
        # drag the bar while the page redraws itself (someone else changes the bin): the drag must not be cut off
        th = pg.evaluate("() => { const t = document.getElementById('rthumb').getBoundingClientRect(); return [t.x + t.width / 2, t.y + t.height / 2]; }")
        pg.mouse.move(*th); pg.mouse.down(); pg.mouse.move(th[0], th[1] + 40, steps=4)
        n_before = sum(1 for x in api("/api/trash") if x["kind"] == "photo")
        post_api("/api/act", {"kind": "photo", "op": "trash", "keys": newest("黨參", 1)})
        pg.wait_for_timeout(2500)                  # the redraw is due now (and has to wait for the drag)
        pg.mouse.move(th[0], th[1] - 1000, steps=8); pg.mouse.up()
        expect("回收桶：拖捲動條時頁面剛好要更新，拖拉不會中斷（拖到頂＝框到最上面）", pg.evaluate(TG)["top"] <= 1, pg.evaluate(TG))
        wait_js(pg, "document.querySelector('#trashcard .tabs a.on').textContent.includes('（%d）')" % (n_before + 1), 10000)
        expect("回收桶：放開後頁面才更新（張數 +1）", True)
        settle()
        vk = pg.evaluate("() => { const b = document.getElementById('rscroll'); const cs = [...b.querySelectorAll('[data-sel]')];"
                         " const v = cs.find(c => { const r = c.getBoundingClientRect(), br = b.getBoundingClientRect(); return r.top >= br.top && r.bottom <= br.bottom; });"
                         " return v && v.dataset.sel; }")
        pg.locator('#rscroll [data-sel="%s"]' % vk).check()
        click("#trashcard .actbar [data-act=purge]")
        pg.wait_for_selector("#confirm:not([hidden])")
        click("#confirm-yes")
        settle()
        left = [x["key"] for x in api("/api/trash")]
        expect("回收桶：在框裡勾一張 → 永久刪除，那張真的不見了", vk not in left and
               pg.locator('#rscroll [data-sel="%s"]' % vk).count() == 0, vk)
        shot("trash_fit")

        print("== 手機寬度（390 px）")
        mob = ctx.new_page()
        mob.set_viewport_size({"width": 390, "height": 844})
        mob.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        for h, sel in (("#/collect", "#camimg"), ("#/", "#camimg"), ("#/folders/紅參/active", ".thumbs"), ("#/folders/其他/active", ".thumbs"), ("#/data?tab=sql", "#sqlout"),
                       ("#/trash", ".tabs"), ("#/models", "table")):
            mob.goto(BASE + h)
            login(mob)
            mob.wait_for_selector(sel)
            mob.wait_for_timeout(300)
            worst = (0, [])
            for _ in range(6):            # measure several times while images load and the page redraws
                r = mob.evaluate("""() => [document.documentElement.scrollWidth - innerWidth,
                    [...document.querySelectorAll('body *')].filter(e => { const b = e.getBoundingClientRect();
                      return b.width > 0 && b.right > innerWidth + 1; }).slice(0, 6).map(e => e.tagName + '.' + (typeof e.className === 'string' ? e.className : '') + ' ' + Math.round(e.getBoundingClientRect().right))]""")
                if r[0] > worst[0]:
                    chain = mob.evaluate("""() => { const t = [...document.querySelectorAll('table')].find(e => e.getBoundingClientRect().right > innerWidth + 1);
                      const out = []; for (let e = t; e; e = e.parentElement) { const b = e.getBoundingClientRect(), cs = getComputedStyle(e);
                        out.push(e.tagName + '.' + e.className + '#' + e.id + ' w=' + Math.round(b.width) + ' ov=' + cs.overflowX + ' disp=' + cs.display); }
                      return out; }""")
                    worst = (r[0], r[1] + chain)
                mob.wait_for_timeout(250)
            sw, wide = worst
            expect("手機 %s：不會左右捲" % h, sw <= 1, (sw, wide))
            mob.screenshot(path=os.path.join(SHOTS, "phone_" + h.strip("#/").replace("/", "_").replace("?", "_") + ".png"),
                           full_page=True)

        print("== 整體")
        expect("沒有任何瀏覽器對話框（alert／prompt／confirm）", not dialogs, dialogs)
        planned = ("/api/result/999999", "/api/model/model_nope", "/api/video/nope", "/api/batch/xx%401")
        unexpected = [e for e in errors if not any(x in e for x in planned) and "favicon" not in e
                      and not e.startswith("Failed to load resource")]
        expect("沒有 JavaScript 錯誤／意外的 404（不存在測試的 404 除外）", not unexpected, unexpected[:6])
        expect("意外的 404 數＝0", sum(1 for e in errors if e.startswith("HTTP") and not any(x in e for x in planned)) == 0,
               [e for e in errors if e.startswith("HTTP")][:6])
        expect("沒有被注入（window.__pwned）", not pg.evaluate("window.__pwned"))
        br.close()
    board.stop()
    broker.stop()
    bad = [r for r in results if not r[1]]
    print("\n%d 項畫面測試：%d 通過，%d 失敗   截圖：%s" % (len(results), len(results) - len(bad), len(bad), SHOTS))
    shutil.rmtree(HOME, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
