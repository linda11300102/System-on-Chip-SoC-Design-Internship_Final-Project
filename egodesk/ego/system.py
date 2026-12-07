# -*- coding: utf-8 -*-
"""Paths, settings, result/training storage and the recognizer."""
import collections
import csv
import json
import os
import pwd
import shutil
import time
import uuid

import numpy as np

# ------------------------------------------------------------------ folders
HOME = os.environ.get("EGO_HOME", "/home/ego/herb")
DIRS = {
    "results":  os.path.join(HOME, "results"),             # 辨識結果 (jpg + json + results.csv)
    "videos":   os.path.join(HOME, "videos"),              # 錄影 (.mjpeg + .csv)
    "dataset":  os.path.join(HOME, "training", "dataset"), # 訓練資料 (每類一個資料夾)
    "models":   os.path.join(HOME, "training", "models"),  # 訓練好的模型檔
    "captures": os.path.join(HOME, "captures"),            # 一般照片
    "fonts":    os.path.join(HOME, "fonts"),               # 自己加的字型 (.ttf/.ttc/.otf)
}
CONFIG_FILE = os.path.join(HOME, "config.json")
CAL_FILE = os.path.join(HOME, "touch_cal.json")

CLASSES = ["紅參", "黨參", "西洋參", "丹參", "玫瑰花", "月季花"]          # order = RISC-V LED1 blinks (index + 1)
CLASS_DIRS = {"紅參": "redginseng", "黨參": "dangshen", "西洋參": "americanginseng",
              "丹參": "danshen", "玫瑰花": "rose", "月季花": "chinarose", "其他": "other"}

try:
    _EGO = pwd.getpwnam("ego")
    OWNER = (_EGO.pw_uid, _EGO.pw_gid)
except KeyError:
    OWNER = None


def own(path):
    """files are written by root (the GUI service) - give them to user ego"""
    if OWNER and os.geteuid() == 0:
        try:
            os.chown(path, *OWNER)
        except OSError:
            pass


def makedirs(path):
    if not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
        p = path
        while p.startswith(HOME) and p != HOME:
            own(p)
            p = os.path.dirname(p)
        own(HOME)


def init_folders():
    makedirs(HOME)
    for d in DIRS.values():
        makedirs(d)
    for c in list(CLASS_DIRS.values()):
        makedirs(os.path.join(DIRS["dataset"], c))
    readme = os.path.join(HOME, "README.txt")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8") as f:
            f.write("EgoDesk 資料夾\n"
                    "  results/            辨識結果：日期/時間_結果.jpg + .json，results.csv 為總表\n"
                    "  videos/             影片辨識錄影：clip_時間.mjpeg + .csv\n"
                    "  training/dataset/   訓練資料：每個類別一個資料夾\n"
                    "  training/models/    訓練好的模型檔\n"
                    "  captures/           一般照片\n"
                    "  fonts/              放入 .ttf/.ttc/.otf 字型，在「字型設定」即可選用\n")
        own(readme)


# ------------------------------------------------------------------ config
DEFAULTS = {"font": "", "font_scale": 1.0, "theme": "dark", "video_rate": 3, "vote": 7,
            # v3: remote results (MQTT broker on the PC) and the RISC-V button/LED co-processor
            "mqtt": {"host": "", "port": 1883, "user": "ego", "password": ""},
            "web": {"enabled": True, "port": 8080, "user": "", "password": ""},   # empty = MQTT account
            "riscv": True,
            # v3.5.3: lamps flicker at twice the mains frequency; the camera must match it or the
            # picture gets moving dark stripes. Taiwan = 60 Hz -> 2. (0 = off, 1 = 50 Hz, 2 = 60 Hz)
            "camera_power_line": 2,
            # v3.5.3: fixed exposure in units of 0.1 ms, a multiple of 1/120 s (83, 167, 250, 333) so
            # each line of the picture gets the same number of lamp flickers -> no stripes.
            # 83 = what the training photos were taken with. 0 = let the camera decide (auto).
            "camera_exposure": 83,
            # v3.5.4: with a fixed exposure the gain must be fixed too (the camera's auto mode
            # had left it at 192 = 3x too bright). 64 = the camera's own default.
            "camera_gain": 64,
            # v3.7.15: the board's own time zone is UTC (8 hours behind Taiwan). EgoDesk uses this one for
            # every time it shows or stores. POSIX form: needs no tzdata. "CST-8" = UTC+8, no summer time
            # (Taiwan). "" = leave the board's own setting.
            "timezone": "CST-8"}


