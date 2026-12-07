# -*- coding: utf-8 -*-
"""
datacheck.py - find training photos that look wrong (EgoDesk v3.2)

5-fold cross-validation over the active training photos: every photo is predicted by
a small model that was trained WITHOUT it, so a photo in the wrong class folder (or a
blurred / empty / mixed one) gets a low probability for its own label. The features
come from the same cache as the trainer (FPGA when available), so after one training
run this takes only a few seconds.

Result per photo -> db.dataset: pred_label, pred_conf, own_conf (probability of the
folder's own label). The web page groups them per batch and per model generation.
"""
import hashlib
import time

import numpy as np

from . import model, system

FOLDS = 5
NO_HERB = "找不到藥材"
ITERS = 2000      # v3.7.29: the trainer's own steps (model.train_momentum, l2 model.TRAIN_L2): the numbers
                  # are what the trained model gives, not those of a quicker, softer model


def run(database, progress=None):
    files = model.dataset_files()                        # active photos only (no _disabled, no trash)
    counts = {}
    for lab, _ in files:
        counts[lab] = counts.get(lab, 0) + 1
    classes = [c for c in system.CLASS_DIRS if counts.get(c, 0) >= FOLDS]
    files = [(l, p) for l, p in files if l in classes]
    if len(classes) < 2:
        raise ValueError("至少要 2 個類別、每類 %d 張以上才能診斷" % FOLDS)
    X, Xf, keep = model.build_features(files, progress)
    ok = model.herb_rows(X, keep)                       # v3.6: a herb photo without a herb is not learnt ...
    y = np.array([classes.index(l) for l, _ in keep])
    paths = sorted({p for _, p in keep})
    fold_of = {p: int(hashlib.md5(p.encode()).hexdigest(), 16) % FOLDS for p in paths}
    rf = np.array([fold_of[p] for _, p in keep])
    P = np.zeros((len(y), len(classes)), np.float32)
    for k in range(FOLDS):
        tr, te = (rf != k) & ok, rf == k
        if not te.any():
            continue
        A = np.concatenate([X[tr], Xf[tr]])
        ya = np.concatenate([y[tr], y[tr]])
        mu, sd = A.mean(0), A.std(0) + 1e-3
        W, b = model.train_momentum(((A - mu) / sd).astype(np.float32), ya, len(classes), ITERS)
        P[te] = model.softmax(((X[te] - mu) / sd) @ W + b)
        if progress:
            progress(k + 1, FOLDS)
    out = {}
    for (lab, path), p in zip(keep, P):
        out.setdefault(path, []).append(p)
    rows = []
    import os
    nofind = {path for (lab, path), g in zip(keep, ok) if not g}
    for (lab, path) in sorted(set(keep)):
        if path in nofind:                              # ... and shows up as suspicious: re-take it closer / brighter
            rows.append((os.path.basename(path), NO_HERB, 1.0, 0.0))
            continue
        p = np.mean(out[path], axis=0)
        k = int(p.argmax())
        rows.append((os.path.basename(path), classes[k], float(p[k]), float(p[classes.index(lab)])))
    saved = database.save_diagnosis(rows, "交叉驗證 %d 類" % len(classes))
    sus, kept = saved if saved else (sum(1 for r in rows if r[3] < 0.5), 0)     # a database without the views
    return {"photos": len(rows), "classes": classes, "suspects": sus, "kept": kept,   # v3.7.8: = the 問題資料 list
            "time": time.strftime("%Y-%m-%d %H:%M:%S")}
