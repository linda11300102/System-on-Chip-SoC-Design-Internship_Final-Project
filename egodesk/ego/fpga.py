# -*- coding: utf-8 -*-
"""
flower_feat PL accelerator access (/dev/flower_feat, driver flower_feat.ko).

    hw = FlowerFeat()
    if hw.available: cnt = hw.counts(rgb)      # rgb: uint8 (128,128,3) -> int64 (236,)
"""
import os
import struct
import threading
import time

import numpy as np

DEV = "/dev/flower_feat"
NPIX = 128 * 128
NCNT = 236
RES_WORDS = 496            # v3 driver: features + FG_COUNT + ROW/COL projections + mode/times
# ego_ioctl.h: FF_IOC_GET_INFO = _IOR('F', 1, struct ff_info /* 13 u32 */), FF_IOC_SET_FG = _IOW('F', 3, u32)
IOC_GET_INFO = (2 << 30) | (52 << 16) | (ord("F") << 8) | 1
IOC_SET_FG = (1 << 30) | (4 << 16) | (ord("F") << 8) | 3
INFO_FG_CFG = 10           # index of fg_cfg in struct ff_info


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

    def info(self):
        """struct ff_info as a tuple of 13 u32"""
        import fcntl
        buf = bytearray(52)
        fcntl.ioctl(self.fd, IOC_GET_INFO, buf)
        return struct.unpack("<13I", bytes(buf))

    def ensure_fg(self, cfg):
        """v3.7: make the PL use FG_CFG = cfg (C_TH | D_TH << 8); True when it reads back.
        The register keeps its value until the PL is reprogrammed, so normally this is one GET_INFO."""
        if getattr(self, "fg_ok", None) == cfg:
            return True
        try:
            import fcntl
            if self.info()[INFO_FG_CFG] & 0xFFFF != cfg:
                fcntl.ioctl(self.fd, IOC_SET_FG, struct.pack("<I", cfg))
            ok = self.info()[INFO_FG_CFG] & 0xFFFF == cfg
        except (OSError, TypeError):
            ok = False
        self.fg_ok = cfg if ok else None
        if not ok:
            self.error = "FG_CFG 0x%04x not accepted" % cfg
        return ok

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
