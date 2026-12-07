# -*- coding: utf-8 -*-
"""
webserver.py - EgoDesk web page + JSON API on the board (EgoDesk v3.4; the same API over MQTT: mqtt_rpc.py)

Open http://<board IP>:8080 on the PC. Python standard library only (http.server).

Security (tested by tests/attack_web.py before every release):
  * HTTP Basic login (config.json "web", default = the MQTT account); 8 wrong passwords
    from one address in 5 minutes -> that address is locked out for 5 minutes
  * no password set (fresh install) -> listens on 127.0.0.1 only, never on the network
  * changes only by POST with Content-Type application/json + header X-Ego: 1, and the
    Origin / Referer (if sent) must be this server -> another web site cannot trigger them (CSRF)
  * files: only pictures / videos / csv / json under results, training, videos, captures and
    the recycle bin; never config.json (MQTT password), ego.db, ... ; no "..", no symlinks out
  * SQL page: read-only connection + authorizer (db.run_sql); every other query is parameterised
  * Content-Security-Policy: scripts only from this server, no inline script -> no XSS
  * request body <= 64 KB, numbers checked, thumbnails <= 640 px

API: see the route() table below. Every request first calls db.ensure_fresh(), so the
answer always matches the files on the disk.
"""
import base64
import csv
import io
import json
import os
import platform
import re
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import db as _db, storage, system

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
THUMB_DIR = os.path.join(system.HOME, ".thumbs")
PAGE = 50
MAX_BODY = 64 * 1024
MAX_UPLOAD_BODY = 2200 * 1024           # /api/upload only: one picture in base64
ZIP_PART = 3 * 1024 * 1024              # photos per downloadable zip part (fits one MQTT answer)
FAIL_MAX, FAIL_WINDOW, LOCK_S = 8, 300, 300
FILE_ROOTS = ("results", "training", "videos", "captures", "_trash")
FILE_EXT = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "bmp": "image/bmp",
            "json": "application/json; charset=utf-8", "csv": "text/csv; charset=utf-8",
            "mjpeg": "video/x-motion-jpeg"}
