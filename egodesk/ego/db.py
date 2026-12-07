# -*- coding: utf-8 -*-
"""
db.py - SQLite index of everything EgoDesk keeps (EgoDesk v3.3)

THE FILES ARE THE TRUTH. This database is only an index of them, so the web page can
search, sort, run SQL and draw timelines. It is kept in step with the files in two ways:
  * every app that adds / moves / deletes a file calls system.notify() -> wake()
  * every web request first calls ensure_fresh(): if any watched folder changed since
    the last scan (folder mtimes), it re-scans before answering
so a page can never show something that is no longer on the disk.

Where a file is = its state (the touch apps and the trainer need no database):
  results/<day>/*.json+jpg                  active          _trash/results/...        trash
  training/dataset/<class>/*.jpg            active
  training/dataset/<class>/_disabled/*.jpg  disabled (the trainer skips it)
  videos/*.mjpeg+csv                        active          _trash/<same path>        trash
  training/models/*.npz+json                active
  training/models/_disabled/*.npz+json      disabled
  ~/herb/_trash/<same relative path>        recycle bin: restore puts it back exactly where
                                            it was, 永久刪除 removes it for good

Generations ("代"):
  batch       photos of one class taken in one go (gap < BATCH_GAP_S), e.g. one 連拍 10
  generation  every trained model, numbered by training time (第 1 代, 第 2 代 ...);
              a batch belongs to the first generation trained after it was taken
"""
import csv
import json
import os
import re
import sqlite3
import threading
import time
import uuid

from . import system

DB_FILE = os.path.join(system.HOME, "ego.db")
SCHEMA_VER = 6          # 6: objects repaired from the .json files (v3.4.2)
SCAN_S = 15
STATUS_S = 30
STATUS_KEEP_DAYS = 14
SQL_MAX_ROWS = 2000
SQL_MAX_S = 3.0
BATCH_GAP_S = 20
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
SLOT_RE = re.compile(r"^[A-Za-z0-9_\-]{1,80}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
  id INTEGER PRIMARY KEY, key TEXT UNIQUE, state TEXT, time TEXT, day TEXT, source TEXT, label TEXT,
  conf REAL, pieces INTEGER, found INTEGER, model TEXT, feat_ms REAL, fpga INTEGER,
  bbox TEXT, crop TEXT, top TEXT, jpg TEXT, json TEXT);
CREATE INDEX IF NOT EXISTS results_time ON results(time);
CREATE TABLE IF NOT EXISTS objects (
  result_id INTEGER, idx INTEGER, label TEXT, conf REAL, x0 INTEGER, y0 INTEGER, x1 INTEGER, y1 INTEGER);
CREATE INDEX IF NOT EXISTS objects_result ON objects(result_id);
CREATE TABLE IF NOT EXISTS videos (
  name TEXT PRIMARY KEY, state TEXT, time TEXT, frames INTEGER, seconds REAL, bytes INTEGER,
  top_label TEXT, file TEXT, csv TEXT);
CREATE TABLE IF NOT EXISTS video_frames (
  video TEXT, frame INTEGER, t REAL, label TEXT, conf REAL, stable TEXT, stable_conf REAL);
CREATE INDEX IF NOT EXISTS video_frames_video ON video_frames(video);
CREATE TABLE IF NOT EXISTS dataset (
  name TEXT PRIMARY KEY, path TEXT, label TEXT, folder TEXT, source TEXT, state TEXT,
  bytes INTEGER, time TEXT, batch TEXT, gen INTEGER,
  pred_label TEXT, pred_conf REAL, own_conf REAL, diag_time TEXT);
CREATE INDEX IF NOT EXISTS dataset_batch ON dataset(batch);
CREATE TABLE IF NOT EXISTS models (
  slot TEXT PRIMARY KEY, gen INTEGER, state TEXT, time TEXT, label TEXT, classes TEXT,
  train_acc REAL, val_acc REAL, epochs INTEGER, features INTEGER, photos INTEGER,
  seconds REAL, fpga INTEGER, npz TEXT, json TEXT, info TEXT);
CREATE TABLE IF NOT EXISTS status (
  time TEXT, ts REAL, cpu_temp REAL, mem_pct REAL, usb_pct REAL, sd_pct REAL, riscv_hb INTEGER);
CREATE INDEX IF NOT EXISTS status_ts ON status(ts);
CREATE TABLE IF NOT EXISTS to_training (
  result_key TEXT, label TEXT, name TEXT, time TEXT, who TEXT, PRIMARY KEY (result_key, label));
CREATE TABLE IF NOT EXISTS reviewed (
  name TEXT PRIMARY KEY, label TEXT, time TEXT, who TEXT);
CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY, time TEXT, who TEXT, op TEXT, target TEXT, n INTEGER, detail TEXT);
CREATE VIEW IF NOT EXISTS batches AS
  SELECT batch, label, folder, gen, MIN(time) AS start, MAX(time) AS stop, COUNT(*) AS photos,
         SUM(state = 'active') AS active, SUM(state = 'disabled') AS disabled,
         SUM(pred_label IS NOT NULL AND pred_label <> label AND state = 'active'
             AND NOT EXISTS (SELECT 1 FROM reviewed r WHERE r.name = dataset.name AND r.label = dataset.label)) AS wrong,
         SUM(pred_label IS NOT NULL AND state = 'active') AS checked,
         SUM(pred_label IS NOT NULL AND pred_label <> label AND state = 'active') AS miss,
         ROUND(AVG(CASE WHEN state = 'active' THEN own_conf END), 3) AS avg_own_conf
  FROM dataset WHERE state <> 'trash' GROUP BY batch;
CREATE VIEW IF NOT EXISTS suspects AS
  SELECT name, path, label, pred_label, ROUND(pred_conf, 3) AS pred_conf, ROUND(own_conf, 3) AS own_conf,
         batch, gen, time FROM dataset
  WHERE state = 'active' AND pred_label IS NOT NULL AND (pred_label <> label OR own_conf < 0.5)
    AND NOT EXISTS (SELECT 1 FROM reviewed r WHERE r.name = dataset.name AND r.label = dataset.label);
CREATE VIEW IF NOT EXISTS kept AS
  SELECT d.name, d.path, d.label, d.pred_label, ROUND(d.pred_conf, 3) AS pred_conf, ROUND(d.own_conf, 3) AS own_conf,
         d.batch, d.gen, d.time, r.time AS kept_time, r.who AS kept_by
  FROM reviewed r JOIN dataset d ON d.name = r.name AND d.label = r.label WHERE d.state = 'active';
CREATE VIEW IF NOT EXISTS recycle_bin AS
  SELECT 'photo' AS kind, name AS key, label AS what, path, time FROM dataset WHERE state = 'trash'
  UNION ALL SELECT 'result', CAST(id AS TEXT), label, jpg, time FROM results WHERE state = 'trash'
  UNION ALL SELECT 'video', name, top_label, file, time FROM videos WHERE state = 'trash'
  UNION ALL SELECT 'model', slot, '第 ' || gen || ' 代', npz, time FROM models WHERE state = 'trash';