def apply_timezone(cfg):
    """v3.7.15: use cfg["timezone"] for time.localtime / strftime and SQLite 'localtime' in this process.
    Only plain POSIX TZ text is taken (letters, digits, + - : , . / <>); anything else is ignored."""
    import re
    tz = cfg.get("timezone", "")
    if not isinstance(tz, str) or not tz or len(tz) > 64 or not re.fullmatch(r"[A-Za-z0-9+\-:,./<>_]+", tz):
        return False
    os.environ["TZ"] = tz
    if hasattr(time, "tzset"):          # not on Windows
        time.tzset()
    return True


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        try:
            self.update(json.load(open(CONFIG_FILE, encoding="utf-8")))
        except (OSError, ValueError):
            pass

    def save(self):
        makedirs(HOME)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(self, f, ensure_ascii=False, indent=1)
        own(CONFIG_FILE)


# ------------------------------------------------------------------ recognizer
class Recognizer:
    """
    Demo classifier based on colour statistics of the centre region.
    The real model (PL feature IP + trained classifier in training/models/)
    will replace predict(); the rest of the system does not change.
    """
    name = "示範：色彩統計"

    def predict(self, img, ref=None):
        """Rough colour rules (four ginseng-type herbs + two flowers) on the herb pixels only.
        img: the herb's box (or a whole photo); ref: brightness of the empty paper (0..1).
        Thresholds measured on the board's USB camera (2026-11-21) and phone photos.
        Good enough to try the system; train a real model in 訓練資料 / 模型訓練."""
        t0 = time.time()
        a = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
        mx, mn = a.max(axis=2), a.min(axis=2)
        bright_px = a.mean(axis=2)
        sat_px = (mx - mn) / (mx + 1e-6)
        if ref is None:
            ref = float(np.median(bright_px))
        fg = (bright_px < ref - 0.10) | (sat_px > 0.30)
        if fg.mean() < 0.01:                     # nothing on the paper
            fg = np.ones_like(fg)
        r, g, b = (float(a[..., i][fg].mean()) for i in range(3))
        sat = float(sat_px[fg].mean())
        bright = (r + g + b) / 3
        rg = r / (g + 1e-6)
        if rg > 1.45 and sat > 0.4 and bright > 0.27:          # red / pink petals
            label = "玫瑰花" if b > g else "月季花"
        elif bright < 0.27:                                     # dark slices
            label = "紅參" if (rg > 1.25 or (rg > 1.18 and sat > 0.5)) else "丹參"
        else:                                                   # light roots
            votes = (rg > 1.11) + (bright < 0.39) + (sat > 0.395)
            label = "黨參" if votes >= 2 else "西洋參"
        conf = 0.55
        return {"label": label, "conf": conf, "ms": int((time.time() - t0) * 1000),
                "feat": {"R": round(r, 3), "G": round(g, 3), "B": round(b, 3), "S": round(sat, 3)},
                "model": self.name}


class Smoother:
    """majority vote over the last N predictions (for video recognition)"""

    def __init__(self, n=7):
        self.hist = collections.deque(maxlen=n)

    def push(self, res):
        self.hist.append(res)
        votes = collections.Counter(r["label"] for r in self.hist)
        label, n = votes.most_common(1)[0]
        conf = np.mean([r["conf"] for r in self.hist if r["label"] == label])
        return {"label": label, "conf": float(conf), "votes": n, "total": len(self.hist)}

    def reset(self):
        self.hist.clear()


# ------------------------------------------------------------------ results storage
CSV_HEAD = ["time", "source", "label", "conf", "file", "features", "model"]


def save_result(jpeg, res, source="photo"):
    day = time.strftime("%Y%m%d")
    d = os.path.join(DIRS["results"], day)
    makedirs(d)
    stem = time.strftime("%H%M%S") + "_" + CLASS_DIRS.get(res["label"], "x")
    jp = os.path.join(d, stem + ".jpg")
    with open(jp, "wb") as f:
        f.write(jpeg)
    own(jp)
    info = dict(res, time=time.strftime("%Y-%m-%d %H:%M:%S"), source=source, file=os.path.relpath(jp, HOME))
    js = os.path.join(d, stem + ".json")
    with open(js, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=1)
    own(js)
    table = os.path.join(DIRS["results"], "results.csv")
    new = not os.path.exists(table)
    with open(table, "a", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f)
        if new:
            wr.writerow(CSV_HEAD)
        fe = res.get("feat", {})
        wr.writerow([info["time"], source, res["label"], "%.3f" % res["conf"], info["file"],
                     " ".join("%s=%s" % kv for kv in fe.items()), res.get("model", "")])
    own(table)
    try:                                       # v3.2: index it now so the web page sees it at once
        from . import db
        db.get().add_result_json(js, info)
    except Exception:
        pass
    return jp