STATIC = {"index.html": "text/html; charset=utf-8", "app.js": "application/javascript; charset=utf-8",
          "app.css": "text/css; charset=utf-8", "mqtt.min.js": "application/javascript; charset=utf-8"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
       "connect-src 'self' ws: wss:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def _jpeg_frames(path):
    with open(path, "rb") as f:
        data = f.read()
    out, i = [], 0
    while True:
        s = data.find(b"\xff\xd8", i)
        if s < 0:
            break
        e = data.find(b"\xff\xd9", s + 2)
        if e < 0:
            break
        out.append((s, e + 2))
        i = e + 2
    return data, out


def _read(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def _int(v, default=0, lo=0, hi=10 ** 9):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def _day(v):
    return v if v and re.match(r"^\d{4}-\d{2}-\d{2}$", v) else None


VERSION = "3.7.30"        # EgoDesk on the board; the 系統 page shows it next to the web page's own version


def system_info(ui=None):
    up = (_read("/proc/uptime", "0") or "0").split()[0]
    mods = []
    for line in (_read("/proc/modules", "") or "").splitlines():
        f = line.split()
        if f and f[0] in ("flower_feat", "egombox", "ledirq"):
            mods.append({"name": f[0], "size": int(f[1]), "used_by": f[2]})
    ff = {}
    for p in ("/sys/class/flower_feat/flower_feat/stats", "/sys/class/flower_feat/flower_feat/mode"):
        v = _read(p)
        if v is not None:
            ff[os.path.basename(p)] = v
    info = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "uptime_s": float(up), "kernel": platform.release(),
            "machine": platform.machine(), "python": platform.python_version(), "drivers": mods,
            "devices": {d: os.path.exists("/dev/" + d) for d in ("flower_feat", "egombox", "ledirq")},
            "flower_feat": ff, "loadavg": (_read("/proc/loadavg", "") or "").split()[:3], "version": VERSION}
    if ui is not None:
        try:
            info.update(model=ui.recognizer.name, classes=ui.recognizer.classes(),
                        riscv_heartbeat=ui.remote.rv.heartbeat(), mqtt_connected=bool(ui.remote.mqtt.connected),
                        mqtt_host=(ui.cfg.get("mqtt") or {}).get("host"))
        except Exception:
            pass
    return info


def storage_detail(database):
    out = []
    for name, key in (("錄影", "videos"), ("一般照片", "captures")):
        p = system.DIRS[key]
        if os.path.isdir(p):
            out.append({"name": name, "link": "videos" if key == "videos" else "", "used": storage.dir_size(p),
                        "files": sum(len(f) for _, _, f in os.walk(p))})
    out.append({"name": "模型", "link": "models", "used": storage.dir_size(system.DIRS["models"]),
                "files": database.counts()["models"]})
    for r in database.query("SELECT label, folder, COUNT(*) AS n, SUM(bytes) AS b FROM dataset "
                            "WHERE state <> 'trash' GROUP BY label ORDER BY label"):
        out.append({"name": "訓練照片／" + r["label"], "link": "folders/" + r["label"], "used": r["b"], "files": r["n"]})
    for r in database.query("SELECT day, COUNT(*) AS n FROM results WHERE state = 'active' GROUP BY day "
                            "ORDER BY day DESC"):
        p = os.path.join(system.DIRS["results"], r["day"].replace("-", ""))
        out.append({"name": "辨識結果／" + r["day"], "link": "history?from=%s&to=%s" % (r["day"], r["day"]),
                    "used": storage.dir_size(p), "files": r["n"]})
    out.append({"name": "回收桶", "link": "trash", "used": storage.dir_size(system.TRASH),
                "files": database.counts()["trash"]})
    return {"disks": list(storage.info()), "folders": out}


class Handler(BaseHTTPRequestHandler):
    server_version = "EgoDesk/3.5"
    protocol_version = "HTTP/1.1"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    @property
    def app(self):
        return self.server.app

    # ------------------------------------------------------------ security plumbing
    def _ip(self):
        return self.client_address[0]

    def _locked(self):
        a = self.app
        with a.fail_lock:
            t = a.locked_until.get(self._ip(), 0)
            return t > time.time()

    def _auth_ok(self):
        a = self.app
        if not a.password:
            return True
        h = self.headers.get("Authorization", "")
        ok = False
        if h.startswith("Basic "):
            try:
                u, p = base64.b64decode(h[6:], validate=True).decode("utf-8").split(":", 1)
                ok = (u == a.user and p == a.password)
            except Exception:
                ok = False
        if not ok and h:
            with a.fail_lock:
                now = time.time()
                lst = [t for t in a.fails.get(self._ip(), []) if now - t < FAIL_WINDOW] + [now]
                a.fails[self._ip()] = lst
                if len(lst) >= FAIL_MAX:
                    a.locked_until[self._ip()] = now + LOCK_S
                    a.fails[self._ip()] = []
        return ok

    def _gate(self):
        """auth + lockout; returns True if the request may go on"""
        if self._locked():
            self._send(429, json.dumps({"error": "密碼錯太多次，請 5 分鐘後再試"}))
            return False
        if not self._auth_ok():
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="EgoDesk", charset="UTF-8"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        return True

    def _same_origin(self):
        host = self.headers.get("Host", "")
        for h in ("Origin", "Referer"):
            v = self.headers.get(h)
            if v:
                if urllib.parse.urlsplit(v).netloc != host:
                    return False
        return True

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str))

    def _err(self, msg, code=400):
        self._json({"error": msg}, code)

    def _download_name(self, name):
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:100] or "file"
        return "attachment; filename=%s" % safe

    def _csv(self, columns, rows, name):
        buf = io.StringIO()
        buf.write("﻿")
        w = csv.writer(buf)
        w.writerow(columns)
        for r in rows:          # no spreadsheet formulas from data (CSV injection)
            w.writerow([("'" + v) if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v for v in r])
        self._send(200, buf.getvalue(), "text/csv; charset=utf-8", {"Content-Disposition": self._download_name(name)})

    # ------------------------------------------------------------ HTTP verbs
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._gate():
            return
        self.dispatch_get(self.path)

    def dispatch_get(self, raw_path):
        """GET for the web page and for MQTT (mqtt_rpc) - one code path, so both always agree"""
        u = urllib.parse.urlsplit(raw_path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        parts = [urllib.parse.unquote(p) for p in u.path.split("/") if p]
        try:
            if parts[:1] == ["api"]:
                self.app.db.ensure_fresh()
            self.route(parts, q)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except ValueError as e:
            self._err(str(e))
        except Exception as e:
            self._err("伺服器錯誤：%s" % type(e).__name__, 500)

    def do_POST(self):
        if not self._gate():
            return
        n = _int(self.headers.get("Content-Length"), 0, 0, 10 ** 9)
        upload = urllib.parse.urlsplit(self.path).path.rstrip("/") == "/api/upload"
        if n > (MAX_UPLOAD_BODY if upload else MAX_BODY):
            return self._err("資料太大", 413)
        if not self.headers.get("Content-Type", "").startswith("application/json") or \
                self.headers.get("X-Ego") != "1" or not self._same_origin():
            return self._err("拒絕：不是從本系統網頁送出的請求", 403)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._err("JSON 格式錯誤")
        self.dispatch_post(self.path, body)

    def dispatch_post(self, raw_path, body):
        """changes, for the web page and for MQTT (mqtt_rpc)"""
        path = urllib.parse.urlsplit(raw_path).path.rstrip("/")
        try:
            self.app.db.ensure_fresh()
            if path == "/api/act":
                return self._act(body)
            if path == "/api/diagnose":
                return self._diagnose()
            if path == "/api/cmd":
                return self._cmd(body)
            if path == "/api/train":
                return self._train(body)
            if path == "/api/power":
                return self._power(body)
            if path == "/api/time":
                return self._time(body)
            if path == "/api/collect":
                return self._json({"ok": True, "message": self._collector().act(body), "status": self._collector().status()})
            if path == "/api/result_to_training":
                return self._result_to_training(body)
            if path == "/api/upload":
                from . import collect
                name = collect.upload(body.get("label"), body.get("b64"))
                self.app.db.log("上傳訓練照片", body["label"], 1, name)
                return self._json({"ok": True, "name": name})
            self._err("not found", 404)
        except ValueError as e:
            self._err(str(e))
        except Exception as e:
            self._err("伺服器錯誤：%s" % type(e).__name__, 500)

    def do_PUT(self):
        self._err("not allowed", 405)
    do_DELETE = do_PATCH = do_OPTIONS = do_TRACE = do_PUT

    # ------------------------------------------------------------ routes
    def route(self, p, q):
        db = self.app.db
        if not p or p == ["index.html"]:
            return self._static("index.html")
        if len(p) == 1 and p[0] in STATIC:
            return self._static(p[0])
        if p[0] == "files":
            return self._file(p[1:], q)
        if p[0] != "api" or len(p) < 2:
            return self._err("not found", 404)
        a = p[1]
        if a == "config":
            m = (self.app.ui.cfg.get("mqtt") if self.app.ui else None) or {}
            return self._json({"mqtt_ws": "ws://%s:9001" % m["host"] if m.get("host") else None,
                               "mqtt_user": m.get("user"), "version": VERSION,
                               "classes": list(system.CLASS_DIRS)})
        if a == "state":                                    # shared by every page (header, counts)
            return self._json(self._state())
        if a == "photobox":                                 # v3.7.2: herb boxes on a training / result photo
            return self._photobox(q)
        if a == "rev":
            return self._json({"rev": db.rev, "status_rev": db.status_rev, "job": db.job,
                               "active_model": self._active(), "train": self._train_brief(),
                               "model_problem": self._model_problem()})
        if a == "train":
            return self._json(self._train_status())
        if a == "overview":
            last = db.one("SELECT * FROM results WHERE state = 'active' ORDER BY time DESC, id DESC LIMIT 1")
            st = db.one("SELECT * FROM status ORDER BY ts DESC LIMIT 1")
            today = db.query("SELECT label, COUNT(*) AS n FROM results WHERE state = 'active' AND day = ? AND found = 1"
                             " GROUP BY label ORDER BY n DESC", (time.strftime("%Y-%m-%d"),))
            recent = db.query("SELECT * FROM results WHERE state = 'active' ORDER BY time DESC, id DESC LIMIT 20")
            last = self._result_row(last) if last else None
            if last:
                last.update(self._model_of(last))                         # v3.7.12: shown on the home page
            return self._json({"last": last, "status": st, "today": today,
                               "recent": [self._result_row(r) for r in recent], **self._state()})
        if a in ("results", "results.csv"):
            where, args = self._filters(q)
            sql = "FROM results WHERE " + " AND ".join(where)
            if a == "results.csv":
                rows = db.query("SELECT id, time, source, label, ROUND(conf*100,1) AS conf_pct, pieces, "
                                "(SELECT GROUP_CONCAT(label, '、') FROM objects o WHERE o.result_id = results.id)"
                                " AS objects, feat_ms, fpga, model, jpg " + sql + " ORDER BY time DESC", args)
                return self._csv(list(rows[0]) if rows else ["id"], [list(r.values()) for r in rows], "results.csv")
            total = db.one("SELECT COUNT(*) AS n " + sql, args)["n"]
            lim, off = _int(q.get("limit"), PAGE, 1, 500), _int(q.get("offset"), 0)
            rows = db.query("SELECT * " + sql + " ORDER BY time DESC, id DESC LIMIT ? OFFSET ?", args + [lim, off])
            return self._json({"total": total, "offset": off, "limit": lim, "rows": [self._result_row(r) for r in rows]})
        if a == "result" and len(p) == 3:
            r = db.one("SELECT * FROM results WHERE id = ?", (_int(p[2], -1),))
            if not r:
                return self._err("這筆辨識結果已經不存在（可能已被刪除）", 404)
            out = self._result_row(r)
            try:
                with open(os.path.join(system.HOME, r["json"]), encoding="utf-8") as f:
                    out["raw"] = json.load(f)
            except (OSError, ValueError):
                out["raw"] = None
            out["added"] = db.added_to_training(r["key"])          # v3.7.11: 加入訓練照片
            raw = out["raw"] if isinstance(out.get("raw"), dict) else {}
            out["model_slot"], out["model_time"] = raw.get("model_slot"), raw.get("model_time")   # v3.7.12
            if r["state"] == "active":
                prev = db.one("SELECT id FROM results WHERE state = 'active' AND (time, id) < (?, ?) "
                              "ORDER BY time DESC, id DESC LIMIT 1", (r["time"], r["id"]))
                nxt = db.one("SELECT id FROM results WHERE state = 'active' AND (time, id) > (?, ?) "
                             "ORDER BY time, id LIMIT 1", (r["time"], r["id"]))
                out["prev"], out["next"] = prev and prev["id"], nxt and nxt["id"]
            return self._json(out)
        if a == "labels":
            return self._json([r["label"] for r in db.query(
                "SELECT label FROM results WHERE state = 'active' AND label IS NOT NULL GROUP BY label "
                "ORDER BY COUNT(*) DESC")])
        if a == "status" and p[2:] == ["history"]:
            hours = min(max(float(q.get("hours", 24) or 24), 0.1), 24 * 14)
            rows = db.query("SELECT time, ts, cpu_temp, mem_pct, usb_pct, sd_pct, riscv_hb FROM status WHERE ts > ? "
                            "ORDER BY ts", (time.time() - hours * 3600,))
            return self._json(rows[::max(1, len(rows) // 400)])
        if a == "system":
            return self._json(system_info(self.app.ui))
        if a == "storage":
            return self._json(storage_detail(db))
        if a in ("sql", "sql.csv"):
            res = db.run_sql(q.get("q", ""))
            if a == "sql.csv":
                return self._csv(res["columns"], res["rows"], "query.csv")
            return self._json(res)
        if a == "schema":
            return self._json({"tables": db.schema(), "examples": _db.EXAMPLES})
        if a == "timeline":
            return self._json(db.timeline())
        if a == "generations":
            return self._json(self._generations())
        if a == "batch" and len(p) == 3:
            info = db.one("SELECT * FROM batches WHERE batch = ?", (p[2],))
            if not info:
                return self._err("這一批照片已經不存在（可能全部移到回收桶）", 404)
            rows = db.query("SELECT dataset.*, %s FROM dataset WHERE batch = ? AND state <> 'trash' ORDER BY time, name"
                            % _db.KEPT_COL, (p[2],))
            return self._json({"batch": info, "photos": rows})
        if a == "folders":
            return self._json(self._folders())
        if a == "collect":
            return self._json(self._collector().status())
        if a == "camera" and p[2:] == ["frame"]:
            return self._send(200, self._collector().frame(), "image/jpeg", {"Cache-Control": "no-store"})
        if a in ("zipinfo", "zip"):
            return self._zip(a, q)
        if a == "dataset" and len(p) == 3:
            st = q.get("state", "active")
            if st not in ("active", "disabled") or p[2] not in system.CLASS_DIRS:
                return self._err("沒有這個資料夾", 404)
            off = _int(q.get("offset"), 0)
            rows = db.query("SELECT dataset.*, %s FROM dataset WHERE label = ? AND state = ? ORDER BY time DESC, name "
                            "LIMIT 200 OFFSET ?" % _db.KEPT_COL, (p[2], st, off))
            total = db.one("SELECT COUNT(*) AS n FROM dataset WHERE label = ? AND state = ?", (p[2], st))["n"]
            batches = db.query("SELECT * FROM batches WHERE label = ? AND %s > 0 ORDER BY start DESC" %
                               ("active" if st == "active" else "disabled"), (p[2],))
            return self._json({"label": p[2], "state": st, "total": total, "rows": rows, "batches": batches})
        if a == "models":
            act = self._active()
            rows = db.query("SELECT slot, gen, state, time, label, classes, train_acc, val_acc, epochs, features, photos,"
                            " seconds, fpga FROM models WHERE state <> 'trash' ORDER BY gen DESC")
            for r in rows:
                r["in_use"] = r["slot"] == act
            return self._json({"models": rows, "active_model": act})
        if a == "model" and len(p) == 3:
            m = db.one("SELECT * FROM models WHERE slot = ?", (p[2],))
            if not m:
                return self._err("這個模型已經不存在", 404)
            info = json.loads(m["info"])
            info.update(gen=m["gen"], state=m["state"], slot=m["slot"], in_use=(m["slot"] == self._active()))
            info["new_batches"] = db.query("SELECT * FROM batches WHERE gen = ? ORDER BY start", (m["gen"],))
            return self._json(info)
        if a == "videos":
            return self._json(db.query("SELECT * FROM videos WHERE state = 'active' ORDER BY time DESC"))
        if a == "video" and len(p) >= 3:
            v = db.one("SELECT * FROM videos WHERE name = ?", (p[2],))
            if not v or not os.path.exists(os.path.join(system.HOME, v["file"])):
                return self._err("這部影片已經不存在", 404)
            if len(p) == 3:
                v["frames_list"] = db.query("SELECT frame, t, label, conf, stable, stable_conf FROM video_frames "
                                            "WHERE video = ? ORDER BY frame", (p[2],))
                # pictures really in the .mjpeg (the .csv can be missing or damaged)
                v["frames_in_file"] = len(_jpeg_frames(os.path.join(system.HOME, v["file"]))[1])
                return self._json(v)
            if p[3] == "stream":
                return self._stream(os.path.join(system.HOME, v["file"]), v)
            if p[3] == "frame" and len(p) == 5:
                data, fr = _jpeg_frames(os.path.join(system.HOME, v["file"]))
                if not fr:
                    return self._err("影片沒有畫面", 404)
                s, e = fr[_int(p[4], 0, 0, len(fr) - 1)]
                return self._send(200, data[s:e], "image/jpeg")
        if a == "trash":
            return self._json(db.query("SELECT * FROM recycle_bin ORDER BY time DESC"))
        if a == "actions":
            return self._json(db.query("SELECT * FROM actions ORDER BY id DESC LIMIT 300"))
        return self._err("not found", 404)

    # ------------------------------------------------------------ shared state (one source for all pages)
    def _active(self):
        ui = self.app.ui
        if ui is None:
            return None
        try:
            return ui.recognizer.active_slot()
        except Exception:
            return None

    def _model_problem(self):
        ui = self.app.ui
        try:
            return ui.recognizer.model_problem() if ui is not None else None
        except Exception:
            return None

    def _state(self):
        from . import model
        db = self.app.db
        return {"counts": db.counts(), "active_model": self._active(), "rev": db.rev,
                "scan": db.last_scan, "now": time.time() + self.app.clock_offset,   # v3.5.4: the page compares clocks
                "model_problem": self._model_problem(), "recog_area": model.CENTER}

    def _folders(self):
        db = self.app.db
        out = []
        for lab, sub in system.CLASS_DIRS.items():
            c = {r["state"]: r["n"] for r in db.query("SELECT state, COUNT(*) AS n FROM dataset WHERE label = ? "
                                                       "GROUP BY state", (lab,))}
            b = db.query("SELECT batch, start, photos, active, disabled, wrong, checked FROM batches WHERE label = ? "
                         "ORDER BY start DESC", (lab,))
            out.append({"label": lab, "folder": sub, "active": c.get("active", 0), "disabled": c.get("disabled", 0),
                        "trash": c.get("trash", 0), "wrong": sum(x["wrong"] or 0 for x in b), "batches": b})
        return out

    def _generations(self):
        db = self.app.db
        act = self._active()
        gens = db.query("SELECT slot, gen, state, time, train_acc, val_acc, photos, classes FROM models "
                        "WHERE state <> 'trash' ORDER BY gen")
        stats = {r["gen"]: r for r in db.query(
            "SELECT gen, COUNT(*) AS batches, SUM(photos) AS photos, SUM(wrong) AS wrong, SUM(checked) AS checked,"
            " SUM(disabled) AS disabled FROM batches GROUP BY gen")}
        prev = None
        for g in gens:
            g["new"] = stats.get(g["gen"], {})
            g["delta"] = None if prev is None or g["val_acc"] is None else g["val_acc"] - prev
            if g["val_acc"] is not None:
                prev = g["val_acc"]
            g["in_use"] = g["slot"] == act
        return {"generations": gens, "pending": stats.get(None, {}), "active_model": act}

    # ------------------------------------------------------------ changes
    def _ui_call(self, fn, timeout=3.0):
        """run fn in the GUI thread (the recognizer belongs to it) and wait for it"""
        return _ui_call(self.app.ui, fn, timeout)

    def _act(self, b):
        db, ui = self.app.db, self.app.ui
        kind, op = b.get("kind"), b.get("op")
        if not isinstance(kind, str) or not isinstance(op, str):
            raise ValueError("kind 和 op 要是文字")
        for f in ("batch", "to"):
            if b.get(f) is not None and not isinstance(b[f], str):
                raise ValueError("%s 要是文字" % f)
        keys = b.get("keys") or []
        if not isinstance(keys, list) or len(keys) > 2000 or not all(isinstance(k, (str, int)) and
                                                                   not isinstance(k, bool) for k in keys):
            raise ValueError("選取的項目格式不對")
        if kind == "model" and op == "use":
            slot = (keys or [""])[0]
            if slot and not _db.SLOT_RE.match(slot):
                raise ValueError("模型名稱不對")
            m = db.one("SELECT state FROM models WHERE slot = ?", (slot,)) if slot else None
            if slot and (not m or m["state"] != "active"):
                raise ValueError("這個模型已停用或在回收桶，請先啟用或還原")
            if ui is None:
                raise ValueError("EgoDesk 沒有在執行")
            self._ui_call(lambda: ui.recognizer.use(slot or None))
            db.log("換用模型", slot or "示範（顏色規則）")
            return self._json({"ok": True, "changed": 1, **self._state()})
        if kind == "model" and op in ("disable", "trash", "purge") and ui is not None:
            act = self._active()
            if act in keys:                       # stop using it before it moves away
                self._ui_call(lambda: ui.recognizer.use(None))
        if kind == "photo" and b.get("batch") and not isinstance(b["batch"], str):
            raise ValueError("批次格式不對")
        n = db.act(kind, op, keys, b.get("batch"), b.get("to"))
        return self._json({"ok": True, "changed": n, **self._state()})

    CMDS = {"capture": "web_capture", "video_start": "video_start", "video_stop": "video_stop",
            "record_start": "record_start", "record_stop": "record_stop"}

    def _cmd(self, b):
        if not isinstance(b.get("cmd"), str) or b["cmd"] not in self.CMDS:
            raise ValueError("不支援的指令")
        if self.app.ui is None:
            return self._err("EgoDesk 沒有在執行", 503)
        self.app.ui.remote.q.append(self.CMDS[b["cmd"]])
        return self._json({"ok": True})

    # ---------------- training (same Trainer as the touch screen's 模型訓練)
    def _trainer(self):
        ui = self.app.ui
        if ui is None or getattr(ui, "trainer", None) is None:
            raise ValueError("EgoDesk 沒有在執行")
        return ui.trainer

    def _train_brief(self):
        ui = self.app.ui
        tr = getattr(ui, "trainer", None) if ui is not None else None
        if tr is None:
            return None
        stage, i, n = tr.progress
        return {"busy": tr.busy, "stage": stage, "i": i, "n": n, "msg": tr.msg}

    def _train_status(self):
        from . import model
        tr = self._trainer()
        out = self._train_brief()
        out.update(sources=tr.sources(), classes=tr.classes(), epochs=tr.epochs(),
                   source_names=model.SOURCES, all_classes=list(system.CLASS_DIRS),
                   epoch_choices=model.EPOCH_CHOICES, counts=model.dataset_counts(),
                   active_model=self._active(), last=tr.last)
        return out

    def _result_to_training(self, b):
        """v3.7.11: 辨識紀錄 →「加入訓練照片」: copy this result's photo into one class's training photos
        (like a photo taken on 遠端拍訓練照片: prefix res, source 照片, 即時學習 if it is on)"""
        from . import collect
        db = self.app.db
        rid, label = b.get("id"), b.get("label")
        if not isinstance(rid, int) or isinstance(rid, bool):
            raise ValueError("辨識紀錄編號不對")
        if not isinstance(label, str) or label not in system.CLASS_DIRS:
            raise ValueError("類別不對")
        r = db.one("SELECT key, state, jpg FROM results WHERE id = ?", (rid,))
        if not r:
            return self._err("這筆辨識結果已經不存在（可能已被刪除）", 404)
        if r["state"] != "active":
            raise ValueError("回收桶裡的辨識紀錄不能加入訓練照片，先還原")
        for x in db.added_to_training(r["key"]):
            if x["label"] == label:
                raise ValueError("這張已經加入過「%s」的訓練照片（%s）" % (label, x["name"]))
        home = os.path.realpath(system.HOME)
        path = os.path.realpath(os.path.join(home, r["jpg"] or ""))
        if not path.startswith(os.path.join(home, "results") + os.sep) or not path.lower().endswith(".jpg") \
                or not os.path.isfile(path):
            raise ValueError("找不到這筆的照片檔")
        with open(path, "rb") as f:
            jpeg = f.read(collect.MAX_UPLOAD + 1)
        if len(jpeg) > collect.MAX_UPLOAD or not jpeg.startswith(b"\xff\xd8"):
            raise ValueError("這筆的照片檔不是可以用的 JPEG")
        name = os.path.basename(system.save_training(jpeg, label, "res"))
        db.ensure_fresh()
        db.note_added_to_training(r["key"], label, name)
        db.log("辨識紀錄加入訓練照片", label, 1, "#%d → %s" % (rid, name))
        msg = "已加入「%s」的訓練照片" % label
        ui, col = self.app.ui, self.app.collector
        if ui is not None and col is not None and getattr(ui, "cfg", {}).get("live_learning", True):
            msg += col._retrain()
        return self._json({"ok": True, "name": name, "message": msg,
                           "added": db.added_to_training(r["key"])})

    def _train(self, b):
        from . import model
        tr, ui = self._trainer(), self.app.ui
        action = b.get("action")
        if not isinstance(action, str) or action not in ("new", "resume", "stop", "import_sd"):
            raise ValueError("不支援的訓練動作")
        if action == "import_sd":
            if not os.path.isdir(model.SD_IMAGES):
                raise ValueError("找不到 SD 卡的照片資料夾（%s）" % model.SD_IMAGES)
            if not self._ui_call(tr.import_sd):
                raise ValueError("正在%s，請等它做完" % ("訓練" if tr.busy == "train" else "匯入"))
            self.app.db.log("從 SD 匯入", model.SD_IMAGES)
            return self._json({"ok": True, "train": self._train_brief()})
        if action == "stop":
            tr.stop()
            return self._json({"ok": True, "train": self._train_brief()})
        if tr.busy:
            raise ValueError("正在%s，請等它做完或先停止" % ("訓練" if tr.busy == "train" else "匯入"))
        srcs, cls, ep = b.get("sources"), b.get("classes"), b.get("epochs")
        if srcs is not None:
            if not isinstance(srcs, list) or not srcs or any(not isinstance(x, str) or x not in model.SOURCES for x in srcs):
                raise ValueError("照片來源不對（至少選一種）")
        if cls is not None:
            if not isinstance(cls, list) or len(cls) < 2 or any(not isinstance(x, str) or x not in system.CLASS_DIRS
                                                                 for x in cls):
                raise ValueError("類別不對（至少選兩類）")
        if ep is not None and ep not in model.EPOCH_CHOICES:
            raise ValueError("迭代次數只能是 %s" % "、".join(map(str, model.EPOCH_CHOICES)))
        resume = None
        if action == "resume":
            resume = self._active()
            if not resume:
                raise ValueError("目前用的是示範規則，沒有模型可以接著訓練")

        def start():                    # settings + start in the GUI thread, like the touch screen
            if srcs is not None:
                ui.cfg["train_sources"] = [x for x in model.SOURCES if x in srcs]
            if cls is not None:
                ui.cfg["train_classes"] = [x for x in system.CLASS_DIRS if x in cls]
            if ep is not None:
                ui.cfg["epochs"] = ep
            ui.cfg.save()
            tr.msg = ""
            return tr.train(resume=resume)
        if not self._ui_call(start):
            raise ValueError("正在忙，請稍後再試")
        self.app.db.log("開始訓練" if action == "new" else "接著訓練", resume or "新模型")
        return self._json({"ok": True, "train": self._train_brief()})

    # ---------------- training photos: remote camera (collect.py) and zip download
    def _collector(self):
        if self.app.collector is None:
            raise ValueError("EgoDesk 沒有在執行")
        return self.app.collector

    def _zip(self, a, q):
        """photos of one class (+state) or one batch, cut into parts of <= 3 MB"""
        db = self.app.db
        label, st, batch = q.get("label"), q.get("state", "active"), q.get("batch")
        if batch:
            rows = db.query("SELECT name, path, label, bytes FROM dataset WHERE batch = ? AND state <> 'trash' "
                            "ORDER BY time, name", (batch,))
            what = re.sub(r"[^A-Za-z0-9_-]+", "_", batch)[:60]
        elif label in system.CLASS_DIRS and st in ("active", "disabled"):
            rows = db.query("SELECT name, path, label, bytes FROM dataset WHERE label = ? AND state = ? "
                            "ORDER BY time, name", (label, st))
            what = "%s_%s" % (system.CLASS_DIRS[label], st)
        else:
            return self._err("沒有這個資料夾", 404)
        if not rows:
            return self._err("這裡沒有照片", 404)
        parts, cur, size = [], [], 0
        for r in rows:
            b = r["bytes"] or 0
            if cur and size + b > ZIP_PART:
                parts.append(cur)
                cur, size = [], 0
            cur.append(r)
            size += b
        parts.append(cur)
        if a == "zipinfo":
            return self._json({"files": len(rows), "parts": len(parts), "name": what,
                               "bytes": sum(r["bytes"] or 0 for r in rows)})
        if not re.fullmatch(r"\d{1,6}", q.get("part", "0")):
            return self._err("part 要是 0 以上的整數", 400)
        i = int(q.get("part", "0"))
        if i >= len(parts):
            return self._err("沒有這一段", 404)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:       # JPEGs do not compress
            for r in parts[i]:
                path = os.path.realpath(os.path.join(system.HOME, r["path"]))
                if not path.startswith(os.path.realpath(system.DIRS["dataset"]) + os.sep) or not os.path.isfile(path):
                    continue                                  # moved since the index was read
                z.write(path, "%s/%s" % (r["label"], r["name"]))
        fn = "%s_%dof%d.zip" % (what, i + 1, len(parts))
        return self._send(200, buf.getvalue(), "application/zip",
                          {"Content-Disposition": "attachment; filename=%s" % fn})

    # ---------------- power (same actions as the touch screen's 電源)
    POWER = {"reboot": (["systemctl", "reboot"], "重新開機"), "poweroff": (["systemctl", "poweroff"], "關機"),
             "restart": (["systemctl", "restart", "egodesk"], "重新啟動 EgoDesk")}

    def _power(self, b):
        action = b.get("action")
        if not isinstance(action, str) or action not in self.POWER:
            raise ValueError("不支援的電源動作")
        if b.get("confirm") != action:              # a second, explicit "yes" from the page / tool
            raise ValueError("電源動作要再確認一次（confirm 要和 action 相同）")
        ui = self.app.ui
        if ui is None:
            return self._err("EgoDesk 沒有在執行", 503)
        cmd, name = self.POWER[action]
        self.app.db.log(name, "板子")

        def go():                                   # after the answer has left the board
            if self.app.power_hook:
                return self.app.power_hook(action)
            import subprocess
            try:
                ui.toast("%s…" % name)
                ui.shutdown()
            except Exception:
                pass
            subprocess.Popen(cmd)
            ui.running = False
        threading.Timer(1.5, lambda: ui.remote.q.append(go)).start()
        return self._json({"ok": True, "message": "1.5 秒後%s" % name})

    TIME_MIN, TIME_MAX = 1767225600, 4102444800          # 2026-01-01 .. 2100-01-01

    def _time(self, b):
        """v3.5.4: the board has no battery clock and no internet (it is wired to the PC), so after a
        power cut it carries on from the last shutdown (it thought 11/21 for days). The page sends
        the PC's clock; the board takes it (and fake-hwclock keeps it for the next start)."""
        t = b.get("epoch")
        if isinstance(t, bool) or not isinstance(t, (int, float)) or t != t or not self.TIME_MIN <= t <= self.TIME_MAX:
            raise ValueError("epoch 要是 2026～2100 年之間的秒數")
        if b.get("confirm") != "set":
            raise ValueError("校正時間要再確認一次（confirm 要是 \"set\"）")
        before = time.time() + self.app.clock_offset
        if abs(t - before) < 60:
            return self._json({"ok": True, "changed": False, "message": "板子的時間已經正確（差不到 1 分鐘）"})
        if self.app.time_hook:
            self.app.time_hook(t)
        elif os.environ.get("EGO_FAKE"):                # a test without the hook must never change the PC's clock
            raise ValueError("測試模式不改系統時間")
        else:
            import shutil
            import subprocess
            r = subprocess.run(["date", "-s", "@%d" % int(t)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
            if r.returncode:
                raise ValueError("設定時間失敗：%s" % r.stderr.decode("utf-8", "replace").strip()[:120])
            if shutil.which("fake-hwclock"):
                subprocess.run(["fake-hwclock", "save", "force"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        old = time.strftime("%Y-%m-%d %H:%M", time.localtime(before))
        self.app.db.log("校正時間", "板子", 0, "%s → %s" % (old, time.strftime("%Y-%m-%d %H:%M", time.localtime(t))))
        return self._json({"ok": True, "changed": True, "message": "板子時間已從 %s 改成 %s" % (
            old, time.strftime("%Y-%m-%d %H:%M", time.localtime(t)))})

    def _diagnose(self):
        db = self.app.db
        if db.job and db.job.get("running"):
            raise ValueError("診斷正在進行")
        db.job = {"running": True, "i": 0, "n": 1, "start": time.strftime("%H:%M:%S")}

        def prog(i, n):
            db.job.update(i=i, n=n)

        def work():
            from . import datacheck
            try:
                db.job = {"running": False, "done": True, **datacheck.run(db, prog)}
            except Exception as e:
                db.job = {"running": False, "error": str(e)}
            db.changed()
        threading.Thread(target=work, daemon=True, name="diagnose").start()
        return self._json({"ok": True})

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _filters(q):
        where, args = ["state = 'active'"], []
        if _day(q.get("from")):
            where.append("day >= ?")
            args.append(q["from"])
        if _day(q.get("to")):
            where.append("day <= ?")
            args.append(q["to"])
        if q.get("label"):
            where.append("(label = ? OR id IN (SELECT result_id FROM objects WHERE label = ?))")
            args += [q["label"], q["label"]]
        if q.get("source"):
            where.append("source = ?")
            args.append(q["source"])
        for k, op in (("min_conf", ">="), ("max_conf", "<=")):
            if q.get(k):
                try:
                    args.append(float(q[k]) / 100.0)
                    where.append("conf %s ?" % op)
                except ValueError:
                    pass
        if q.get("multi") == "1":
            where.append("pieces > 1")
        if q.get("found") in ("0", "1"):
            where.append("found = ?")
            args.append(int(q["found"]))
        return where, args

    def _model_of(self, r):
        """v3.7.12: model_slot / model_time from the result's .json (results before v3.7.12 have none)"""
        try:
            with open(os.path.join(system.HOME, r["json"]), encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError, TypeError):
            return {"model_slot": None, "model_time": None}
        raw = raw if isinstance(raw, dict) else {}
        txt = lambda v: v if isinstance(v, str) else None
        return {"model_slot": txt(raw.get("model_slot")), "model_time": txt(raw.get("model_time"))}

    def _result_row(self, r):
        out = dict(r)
        for k in ("bbox", "crop", "top"):
            try:
                out[k] = json.loads(out[k]) if out.get(k) else None
            except ValueError:
                out[k] = None
        out["objects"] = self.app.db.query("SELECT idx, label, conf, x0, y0, x1, y1 FROM objects WHERE result_id = ? "
                                           "ORDER BY idx", (r["id"],))
        return out

    def _static(self, name):
        path = os.path.join(WEB_DIR, name)
        if name not in STATIC or not os.path.isfile(path):
            return self._err("not found", 404)
        with open(path, "rb") as f:
            self._send(200, f.read(), STATIC[name])

    def _file(self, parts, q):
        if not parts or parts[0] not in FILE_ROOTS or any(x in ("", ".", "..") or "\\" in x or "\0" in x
                                                           for x in parts):
            return self._err("not found", 404)
        home = os.path.realpath(system.HOME)
        path = os.path.realpath(os.path.join(home, *parts))
        allowed = [os.path.join(home, r) for r in FILE_ROOTS]
        if not any(path.startswith(r + os.sep) for r in allowed) or not os.path.isfile(path):
            return self._err("not found", 404)
        ext = path.rsplit(".", 1)[-1].lower()
        if ext not in FILE_EXT:
            return self._err("not found", 404)
        ctype = FILE_EXT[ext]
        if q.get("thumb") and ctype.startswith("image/"):
            size = _int(q["thumb"], 160, 32, 640)
            key = "/".join(parts).replace("/", "_")
            tp = os.path.join(THUMB_DIR, "%d_%s.jpg" % (size, re.sub(r"[^A-Za-z0-9._-]", "_", key)[-150:]))
            if not os.path.exists(tp) or os.path.getmtime(tp) < os.path.getmtime(path):
                from PIL import Image
                system.makedirs(THUMB_DIR)
                im = Image.open(path)
                im.draft("RGB", (size, size))
                im = im.convert("RGB")
                im.thumbnail((size, size))
                im.save(tp, "JPEG", quality=80)
            path, ctype = tp, "image/jpeg"
        with open(path, "rb") as f:
            data = f.read()
        hdr = {"Content-Disposition": self._download_name(os.path.basename(path))} if q.get("dl") else None
        self._send(200, data, ctype, hdr)

    def _photobox(self, q):
        """where the recognizer finds herbs in one saved photo (only training/dataset and results JPEGs)"""
        rel = q.get("path") or ""
        parts = rel.split("/") if isinstance(rel, str) else []
        if (len(parts) < 2 or any(x in ("", ".", "..") or "\\" in x or "\0" in x for x in parts)
                or not (parts[0] == "results" or parts[:2] == ["training", "dataset"])
                or parts[-1].rsplit(".", 1)[-1].lower() not in ("jpg", "jpeg")):
            return self._err("not found", 404)
        home = os.path.realpath(system.HOME)
        path = os.path.realpath(os.path.join(home, *parts))
        roots = (os.path.realpath(system.DIRS["results"]), os.path.realpath(system.DIRS["dataset"]))
        if not any(path.startswith(r + os.sep) for r in roots) or not os.path.isfile(path):
            return self._err("not found", 404)
        from . import model
        try:
            return self._json(model.find_herbs(path))
        except (OSError, ValueError):
            return self._err("照片讀不出來", 404)

    def _stream(self, path, v):
        data, fr = _jpeg_frames(path)
        fps = min(max((len(fr) / v["seconds"]) if v.get("seconds") else 5.0, 1.0), 30.0)
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        t0 = time.time()
        for i, (s, e) in enumerate(fr):
            self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % (e - s))
            self.wfile.write(data[s:e])
            self.wfile.write(b"\r\n")
            delay = t0 + (i + 1) / fps - time.time()
            if delay > 0:
                time.sleep(delay)


def _ui_call(ui, fn, timeout=3.0):
    """run fn in the GUI thread and wait for it"""
    if ui is None:
        return fn()
    done = threading.Event()
    box = {}

    def job():
        try:
            box["r"] = fn()
        finally:
            done.set()
    ui.remote.q.append(job)
    if not done.wait(timeout):
        raise ValueError("板子忙碌中，請再試一次")
    return box.get("r")


class WebApp:
    def __init__(self, ui=None, port=8080, user="ego", password=None, database=None, host="0.0.0.0"):
        self.ui, self.port, self.user, self.password, self.host = ui, port, user, password, host
        self.local_only = not password          # v3.6.1: without a password nobody on the network gets in
        if self.local_only:
            self.host = "127.0.0.1"
        self.db = database or _db.get()
        self.httpd = None
        self.fails, self.locked_until, self.fail_lock = {}, {}, threading.Lock()
        self.power_hook = None                  # tests: replaces the real reboot / poweroff
        self.time_hook = None                   # tests: replaces the real `date -s`
        self.clock_offset = 0.0                 # tests: pretend the board's clock is this many seconds off
        self.collector = None
        if ui is not None and getattr(ui, "remote", None) is not None:
            from . import collect
            self.collector = collect.Collector(ui, lambda fn, t=3.0: _ui_call(ui, fn, t),
                                               lambda op, target, n=1, detail="": self.db.log(op, target, n, detail))

    def start(self):
        self.httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self.httpd.daemon_threads = True
        self.httpd.app = self
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="web").start()
        return self

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()


class RpcHandler(Handler):
    """Handler without a socket: mqtt_rpc feeds it one request and gets (status, content type, body).
    It goes through exactly the same routes and checks as the web page."""

    def __init__(self, app, method="GET"):       # noqa: super().__init__ would read a socket
        self._app, self.command = app, method
        self.out = None

    @property
    def app(self):
        return self._app

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        name = None
        cd = (headers or {}).get("Content-Disposition", "")
        if "filename=" in cd:
            name = cd.split("filename=", 1)[1]
        self.out = (code, ctype, body, name)

    def _stream(self, path, v):
        self._err("MQTT 不能串流影片，請用 /api/video/<名稱>/frame/<格>", 400)