"""
VIEWS = ("batches", "suspects", "kept", "recycle_bin")
# v3.7.11: to_training = 辨識紀錄 photos copied into the training photos (「加入訓練照片」): which result,
# which class, the new photo's name. Also not one of TABLES (kept when the index is rebuilt).
KEPT_COL = ("EXISTS (SELECT 1 FROM reviewed r WHERE r.name = dataset.name AND r.label = dataset.label) AS kept")
# v3.7.8: reviewed = photos the person checked in 問題資料 and kept (「標對了，保留」): no longer listed as
# suspects (suspects, batches.wrong) while their label stays the same; batches.miss still counts them
# (交叉驗證 = what the model gets wrong). Not one of TABLES: a person's decision, kept when the index
# tables are rebuilt from the files.
TABLES = ("results", "objects", "videos", "video_frames", "dataset", "models")

EXAMPLES = [
    ("可疑訓練照片（交叉驗證判錯）", "SELECT name, path, label, pred_label, pred_conf, own_conf, batch, gen\n"
                                 "FROM suspects ORDER BY own_conf"),
    ("每一批照片的問題比例", "SELECT batch, label, gen, photos, active, disabled, wrong, checked,\n"
                           "  ROUND(100.0 * wrong / NULLIF(checked, 0), 1) AS wrong_pct\n"
                           "FROM batches ORDER BY wrong_pct DESC, start DESC"),
    ("每一代模型與新增的批次", "SELECT m.gen, m.slot, m.time, ROUND(m.val_acc*100,1) AS val_pct, m.state,\n"
                             "  (SELECT COUNT(*) FROM batches b WHERE b.gen = m.gen) AS new_batches,\n"
                             "  (SELECT SUM(wrong) FROM batches b WHERE b.gen = m.gen) AS new_wrong\n"
                             "FROM models m WHERE m.state <> 'trash' ORDER BY m.gen"),
    ("停用中的照片", "SELECT name, path, label, batch, time FROM dataset WHERE state = 'disabled' ORDER BY time DESC"),
    ("回收桶", "SELECT kind, key, what, path, time FROM recycle_bin ORDER BY time DESC"),
    ("今天每種藥材幾筆", "SELECT label, COUNT(*) AS n, ROUND(AVG(conf)*100,1) AS avg_conf FROM results\n"
                        "WHERE state = 'active' AND day = date('now','localtime') GROUP BY label ORDER BY n DESC"),
    ("信心低於 70% 的結果", "SELECT id, time, label, ROUND(conf*100,1) AS conf, source, jpg FROM results\n"
                          "WHERE state = 'active' AND found = 1 AND conf < 0.7 ORDER BY time DESC"),
    ("多物件照片", "SELECT r.id, r.time, r.pieces, GROUP_CONCAT(o.label, '、') AS herbs, r.jpg\n"
                 "FROM results r JOIN objects o ON o.result_id = r.id\n"
                 "WHERE r.state = 'active' AND r.pieces > 1 GROUP BY r.id ORDER BY r.time DESC"),
    ("FPGA 特徵時間統計", "SELECT pieces, COUNT(*) AS n, ROUND(AVG(feat_ms),2) AS avg_ms,\n"
                        "  ROUND(MIN(feat_ms),2) AS min_ms, ROUND(MAX(feat_ms),2) AS max_ms\n"
                        "FROM results WHERE state = 'active' AND feat_ms IS NOT NULL GROUP BY pieces"),
    ("操作紀錄", "SELECT time, who, op, target, n, detail FROM actions ORDER BY id DESC"),
]

_TS = re.compile(r"(\d{8})_(\d{6})")
_WAKE = threading.Event()


def wake():
    """called by system.notify(): files changed, scan as soon as possible"""
    _WAKE.set()
    if _DB is not None:
        _DB.dirty = True


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _ftime(path):
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path)))
    except OSError:
        return None


def _ts(s):
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return 0.0


def photo_time(path):
    m = _TS.search(os.path.basename(path))
    if m:
        d, t = m.groups()
        return "%s-%s-%s %s:%s:%s" % (d[:4], d[4:6], d[6:], t[:2], t[2:4], t[4:])
    return _ftime(path)


def rel(path):
    return os.path.relpath(path, system.HOME)


def canon(path):
    """the original (not-in-trash) absolute path of a file"""
    return system.original_path(path) if system.in_trash(path) else os.path.abspath(path)


def _walk(top):
    if not os.path.isdir(top):
        return
    for dp, dns, fns in os.walk(top):
        dns[:] = [d for d in dns if not d.startswith(".") and not os.path.islink(os.path.join(dp, d))]
        for fn in fns:
            p = os.path.join(dp, fn)
            if not os.path.islink(p):              # never follow links out of the data folders
                yield p


class DB:
    def __init__(self, path=DB_FILE):
        self.path = path
        self.lock = threading.RLock()
        system.makedirs(os.path.dirname(path))
        self.con = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self.con.row_factory = sqlite3.Row
        with self.lock:
            ver = self.con.execute("PRAGMA user_version").fetchone()[0]
            if ver == 5:                      # same tables; only fix object boxes saved empty (keeps ids + log)
                self.con.executescript(SCHEMA)
                self._repair_objects()
                self.con.execute("PRAGMA user_version = %d" % SCHEMA_VER)
            elif ver != SCHEMA_VER:
                for v in VIEWS:
                    self.con.execute("DROP VIEW IF EXISTS %s" % v)
                for t in TABLES + ("actions",):
                    self.con.execute("DROP TABLE IF EXISTS %s" % t)  # index tables: rebuilt from the files
                self.con.execute("PRAGMA user_version = %d" % SCHEMA_VER)
            for v in VIEWS:                   # views are recreated every start: a newer definition takes effect
                self.con.execute("DROP VIEW IF EXISTS %s" % v)
            self.con.executescript(SCHEMA)
            self.con.execute("PRAGMA journal_mode=WAL")
            self.con.commit()
        system.own(path)
        self._stop = False
        self.last_scan = None
        self.rev = 1                 # bumped on every data change: the web page refreshes
        self.status_rev = 1
        self.job = None              # running diagnosis
        self.dirty = True
        self._sig = None

    def changed(self):
        self.rev += 1

    # ------------------------------------------------------------ freshness
    def roots(self):
        T = system.TRASH
        return [system.DIRS["results"], system.DIRS["dataset"], system.DIRS["models"], system.DIRS["videos"],
                os.path.join(T, "results"), os.path.join(T, "training"), os.path.join(T, "videos")]

    def signature(self):
        sig = []
        for r in self.roots():
            if not os.path.isdir(r):
                sig.append((r, None))
                continue
            for dp, dns, _ in os.walk(r):
                dns[:] = [d for d in dns if not d.startswith(".")]
                try:
                    sig.append((dp, os.stat(dp).st_mtime_ns))
                except OSError:
                    pass
        return tuple(sig)

    def ensure_fresh(self):
        """re-scan if any watched folder changed since the last scan (cheap: folder mtimes only)"""
        with self.lock:
            sig = self.signature()
            if self.dirty or sig != self._sig:
                self.dirty = False
                self.scan()
                self._sig = self.signature()

    # ------------------------------------------------------------ background
    def start(self, status_fn=None):
        if getattr(self, "_started", False):          # one background loop only
            return
        self._started = True

        def loop():
            t_scan = t_stat = 0
            while not self._stop:
                now = time.time()
                if _WAKE.is_set() or now - t_scan >= SCAN_S:
                    _WAKE.clear()
                    t_scan = now
                    try:
                        self.ensure_fresh()
                    except Exception as e:                          # never kill the GUI
                        print("db scan:", e)
                if status_fn and now - t_stat >= STATUS_S:
                    t_stat = now
                    try:
                        self.add_status(status_fn())
                    except Exception as e:
                        print("db status:", e)
                _WAKE.wait(0.5)
        threading.Thread(target=loop, daemon=True, name="db").start()

    def stop(self):
        self._stop = True
        _WAKE.set()

    # ------------------------------------------------------------ writes
    def _repair_objects(self):
        """v3.4.2: results indexed right after a photo stored the boxes of their objects as NULL
        (the recognizer gives tuples). Rebuild those rows from the .json file - same result id."""
        bad = self.con.execute("SELECT DISTINCT r.id, r.json FROM results r JOIN objects o ON o.result_id = r.id "
                               "WHERE o.x0 IS NULL").fetchall()
        n = 0
        for rid, js in bad:
            try:
                with open(os.path.join(system.HOME, js), encoding="utf-8") as f:
                    info = json.load(f)
            except (OSError, ValueError):
                continue
            self.con.execute("DELETE FROM objects WHERE result_id = ?", (rid,))
            self._insert_objects(rid, info)
            n += 1
        if n:
            print("db: repaired the boxes of %d results" % n)
        return n

    def add_result_json(self, json_path, info=None):
        """index one result right after it was saved (the scan would find it too)"""
        if info is not None:
            # index exactly what is in the .json file (tuples -> lists, numpy numbers -> numbers),
            # so a result looks the same whether it came from the camera just now or from a scan
            info = json.loads(json.dumps(info, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
        with self.lock:
            self._upsert_result(json_path, info)
            self.con.commit()
        self.changed()

    def _upsert_result(self, json_path, info=None):
        key = rel(canon(json_path))
        state = "trash" if system.in_trash(json_path) else "active"
        jpg = json_path[:-5] + ".jpg"
        row = self.con.execute("SELECT id, state, json FROM results WHERE key = ?", (key,)).fetchone()
        if row:
            if (row["state"], row["json"]) != (state, rel(json_path)):
                self.con.execute("UPDATE results SET state = ?, json = ?, jpg = ? WHERE id = ?",
                                 (state, rel(json_path), rel(jpg), row["id"]))
                return True
            return False
        if info is None:
            with open(json_path, encoding="utf-8") as f:
                info = json.load(f)
        if not isinstance(info, dict):
            raise ValueError("not a result")
        num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        txt = lambda v: v if isinstance(v, str) else (None if v is None else str(v))
        found = bool(info.get("found", True))
        fus = num(info.get("feat_us"))
        info = dict(info, time=txt(info.get("time")), label=txt(info.get("label")), source=txt(info.get("source")),
                    model=txt(info.get("model")), conf=num(info.get("conf")),
                    pieces=num(info.get("pieces")) if info.get("pieces") is not None else (1 if found else 0))
        cur = self.con.execute(
            "INSERT INTO results (key, state, time, day, source, label, conf, pieces, found, model, feat_ms,"
            " fpga, bbox, crop, top, jpg, json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, state, info.get("time"), (info.get("time") or "")[:10], info.get("source"), info.get("label"),
             info.get("conf"), info.get("pieces"), int(found), info.get("model"),
             None if fus is None else round(fus / 1000.0, 3), int(bool(info.get("hw"))),
             json.dumps(info.get("bbox")), json.dumps(info.get("crop")), json.dumps(info.get("top")),
             rel(jpg), rel(json_path)))
        self._insert_objects(cur.lastrowid, info)
        return True

    def _insert_objects(self, rid, info):
        num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        box4 = lambda b: [num(x) for x in b][:4] if isinstance(b, (list, tuple)) and len(b) >= 4 else [None] * 4
        txt = lambda v: v if isinstance(v, str) else (None if v is None else str(v))
        found = bool(info.get("found", True))
        objs = [o for o in (info.get("objects") or []) if isinstance(o, dict)] if isinstance(info.get("objects"), list) else []
        if not objs and found and info.get("bbox"):
            objs = [{"label": info.get("label"), "conf": info.get("conf"), "box": info.get("bbox")}]
        self.con.executemany("INSERT INTO objects VALUES (?,?,?,?,?,?,?,?)",
                             [(rid, i, txt(o.get("label")), num(o.get("conf")), *box4(o.get("box")))
                              for i, o in enumerate(objs)])

    def add_status(self, st):
        disks = {d.get("name"): d.get("pct") for d in (st.get("storage") or []) if d.get("kind") == "disk"}
        with self.lock:
            self.con.execute("INSERT INTO status VALUES (?,?,?,?,?,?,?)",
                             (st.get("time") or _now(), time.time(), st.get("cpu_temp"), st.get("mem_pct"),
                              disks.get("USB 系統碟"), disks.get("SD 卡"), st.get("riscv_heartbeat")))
            self.con.execute("DELETE FROM status WHERE ts < ?", (time.time() - STATUS_KEEP_DAYS * 86400,))
            self.con.commit()
        self.status_rev += 1

    def log(self, op, target, n=1, detail="", who="網頁"):
        with self.lock:
            self.con.execute("INSERT INTO actions (time, who, op, target, n, detail) VALUES (?,?,?,?,?,?)",
                             (_now(), who, op, target, n, detail))
            self.con.commit()
        self.changed()

    # ------------------------------------------------------------ folder scan (files -> index)
    def scan(self):
        with self.lock:
            t0 = time.time()
            ch = [self._scan_results(), self._scan_videos(), self._scan_models(), self._scan_dataset()]
            if ch[2] or ch[3]:
                self._assign_batches()
            self.con.commit()
            if any(ch):
                self.changed()
            self.last_scan = {"time": _now(), "seconds": round(time.time() - t0, 3)}

    def _scan_results(self):
        found = {}
        for top in (system.DIRS["results"], os.path.join(system.TRASH, "results")):
            for p in _walk(top):
                if p.endswith(".json"):
                    found[rel(canon(p))] = p
        changed = False
        for key, p in found.items():
            try:
                changed |= self._upsert_result(p)
            except Exception as e:                       # one broken file must not stop the scan
                print("db: skip %s (%s)" % (p, type(e).__name__))
        gone = [r[0] for r in self.con.execute("SELECT key FROM results") if r[0] not in found]
        for key in gone:
            rid = self.con.execute("SELECT id FROM results WHERE key = ?", (key,)).fetchone()[0]
            self.con.execute("DELETE FROM objects WHERE result_id = ?", (rid,))
            self.con.execute("DELETE FROM results WHERE id = ?", (rid,))
        return changed or bool(gone)

    def _scan_videos(self):
        found = {}
        for top in (system.DIRS["videos"], os.path.join(system.TRASH, "videos")):
            for p in _walk(top):
                if p.endswith(".mjpeg"):
                    found[os.path.basename(canon(p))[:-6]] = p
        have = {r["name"]: dict(r) for r in self.con.execute("SELECT name, state, file, bytes FROM videos")}
        changed = False
        for name, path in found.items():
            state = "trash" if system.in_trash(path) else "active"
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            old = have.get(name)
            if old and (old["state"], old["file"], old["bytes"]) == (state, rel(path), size):
                continue
            csvp = path[:-6] + ".csv"
            frames, labels = [], {}
            if os.path.exists(csvp):
                try:
                    with open(csvp, encoding="utf-8-sig") as f:
                        for r in csv.DictReader(f):
                            try:
                                frames.append((name, int(r["frame"]), float(r["t"]), r["label"], float(r["conf"]),
                                               r.get("stable"), float(r.get("stable_conf") or 0)))
                                k = r.get("stable") or r["label"]
                                labels[k] = labels.get(k, 0) + 1
                            except (KeyError, ValueError, TypeError):
                                pass                   # a broken line: skip it, keep the rest
                except (OSError, UnicodeDecodeError, csv.Error):
                    pass
            self.con.execute("DELETE FROM video_frames WHERE video = ?", (name,))
            self.con.executemany("INSERT INTO video_frames VALUES (?,?,?,?,?,?,?)", frames)
            self.con.execute("INSERT OR REPLACE INTO videos VALUES (?,?,?,?,?,?,?,?,?)",
                             (name, state, photo_time(path), len(frames), frames[-1][2] if frames else None, size,
                              max(labels, key=labels.get) if labels else None, rel(path),
                              rel(csvp) if os.path.exists(csvp) else None))
            changed = True
        for name in set(have) - set(found):
            self.con.execute("DELETE FROM videos WHERE name = ?", (name,))
            self.con.execute("DELETE FROM video_frames WHERE video = ?", (name,))
            changed = True
        return changed

    def _model_files(self):
        out = {}
        for top in (system.DIRS["models"], os.path.join(system.TRASH, "training", "models")):
            for p in _walk(top):
                fn = os.path.basename(p)
                if fn.endswith(".npz") and not fn.startswith("feature_cache") and ".tmp" not in fn:
                    slot = os.path.basename(canon(p))[:-4]
                    state = "trash" if system.in_trash(p) else \
                        ("disabled" if os.path.basename(os.path.dirname(p)) == "_disabled" else "active")
                    out[slot] = (state, p)
        return out

    def _scan_models(self):
        found = self._model_files()
        rows = []
        for slot, (state, p) in found.items():
            jp = p[:-4] + ".json"
            try:
                with open(jp, encoding="utf-8") as f:
                    info = json.load(f)
            except (OSError, ValueError):
                info = {"time": _ftime(p)}
            rows.append([slot, None, state, info.get("time"), info.get("label"), "、".join(info.get("classes", [])),
                         info.get("train_acc"), info.get("val_acc"), info.get("epochs"), info.get("features"),
                         sum((info.get("counts") or {}).values()) or None, info.get("seconds"),
                         int(bool(info.get("fpga"))), rel(p), rel(jp) if os.path.exists(jp) else None,
                         json.dumps(info, ensure_ascii=False)])
        rows.sort(key=lambda r: (r[3] or "", r[0]))
        for g, r in enumerate(rows, 1):
            r[1] = g
        old = sorted(tuple(r) for r in self.con.execute("SELECT slot, gen, state, time, npz FROM models"))
        new = sorted((r[0], r[1], r[2], r[3], r[13]) for r in rows)
        if old == new:
            return False
        self.con.execute("DELETE FROM models")
        self.con.executemany("INSERT INTO models VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        return True

    def _scan_dataset(self):
        ds = system.DIRS["dataset"]
        sub2label = {sub: lab for lab, sub in system.CLASS_DIRS.items()}
        have = {r[0]: (r[1], r[2]) for r in self.con.execute("SELECT name, path, state FROM dataset")}
        seen = {}                                    # name -> [(path, class folder, state)]
        for top in (ds, os.path.join(system.TRASH, rel(ds))):
            for p in _walk(top):
                if not p.lower().endswith(IMG_EXT):
                    continue
                parts = os.path.relpath(canon(p), ds).split(os.sep)
                if parts[0] not in sub2label or len(parts) > 3:
                    continue
                state = "trash" if system.in_trash(p) else ("disabled" if parts[1:2] == ["_disabled"] and
                                                             len(parts) == 3 else "active")
                seen.setdefault(os.path.basename(canon(p)), []).append((p, parts[0], state))
        found = {}
        for name, items in seen.items():
            # the file the index already knows by this name keeps it; any other photo with the same
            # name (old versions named photos by the time only, SD imports by the card's file name)
            # is renamed to a name of its own, so every photo has exactly one row and one key.
            items.sort(key=lambda it: rel(it[0]) != have.get(name, ("",))[0])
            found[name] = items[0]
            for p, sub, state in items[1:]:
                try:
                    p, new = self._rename_unique(p, seen.keys() | found.keys())
                except OSError:
                    continue
                found[new] = (p, sub, state)
        ins, upd = [], []
        for name, (p, sub, state) in found.items():
            if name not in have:
                try:
                    ins.append((name, rel(p), sub2label[sub], sub, "web" if name.startswith(("sd_", "up_")) else
                                ("video" if name.startswith("vid_") else "photo"), state,
                                os.path.getsize(p), photo_time(p)))
                except OSError:
                    pass
            elif have[name] != (rel(p), state):
                upd.append((rel(p), sub2label[sub], sub, state, name))
        gone = [(n,) for n in have if n not in found]
        self.con.executemany("INSERT INTO dataset (name, path, label, folder, source, state, bytes, time)"
                             " VALUES (?,?,?,?,?,?,?,?)", ins)
        self.con.executemany("UPDATE dataset SET path = ?, label = ?, folder = ?, state = ? WHERE name = ?", upd)
        self.con.executemany("DELETE FROM dataset WHERE name = ?", gone)
        return bool(ins or upd or gone)

    def _assign_batches(self):
        gens = [(_ts(t), g) for g, t in self.con.execute(
            "SELECT gen, time FROM models WHERE state <> 'trash' ORDER BY gen")]
        rows = list(self.con.execute("SELECT name, folder, time FROM dataset ORDER BY folder, time, name"))
        upd, cur, last, bid, gen = [], None, 0.0, None, None
        for name, folder, t in rows:
            ts = _ts(t)
            if folder != cur or ts - last > BATCH_GAP_S:
                cur = folder
                bid = "%s@%s" % (folder, (t or "").replace("-", "").replace(":", "").replace(" ", "_"))
                gen = next((g for gt, g in gens if gt >= ts), None)
            last = ts
            upd.append((bid, gen, name))
        self.con.executemany("UPDATE dataset SET batch = ?, gen = ? WHERE name = ?", upd)

    # ------------------------------------------------------------ data management (moves files)
    @staticmethod
    def _rename_unique(p, taken=()):
        """rename p (also in the recycle bin) to a name that exists nowhere; returns (new path, key)"""
        d, fn = os.path.split(p)
        stem, ext = os.path.splitext(fn)
        trash_tag = ""
        if system.in_trash(p) and "~" in stem:
            stem, trash_tag = stem.rsplit("~", 1)
            trash_tag = "~" + trash_tag
        while True:
            new_stem = "%s_%s" % (stem, uuid.uuid4().hex[:6])
            dst = os.path.join(d, new_stem + trash_tag + ext)
            if not os.path.lexists(dst) and new_stem + ext not in taken:
                break
        os.replace(p, dst)
        system.notify()
        return dst, new_stem + ext

    def _move(self, src, dst_dir):
        system.makedirs(dst_dir)
        dst = system.free_path(os.path.join(dst_dir, os.path.basename(src)))
        os.replace(src, dst)
        system.own(dst)
        return dst

    def _rows(self, sql, args):
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, args)]

    def act(self, kind, op, keys=(), batch=None, to=None, who="網頁"):
        """The one place that changes data. kind: photo | result | video | model.
        ops: disable, enable (photo, model) / relabel, keep, unkeep (photo) / trash, restore, purge (all).
        Returns how many items were changed. Everything is checked against the files first."""
        self.ensure_fresh()
        keys = [str(k) for k in (keys or [])]
        if kind == "photo":
            rows = self._rows("SELECT * FROM dataset WHERE batch = ?", (batch,)) if batch else \
                self._rows("SELECT * FROM dataset WHERE name IN (%s)" % ",".join("?" * len(keys)), keys)
        elif kind == "result":
            ids = [int(k) for k in keys if k.isdigit() and len(k) < 16]      # only real ids
            rows = self._rows("SELECT * FROM results WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)
        elif kind == "video":
            rows = self._rows("SELECT * FROM videos WHERE name IN (%s)" % ",".join("?" * len(keys)), keys)
        elif kind == "model":
            keys = [k for k in keys if SLOT_RE.match(k)]
            rows = self._rows("SELECT * FROM models WHERE slot IN (%s)" % ",".join("?" * len(keys)), keys)
        else:
            raise ValueError("不支援的資料種類")
        if kind == "photo" and op in ("keep", "unkeep"):     # v3.7.8: 標對了，保留 / 取消保留 (no file moves)
            now = _now()
            with self.lock:
                if op == "keep":
                    act = [r for r in rows if r["state"] == "active"]
                    self.con.executemany("INSERT OR REPLACE INTO reviewed (name, label, time, who) VALUES (?, ?, ?, ?)",
                                         [(r["name"], r["label"], now, who) for r in act])
                else:
                    act = [r for r in rows if self.con.execute("SELECT 1 FROM reviewed WHERE name = ?",
                                                               (r["name"],)).fetchone()]
                    self.con.executemany("DELETE FROM reviewed WHERE name = ?", [(r["name"],) for r in act])
                self.con.commit()
            target = "、".join(keys[:3]) + ("…" if len(keys) > 3 else "")
            self.log("保留訓練照片（標對了）" if op == "keep" else "取消保留訓練照片", target, len(act), "", who)
            return len(act)
        if op == "relabel" and (kind != "photo" or to not in system.CLASS_DIRS):
            raise ValueError("沒有這個類別：%s" % to)
        ok = {"photo": ("disable", "enable", "relabel", "trash", "restore", "purge"),
              "model": ("disable", "enable", "trash", "restore", "purge"),
              "result": ("trash", "restore", "purge"), "video": ("trash", "restore", "purge")}[kind]
        if op not in ok:
            raise ValueError("這種資料不能「%s」" % op)
        n = 0
        H = system.HOME
        for r in rows:
            files = {"photo": [r.get("path")], "result": [r.get("jpg"), r.get("json")],
                     "video": [r.get("file"), r.get("csv")], "model": [r.get("npz"), r.get("json")]}[kind]
            files = [os.path.join(H, f) for f in files if f and os.path.exists(os.path.join(H, f))]
            if not files:
                continue
            st = r["state"]
            if op == "trash" and st != "trash":
                system.move_to_trash(files)
            elif op == "restore" and st == "trash":
                system.restore_from_trash(files)
            elif op == "purge" and st == "trash":
                system.purge(files)
                if kind == "photo":
                    with self.lock:
                        self.con.execute("DELETE FROM reviewed WHERE name = ?", (r["name"],))
            elif op == "disable" and st == "active":
                for f in files:
                    self._move(f, os.path.join(os.path.dirname(f), "_disabled"))
            elif op == "enable" and st == "disabled":
                for f in files:
                    self._move(f, os.path.dirname(os.path.dirname(f)))
            elif op == "relabel" and st != "trash" and r["label"] != to:
                base = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS[to])
                self._move(files[0], os.path.join(base, "_disabled") if st == "disabled" else base)
                with self.lock:
                    self.con.execute("UPDATE dataset SET pred_label = NULL, pred_conf = NULL, own_conf = NULL "
                                     "WHERE name = ?", (r["name"],))
                    self.con.execute("DELETE FROM reviewed WHERE name = ?", (r["name"],))
            else:
                continue
            n += 1
        self.dirty = True
        self.ensure_fresh()
        names = {"disable": "停用", "enable": "啟用", "relabel": "改標類別", "trash": "移到回收桶",
                 "restore": "從回收桶還原", "purge": "永久刪除"}
        kinds = {"photo": "訓練照片", "result": "辨識結果", "video": "影片", "model": "模型"}
        target = batch or "、".join(keys[:3]) + ("…" if len(keys) > 3 else "")
        self.log("%s%s" % (names[op], kinds[kind]), target, n, ("→ " + to) if to else "", who)
        return n

    def added_to_training(self, result_key):
        """v3.7.11: [{label, name, state}] training photos made from this result that still exist"""
        with self.lock:
            rows = self.con.execute(
                "SELECT t.label, t.name, d.state FROM to_training t JOIN dataset d ON d.name = t.name "
                "WHERE t.result_key = ? AND d.state <> 'trash' ORDER BY t.time", (result_key,)).fetchall()
        return [{"label": r[0], "name": r[1], "state": r[2]} for r in rows]

    def note_added_to_training(self, result_key, label, name, who="網頁"):
        with self.lock:
            self.con.execute("INSERT OR REPLACE INTO to_training (result_key, label, name, time, who) VALUES (?, ?, ?, ?, ?)",
                             (result_key, label, name, _now(), who))
            self.con.commit()

    def save_diagnosis(self, rows, what):
        """returns (suspects, kept): what 問題資料 lists, and the photos kept by a person (v3.7.8)"""
        now = _now()
        with self.lock:
            self.con.execute("UPDATE dataset SET pred_label = NULL, pred_conf = NULL, own_conf = NULL")
            self.con.executemany("UPDATE dataset SET pred_label = ?, pred_conf = ?, own_conf = ?, diag_time = ? "
                                 "WHERE name = ?", [(p, c, o, now, n) for n, p, c, o in rows])
            self.con.commit()
            sus = self.con.execute("SELECT COUNT(*) FROM suspects").fetchone()[0]
            kept = self.con.execute("SELECT COUNT(*) FROM kept WHERE pred_label IS NOT NULL AND "
                                    "(pred_label <> label OR own_conf < 0.5)").fetchone()[0]
        self.log("資料診斷", what, len(rows), "可疑 %d 張" % sus + ("（另有 %d 張已保留）" % kept if kept else ""), "系統")
        return sus, kept

    # ------------------------------------------------------------ reads
    def query(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, args)]

    def one(self, sql, args=()):
        rows = self.query(sql, args)
        return rows[0] if rows else None

    def run_sql(self, sql):
        """Read-only SQL for the web page. Only SELECT / WITH; a read-only connection plus an
        authorizer that refuses anything but reading (no ATTACH, PRAGMA, writes); row and time limits.
        Changes go through act() (the buttons), which moves files safely."""
        s = (sql or "").strip().rstrip(";").strip()
        if not s:
            raise ValueError("請輸入 SQL")
        if len(s) > 10000:
            raise ValueError("SQL 太長")
        if s.split(None, 1)[0].upper() not in ("SELECT", "WITH"):
            raise ValueError("SQL 只能查詢（SELECT / WITH）；停用、改標、回收請用結果下方的按鈕")
        if ";" in s:
            raise ValueError("一次只能執行一個查詢")
        con = sqlite3.connect("file:%s?mode=ro" % self.path, uri=True, timeout=5)
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                   getattr(sqlite3, "SQLITE_RECURSIVE", 33)}
        bad_fn = {"load_extension", "readfile", "writefile", "fts3_tokenizer", "sqlite_offset"}

        def auth(action, a1, a2, dbname, src):
            if action not in allowed:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION and (a2 or "").lower() in bad_fn:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ and (a1 or "").startswith("sqlite_") and a1 != "sqlite_master":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        con.set_authorizer(auth)
        try:                                    # no giant strings / blobs (memory)
            con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 5_000_000)
            con.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 20_000)
        except AttributeError:
            pass
        t0 = time.time()
        con.set_progress_handler(lambda: 1 if time.time() - t0 > SQL_MAX_S else 0, 10000)
        try:
            cur = con.execute(s)
            cols = [c[0] for c in cur.description or []]
            rows = cur.fetchmany(SQL_MAX_ROWS + 1)
        except sqlite3.DatabaseError as e:
            msg = str(e)
            if "interrupted" in msg:
                raise ValueError("查詢超過 %d 秒，已中止" % SQL_MAX_S)
            if "not authorized" in msg or "prohibited" in msg:
                raise ValueError("這個查詢不被允許（只能讀取本系統的資料表）")
            raise ValueError(msg)
        finally:
            con.close()
        return {"columns": cols, "rows": [[v if not isinstance(v, bytes) else "(二進位)" for v in r]
                                          for r in rows[:SQL_MAX_ROWS]],
                "truncated": len(rows) > SQL_MAX_ROWS, "ms": round((time.time() - t0) * 1000, 1)}

    def schema(self):
        out = []
        with self.lock:
            for name, kind in self.con.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','view')"
                                               " AND name NOT LIKE 'sqlite_%' ORDER BY type, name"):
                cols = [r[1] + " " + (r[2] or "") for r in self.con.execute("PRAGMA table_info(%s)" % name)]
                n = self.con.execute("SELECT COUNT(*) FROM %s" % name).fetchone()[0]
                out.append({"table": name, "kind": kind, "columns": cols, "rows": n})
        return out

    def counts(self):
        """the ONE place every page gets its totals from"""
        q = lambda sql: self.one(sql)["n"]
        out = {"results": q("SELECT COUNT(*) AS n FROM results WHERE state = 'active'"),
               "videos": q("SELECT COUNT(*) AS n FROM videos WHERE state = 'active'"),
               "photos": q("SELECT COUNT(*) AS n FROM dataset WHERE state = 'active'"),
               "disabled": q("SELECT COUNT(*) AS n FROM dataset WHERE state = 'disabled'"),
               "models": q("SELECT COUNT(*) AS n FROM models WHERE state <> 'trash'"),
               "trash": q("SELECT COUNT(*) AS n FROM recycle_bin")}
        return out

    def timeline(self):
        return {"models": self.query("SELECT slot, gen, state, time, val_acc, train_acc, photos, classes FROM models "
                                     "WHERE state <> 'trash' ORDER BY gen"),
                "batches": self.query("SELECT * FROM batches ORDER BY start"),
                "results": self.query("SELECT substr(time, 1, 13) AS hour, COUNT(*) AS n FROM results "
                                      "WHERE state = 'active' GROUP BY hour ORDER BY hour"),
                "now": _now(), "classes": list(system.CLASS_DIRS)}


_DB = None


def get():
    global _DB
    if _DB is None:
        _DB = DB()
    return _DB
