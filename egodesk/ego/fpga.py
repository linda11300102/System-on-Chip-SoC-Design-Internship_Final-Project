# -*- coding: utf-8 -*-
"""
flower_feat PL accelerator access (/dev/flower_feat, driver flower_feat.ko).

    hw = FlowerFeat()
    if hw.available: cnt = hw.counts(rgb)      # rgb: uint8 (128,128,3) -> int64 (236,)
"""
import os
import threading
import time

import numpy as np

DEV = "/dev/flower_feat"
NPIX = 128 * 128
NCNT = 236
RES_WORDS = 496            # v3 driver: features + FG_COUNT + ROW/COL projections + mode/times


def _sysfs():
    for p in ("/sys/class/flower_feat/flower_feat/stats", "/sys/class/misc/flower_feat/stats"):
        if os.path.exists(p):
            return p
    return None


class FlowerFeat:
    def __init__(self):
        self.lock = threading.Lock()
        self.fd = None
        self.error = None
        self.open()

    def open(self):
        if self.fd is not None:
            return True
        try:
            self.fd = os.open(DEV, os.O_RDWR)
            self.error = None
        except OSError as e:
            self.fd = None
            self.error = str(e)
        return self.fd is not None

    @property
    def available(self):
        return self.fd is not None or self.open()

    def counts(self, rgb):
        a = np.ascontiguousarray(rgb, dtype=np.uint8).reshape(NPIX, 3).astype(np.uint32)
        words = (a[:, 0] << 16) | (a[:, 1] << 8) | a[:, 2]
        with self.lock:
            os.write(self.fd, words.astype("<u4").tobytes())
            raw = os.read(self.fd, NCNT * 4)
        return np.frombuffer(raw, "<u4").astype(np.int64)

    def analyze(self, rgb):
        """v3: counts + foreground projections in one PL run.
        -> dict(counts, rows, cols, fg_count, mode, xfer_us, total_us); rows None with the v2 driver"""
        a = np.ascontiguousarray(rgb, dtype=np.uint8).reshape(NPIX, 3).astype(np.uint32)
        words = (a[:, 0] << 16) | (a[:, 1] << 8) | a[:, 2]
        with self.lock:
            os.write(self.fd, words.astype("<u4").tobytes())
            raw = os.read(self.fd, RES_WORDS * 4)
        r = np.frombuffer(raw, "<u4").astype(np.int64)
        out = {"counts": r[:NCNT], "rows": None, "cols": None, "fg_count": None,
               "mode": None, "xfer_us": None, "total_us": None}
        if len(r) >= RES_WORDS:
            out.update(fg_count=int(r[236]), rows=r[237:365].tolist(), cols=r[365:493].tolist(),
                       mode="dma" if r[493] else "cpu", xfer_us=int(r[494]), total_us=int(r[495]))
        return out

    def stats(self):
        p = _sysfs()
        out = {}
        if p:
            for line in open(p):
                k, _, v = line.partition(" ")
                out[k] = v.strip()
        return out


def irq_count():
    try:
        for line in open("/proc/interrupts"):
            if "flower_feat" in line:
                return sum(int(x) for x in line.split()[1:3] if x.isdigit())
    except OSError:
        pass
    return None
