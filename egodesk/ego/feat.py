# -*- coding: utf-8 -*-
"""
feature extractor FEAT_VER 2 - integer math, bit-exact with the PL IP rtl/flower_feat.v

Input : 128 x 128 RGB888 pixels (raster order)
Output: 236 raw 32-bit counters, in the IP's read order
  [0:6]     sum R, sum G, sum B, sum R^2, sum G^2, sum B^2
  [6:168]   HSV histogram 18 H x 3 S x 3 V      (bin = h*9 + s*3 + v)
  [168:227] uniform LBP histogram (59 bins) on the 64x64 grey image
  [227:236] gradient orientation histogram (9 x 20 deg), weighted by |gx|+|gy|
"""
import numpy as np

N = 128
M = 64
NCNT = 236

# ---- uniform LBP table (same as model.py v1)
def _lbp_table():
    t = np.zeros(256, np.int64)
    idx = 0
    for c in range(256):
        bits = [(c >> i) & 1 for i in range(8)]
        if sum(bits[i] != bits[(i + 1) % 8] for i in range(8)) <= 2:
            t[c] = idx
            idx += 1
        else:
            t[c] = -1
    t[t < 0] = idx
    return t


LBP_TABLE = _lbp_table()                      # values 0..58
# gradient bin boundaries 20..160 deg, Q8 constants
ANG_C = [int(round(256 * np.cos(np.radians(20 * j)))) for j in range(1, 9)]
ANG_S = [int(round(256 * np.sin(np.radians(20 * j)))) for j in range(1, 9)]


def hsv_bins(rgb):
    """rgb: (...,3) int -> (hbin, sbin, vbin) int arrays"""
    r, g, b = (rgb[..., i].astype(np.int64) for i in range(3))
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    d = mx - mn
    num = np.where(mx == r, np.where(g >= b, g - b, 6 * d - (b - g)),
                   np.where(mx == g, 2 * d + b - r, 4 * d + r - g))
    h = np.zeros_like(d)
    nz = d > 0
    h[nz] = np.minimum((3 * num[nz]) // d[nz], 17)
    s = np.where(mx == 0, 0, np.where(3 * d >= 2 * mx, 2, np.where(3 * d >= mx, 1, 0)))
    v = (mx * 3) >> 8
    return h, s, v


def counts(rgb):
    """rgb: uint8 array (128,128,3) -> int64 array (236,)"""
    a = rgb.astype(np.int64)
    out = np.zeros(NCNT, np.int64)
    out[0:3] = a.reshape(-1, 3).sum(0)
    out[3:6] = (a * a).reshape(-1, 3).sum(0)
    h, s, v = hsv_bins(a)
    out[6:168] = np.bincount((h * 9 + s * 3 + v).ravel(), minlength=162)
    grey = (77 * a[..., 0] + 150 * a[..., 1] + 29 * a[..., 2]) >> 8
    D = (grey[0::2, 0::2] + grey[0::2, 1::2] + grey[1::2, 0::2] + grey[1::2, 1::2]) >> 2   # 64x64
    c = D[1:-1, 1:-1]
    nb = [D[:-2, :-2], D[:-2, 1:-1], D[:-2, 2:], D[1:-1, 2:], D[2:, 2:], D[2:, 1:-1], D[2:, :-2], D[1:-1, :-2]]
    code = np.zeros(c.shape, np.int64)
    for i, n in enumerate(nb):
        code |= (n >= c).astype(np.int64) << i
    out[168:227] = np.bincount(LBP_TABLE[code].ravel(), minlength=59)
    gx = D[1:-1, 2:] - D[1:-1, :-2]
    gy = D[2:, 1:-1] - D[:-2, 1:-1]
    flip = (gy < 0) | ((gy == 0) & (gx < 0))
    gx = np.where(flip, -gx, gx)
    gy = np.where(flip, -gy, gy)
    mag = np.abs(gx) + np.abs(gy)
    k = np.zeros_like(gx)
    for C, S in zip(ANG_C, ANG_S):
        k += (gy * C - gx * S >= 0).astype(np.int64)
    out[227:236] = np.bincount(k.ravel(), weights=mag.ravel(), minlength=9).astype(np.int64)
    return out


def normalize(cnt):
    """236 raw counters -> 236 float32 features"""
    cnt = np.asarray(cnt, np.float64)
    n = N * N
    mean = cnt[0:3] / n
    std = np.sqrt(np.maximum(cnt[3:6] / n - mean ** 2, 0))
    hsv = cnt[6:168] / n
    lbp = cnt[168:227] / ((M - 2) * (M - 2))
    hog = cnt[227:236] / max(cnt[227:236].sum(), 1.0)
    return np.concatenate([hsv, mean / 255.0, std / 255.0, lbp, hog]).astype(np.float32)
