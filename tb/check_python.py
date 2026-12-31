#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""電路模擬的 236 個特徵，和 Python 版（egodesk/ego/feat.py）逐一比對。

    python3 tb/check_python.py         （需要 iverilog、numpy；約 1 分鐘）

6 張測試影像，全部相同時結束碼是 0。
"""
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "egodesk")]
from ego import feat                    # noqa: E402
from gen_images import IMAGES           # noqa: E402

ADDR = [0x040 + 4 * i for i in range(6)] + [0x100 + 4 * i for i in range(162)] + \
       [0x400 + 4 * i for i in range(59)] + [0x500 + 4 * i for i in range(9)]


def main():
    d = tempfile.mkdtemp(prefix="check_python_")
    try:
        subprocess.run([sys.executable, os.path.join(HERE, "gen_images.py"), "."], cwd=d, check=True,
                       stdout=subprocess.DEVNULL)
        src = [os.path.join(HERE, f) for f in ("tb_flower_feat.v", "axil_bfm.v", "flower_feat_v2_ref.v")]
        subprocess.run(["iverilog", "-g2005", "-o", "t.vvp"] + src +
                       [os.path.join(HERE, "..", "rtl", "flower_feat.v")], cwd=d, check=True, stderr=subprocess.DEVNULL)
        subprocess.run(["vvp", "-n", "t.vvp"], cwd=d, check=True, stdout=subprocess.DEVNULL)
        hw = {}
        with open(os.path.join(d, "v3s.txt")) as f:
            for line in f:
                im, a, v = line.split()
                hw[(int(im), int(a, 16))] = int(v, 16)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    total = 0
    for i, (name, px) in enumerate(IMAGES):
        rgb = np.array([[(p >> 16) & 255, (p >> 8) & 255, p & 255] for p in px], np.uint8).reshape(128, 128, 3)
        diff = sum(int(s) != hw[(i, a)] for s, a in zip(feat.counts(rgb), ADDR))
        total += diff
        print("%-4s  %-9s  %d 個特徵，%d 個不同" % ("FAIL" if diff else "PASS", name, len(ADDR), diff))
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
