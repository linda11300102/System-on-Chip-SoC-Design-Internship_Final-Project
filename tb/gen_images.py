#!/usr/bin/env python3
"""Make test images (128x128, 0x00RRGGBB) for tb_flower_feat.v and the
expected foreground projections (python model of the v3 mask)."""
import random, sys
N = 128
def img_random(seed):
    r = random.Random(seed)
    return [r.randrange(1 << 24) for _ in range(N * N)]
def img_blob(seed, x0, y0, x1, y1):
    """light, slightly noisy background with a brown/red 'herb' rectangle+ellipse"""
    r = random.Random(seed)
    px = []
    for y in range(N):
        for x in range(N):
            if x0 <= x <= x1 and y0 <= y <= y1 and ((x - (x0+x1)/2)**2/((x1-x0)/2+0.5)**2 + (y-(y0+y1)/2)**2/((y1-y0)/2+0.5)**2) <= 1.0:
                R, G, B = 150 + r.randrange(40), 60 + r.randrange(30), 40 + r.randrange(30)
            else:
                v = 225 + r.randrange(25); R, G, B = v, v - r.randrange(6), v - r.randrange(8)
            px.append((R << 16) | (G << 8) | B)
    return px
def img_const(v): return [v] * (N * N)
def img_grad(): return [((x*2) << 16) | ((y*2) << 8) | ((x+y) & 0xff) for y in range(N) for x in range(N)]
IMAGES = [
    ("random1", img_random(1)),
    ("blob",    img_blob(7, 30, 40, 90, 100)),
    ("blob_edge", img_blob(9, 0, 0, 40, 127)),
    ("white",   img_const(0xF0F0F0)),
    ("black",   img_const(0x000000)),
    ("grad",    img_grad()),
]
def fg(p, c_th=40, d_th=96):
    R, G, B = (p >> 16) & 255, (p >> 8) & 255, p & 255
    mx, mn = max(R, G, B), min(R, G, B)
    return (mx - mn) >= c_th or mx < d_th
def proj(px, c_th=40, d_th=96):
    rows = [0]*N; cols = [0]*N; cnt = 0
    for i, p in enumerate(px):
        if fg(p, c_th, d_th):
            rows[i // N] += 1; cols[i % N] += 1; cnt += 1
    return rows, cols, cnt
if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    with open(f"{out}/images.hex", "w") as f:
        for _, px in IMAGES:
            for p in px: f.write(f"{p:06x}\n")
    with open(f"{out}/images.txt", "w") as f:
        f.write(" ".join(n for n, _ in IMAGES) + "\n")
    print(len(IMAGES), "images")
