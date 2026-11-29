#!/usr/bin/env python3
"""Compare the flower_feat simulation dumps.
  * v3 (stream) == v2 (board-verified) for all 236 feature counters
  * v3 (AXI-Lite pixels) == v3 (stream)
  * row / column projections and FG_COUNT == python model, both thresholds
  * restart in the middle of an image gives the same result as a clean run
Prints one line per check and 'ALL PASS' at the end."""
import sys
from gen_images import IMAGES, proj
def load(fn):
    d = {}
    for line in open(fn):
        im, a, v = line.split()
        d[(int(im), int(a, 16))] = int(v, 16)
    return d
FEAT = [0x040 + 4*i for i in range(6)] + [0x100 + 4*i for i in range(162)] + \
       [0x400 + 4*i for i in range(59)] + [0x500 + 4*i for i in range(9)]
assert len(FEAT) == 236
v2, v3s, v3l, v3c, v3r = (load(f) for f in ("v2.txt", "v3s.txt", "v3l.txt", "v3c.txt", "v3r.txt"))
fails = 0; checks = 0
def check(name, ok, detail=""):
    global fails, checks
    checks += 1
    if not ok: fails += 1
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  " + detail))
def proj_ok(dump, im, c_th, d_th):
    rows, cols, cnt = proj(IMAGES[im][1], c_th, d_th)
    r = [dump[(im, 0x600 + 4*i)] for i in range(128)]
    c = [dump[(im, 0x800 + 4*i)] for i in range(128)]
    return r == rows and c == cols and dump[(im, 0x01C)] == cnt, (sum(r), sum(rows), dump[(im, 0x01C)], cnt)
for im, (name, _) in enumerate(IMAGES):
    bad = [a for a in FEAT if v2[(im, a)] != v3s[(im, a)]]
    check(f"{name:9s} 236 features v3(stream) == v2", not bad, f"{len(bad)} differ, first {bad[:3]}")
    check(f"{name:9s} PIXCOUNT 16384, DONE", v3s[(im, 0x00C)] == 16384 and (v3s[(im, 0x000)] & 2) == 2)
    ok, det = proj_ok(v3s, im, 40, 96)
    check(f"{name:9s} projections + FG_COUNT", ok, str(det))
for im in (1, 2):
    bad = [a for a in FEAT + [0x01C] + list(range(0x600, 0xA00, 4)) if v3l[(im, a)] != v3s[(im, a)]]
    check(f"{IMAGES[im][0]:9s} AXI-Lite path == stream path", not bad, f"{len(bad)} differ")
ok, det = proj_ok(v3c, 1, 0x14, 0x32)
check("blob      projections with FG_CFG C_TH=20 D_TH=50", ok, str(det))
check("blob      FG_CFG read back 0x3214", v3c[(1, 0x018)] == 0x3214)
ok, det = proj_ok(v3c, 0, 40, 160)
check("random1   projections with FG_CFG C_TH=40 D_TH=160 (EgoDesk v3.7)", ok, str(det))
check("random1   FG_CFG read back 0xA028", v3c[(0, 0x018)] == 0xA028)
bad = [a for a in FEAT + list(range(0x600, 0xA00, 4)) if v3r[(2, a)] != v3s[(2, a)]]
check("restart in the middle of an image", not bad, f"{len(bad)} differ")
# bounding box from the projections, as the driver will do it
rows, cols, cnt = proj(IMAGES[1][1])
def span(v, th):
    idx = [i for i, n in enumerate(v) if n >= th]
    return (idx[0], idx[-1]) if idx else None
print("blob bbox (th=3):", "x", span(cols, 3), "y", span(rows, 3), "expected x 30..90, y 40..100")
check("blob bounding box", span(cols, 3) == (30, 90) and span(rows, 3) == (40, 100))
print(f"{checks - fails}/{checks} checks", "ALL PASS" if not fails else "FAILED")
sys.exit(1 if fails else 0)