def list_results():
    out = []
    root = DIRS["results"]
    if not os.path.isdir(root):
        return out
    for day in sorted(os.listdir(root), reverse=True):
        dd = os.path.join(root, day)
        if not os.path.isdir(dd):
            continue
        for fn in sorted(os.listdir(dd), reverse=True):
            if fn.endswith(".json"):
                try:
                    info = json.load(open(os.path.join(dd, fn), encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                info["_json"] = os.path.join(dd, fn)
                info["_jpg"] = os.path.join(dd, fn[:-5] + ".jpg")
                out.append(info)
    return out


# ------------------------------------------------------------------ recycle bin (v3.2)
# Nothing is deleted straight away: files move to ~/herb/_trash/<same relative path>,
# the web page lists them (回收桶) and can restore them or delete them for good.
TRASH = os.path.join(HOME, "_trash")


def trash_path(path):
    return os.path.join(TRASH, os.path.relpath(os.path.abspath(path), HOME))


def free_path(dst, sep="_"):
    """dst if nothing is there, else dst with a short random tag - never overwrite a file"""
    if not os.path.lexists(dst):
        return dst
    base, ext = os.path.splitext(dst)
    while True:
        c = "%s%s%s%s" % (base, sep, uuid.uuid4().hex[:6], ext)
        if not os.path.lexists(c):
            return c


def move_to_trash(paths):
    """move files into the recycle bin (same relative path); returns how many moved"""
    n = 0
    for p in paths:
        if not p or not os.path.exists(p):
            continue
        dst = trash_path(p)
        makedirs(os.path.dirname(dst))
        dst = free_path(dst, "~")             # ~tag is removed again when restoring
        os.replace(p, dst)
        n += 1
    notify()
    return n


def notify():
    """files changed: the web index re-scans within a second"""
    try:
        from . import db
        db.wake()
    except Exception:
        pass


def in_trash(path):
    return os.path.abspath(path).startswith(TRASH + os.sep)


def original_path(trash_file):
    """where a file in the recycle bin came from (the ~N suffix of a name clash removed)"""
    rel = os.path.relpath(os.path.abspath(trash_file), TRASH)
    base, ext = os.path.splitext(rel)
    if "~" in os.path.basename(base):
        base = base.rsplit("~", 1)[0]
    return os.path.join(HOME, base + ext)


def restore_from_trash(paths):
    """move files from the recycle bin back to where they were; returns how many"""
    n = 0
    for p in paths:
        if not p or not in_trash(p) or not os.path.exists(p):
            continue
        dst = original_path(p)
        makedirs(os.path.dirname(dst))
        dst = free_path(dst)
        os.replace(p, dst)
        own(dst)
        n += 1
    notify()
    return n


def purge(paths):
    """delete for good - only files that are already in the recycle bin"""
    n = 0
    for p in paths:
        if p and in_trash(p) and os.path.isfile(p):
            os.remove(p)
            n += 1
    notify()
    return n


def delete_result(info):
    move_to_trash([info.get("_jpg"), info.get("_json")])


def save_training(jpeg, label, prefix="cam"):
    d = os.path.join(DIRS["dataset"], CLASS_DIRS[label])
    makedirs(d)
    # v3.3: every photo gets a name no other photo has (any class, disabled or in the recycle
    # bin) - the class is in the name and a random tag makes two shots in the same ms differ
    while True:
        t = time.time()
        fn = os.path.join(d, "%s_%s_%03d_%s_%s.jpg" % (prefix, time.strftime("%Y%m%d_%H%M%S", time.localtime(t)),
                                                    int(t * 1000) % 1000, CLASS_DIRS[label], uuid.uuid4().hex[:6]))
        try:
            f = open(fn, "xb")
            break
        except FileExistsError:
            continue
    with f:
        f.write(jpeg)
    own(fn)
    notify()
    return fn


def training_counts():
    out = {}
    for label, sub in CLASS_DIRS.items():
        d = os.path.join(DIRS["dataset"], sub)
        out[label] = len([f for f in os.listdir(d) if f.endswith(".jpg")]) if os.path.isdir(d) else 0
    return out


def list_videos():
    d = DIRS["videos"]
    if not os.path.isdir(d):
        return []
    return sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith(".mjpeg")), reverse=True)


def disk_usage(path=HOME):
    try:
        u = shutil.disk_usage(path)
        return u.used, u.total
    except OSError:
        return 0, 0
