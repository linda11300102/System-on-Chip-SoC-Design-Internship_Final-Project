"""bbox.py - find and draw the herb's bounding box (EgoDesk v3).

flower_feat v3 counts foreground pixels per row and per column of the 128x128
image (ROW_PROJ / COL_PROJ). The box is where the projections rise above a
small threshold, which ignores a few stray pixels. A pure-numpy version of the
same foreground rule is used when the FPGA is not available, and as the
reference in the tests.
"""
from collections import deque

N = 128
C_TH_DEFAULT = 40     # chroma (max - min) threshold, same reset value as the RTL
D_TH_DEFAULT = 96     # dark threshold (max < D_TH is foreground)
MIN_LINE = 3          # a row / column needs this many foreground pixels
MIN_AREA = 48         # v3.6 (was 328) = MIN_PIECE cells; small rose buds are ~50-200 px; empty paper stays 0
# v3.7: what EgoDesk writes to FG_CFG (and uses in numpy). The pictures are light-corrected first
# (paper = 200 grey), so "darker than 160" = clearly darker than the paper. Pale rose buds
# (chroma ~20, brightness ~145) were neither colourful (>= 40) nor dark (< 96) -> "找不到藥材".
# Measured on the 650 photos: herbs not found 18 -> 10, empty paper still never a herb.
FG_C_TH = 40
FG_D_TH = 160
FG_CFG = (FG_D_TH << 8) | FG_C_TH      # 0xA028


def projections_sw(rgb, c_th=C_TH_DEFAULT, d_th=D_TH_DEFAULT):
    """Software model of the hardware projections.
    rgb: numpy uint8 array (128, 128, 3). Returns (rows, cols, count) as lists."""
    import numpy as np
    a = rgb.astype(np.int16)
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    fg = ((mx - mn) >= c_th) | (mx < d_th)
    rows = fg.sum(axis=1).astype(int).tolist()
    cols = fg.sum(axis=0).astype(int).tolist()
    return rows, cols, int(fg.sum())


MIN_PIECE = 12        # cells of the 64x64 grid (= 48 px of 128x128); smaller = noise / crumbs
MIN_PIECE_FRAC = 0.08 # ... or smaller than 8 % of the biggest piece


def _labels(mask):
    """4-connected component labels of a bool array (label = index of one pixel, -1 = background).
    Pure numpy: neighbour-min propagation + pointer jumping, no scipy needed."""
    import numpy as np
    H, W = mask.shape
    big = H * W
    lab = np.where(mask, np.arange(big).reshape(H, W), big)
    while True:
        m = lab.copy()
        m[1:, :] = np.minimum(m[1:, :], lab[:-1, :])
        m[:-1, :] = np.minimum(m[:-1, :], lab[1:, :])
        m[:, 1:] = np.minimum(m[:, 1:], lab[:, :-1])
        m[:, :-1] = np.minimum(m[:, :-1], lab[:, 1:])
        m = np.where(mask, m, big)
        flat = m.ravel()
        fg = flat < big
        flat[fg] = flat[flat[fg]]                      # pointer jumping: follow the label's own label
        m = flat.reshape(H, W)
        if np.array_equal(m, lab):
            return np.where(mask, lab, -1)
        lab = m


SPLIT_FRAC = 0.3      # v3.7.4: inside one 64x64-grid piece, a part this big (of its biggest part) is a herb of its own


WARM_C = 14           # v3.7.16: second look: red - blue at least this = a warm (yellow / brown) pale herb.
                      # Paper after the light fix, also the display box's bluish paper: never a blob of it.
WARM_MIN = 60         # ... and a piece found only that way needs this many cells (a pale slice: 129-189;
                      # the sliver of a slice lying outside the view: 27, stays "no herb")


def warm_fg(rgb, c_th=C_TH_DEFAULT, d_th=D_TH_DEFAULT, warm=WARM_C):
    """v3.7.16: the foreground plus warm pale pixels (red - blue >= warm). Measured: on the display
    box's paper (100 photos, away from the herbs) and on the 50 empty photos of the 650: no pixel
    (none in a blob, none at all with R - B >= 14); on the 3 pale 西洋參 slices found by nothing else:
    376-616 px."""
    import numpy as np
    a = rgb.astype(np.int16)
    mx, mn = a.max(axis=2), a.min(axis=2)
    return ((mx - mn) >= c_th) | (mx < d_th) | ((a[:, :, 0] - a[:, :, 2]) >= warm)


def projections_warm(rgb, c_th=C_TH_DEFAULT, d_th=D_TH_DEFAULT, warm=WARM_C):
    fg = warm_fg(rgb, c_th, d_th, warm)
    return fg.sum(axis=1).astype(int).tolist(), fg.sum(axis=0).astype(int).tolist(), int(fg.sum())


def shape_info(rgb, c_th=C_TH_DEFAULT, d_th=D_TH_DEFAULT, warm=None):
    """Pieces and shape of the herb(s) in a prepared 128x128 image (same foreground rule as the PL).
    Returns {"pieces": n, "elong": e, "fill": f, "boxes": [...], "parts": [...], "lab": 64x64, "cells": {...}}:
      pieces  number of separate pieces (touching / overlapping pieces count as one)
      elong   area-weighted sqrt(major / minor axis variance): 1 = round, 4 = a long stick
      fill    area-weighted piece area / its own box area: low for a diagonal stick
      parts   one dict per piece, biggest first: id, n (cells), box (128x128 coords), elong, fill
      lab     64x64 grid: the piece in each cell, -1 = paper, -2 = a cell two pieces share
      cells   {id: 64x64 bool} the cells of each kept piece (piece_crop paints the other pieces)
    Computed on a 64x64 grid (2x2 'any'), about 10 ms on the Zynq ARM.
    v3.7.4: two herbs whose nearest edges are 1-2 pixels apart (in the 128x128 view; about 5-10 px of
    a 640x480 photo) were one piece: the 2x2 'any' of the grid joins them. So every grid piece is also
    looked at on the full 128x128 mask: when it falls apart there into two or more big parts (each >=
    SPLIT_FRAC of the biggest and >= MIN_PIECE cells), every big part is a piece of its own and the
    rest (a small tip, a sepal) goes to the nearest big part. No split when the centre of one part's
    box lies inside another part's box (_nested): that is one herb falling apart. Herbs that touch,
    or are joined only by their blurred grey rim / shadow, stay one piece (v3.7.9: the "core" split
    that tried to separate those also cut single herbs). A grid piece that is not split is exactly
    what it was before."""
    import numpy as np
    a = rgb.astype(np.int16)
    fg = ((a.max(axis=2) - a.min(axis=2)) >= c_th) | (a.max(axis=2) < d_th)
    if warm is not None:                                  # v3.7.16: the second look (model.analyze)
        fg = warm_fg(rgb, c_th, d_th, warm)
    g = fg.reshape(64, 2, 64, 2).any(axis=(1, 3))
    glab = _labels(g)
    gids, gsizes = np.unique(glab[glab >= 0], return_counts=True)
    lab = glab.copy()
    cells = {int(i): glab == i for i in gids}
    pieces = {int(i): int(n) for i, n in zip(gids, gsizes)}
    first = {int(i): int(i) for i in gids}                    # a grid label is its first cell's index
    split_from = {}
    big_groups = [int(i) for i, n in zip(gids, gsizes) if n >= 2 * MIN_PIECE]
    if big_groups:
        # v3.7.9: split on the whole 128x128 foreground only. v3.7.4-v3.7.8 split on the herb's "core"
        # (colourful or darker than 96); that also cut single herbs with a paler band in two (a 紅參
        # with a lighter cap: #154 and #180 on the board), so it was taken out again.
        SM = _split_mask(a, fg, c_th)
        L = _labels(SM)
        L4 = L.reshape(64, 2, 64, 2).transpose(0, 2, 1, 3).reshape(64, 64, 4)
        chroma = a.max(axis=2) - a.min(axis=2)
        for G in big_groups:
            gm = cells[G]
            sub = [int(c) for c in np.unique(L4[gm]) if c >= 0]
            if len(sub) < 2:
                continue
            sc = {c: (L4 == c).any(axis=2) for c in sub}
            sn = {c: int(m.sum()) for c, m in sc.items()}
            top = max(sn.values())
            big = [c for c in sub if sn[c] >= MIN_PIECE and sn[c] >= SPLIT_FRAC * top]
            if len(big) < 2:
                continue
            big = _join_coloured(L, SM, chroma, big, sc)      # v3.7.14: parts of one pale herb stay together
            if len(big) < 2:
                continue
            own = {c: sc[c].copy() for c in big}
            rest = np.argwhere(gm & ~np.logical_or.reduce([sc[c] for c in big]))   # rim, shadow, small bits
            if len(rest):
                dist = np.stack([np.abs(rest[:, None, :] - np.argwhere(sc[c])[None, :, :]).max(2).min(1)
                                 for c in big], 1)
                near = dist.argmin(1)                  # the nearest big part (first one on a tie)
                for j, c in enumerate(big):
                    q = rest[near == j]
                    own[c][q[:, 0], q[:, 1]] = True
            if _nested(own.values()):
                continue                                  # one herb falling apart, not herbs side by side
            del cells[G], pieces[G], first[G]
            lab[gm] = -2
            for c in big:
                pid = 64 * 64 + c                             # never the same as a grid label
                split_from[pid] = G                           # v3.7.15: told apart here: never joined again
                cells[pid], pieces[pid] = own[c], int(own[c].sum())
                first[pid] = int(np.flatnonzero(own[c]).min())
            for c in big:
                only = own[c] & ~np.logical_or.reduce([own[o] for o in big if o != c])
                lab[only] = 64 * 64 + c
    if pieces and PALE_C:
        top = max(pieces.values())
        small = {i for i, n in pieces.items() if n < MIN_PIECE or n < MIN_PIECE_FRAC * top}
        _pale_bodies(a, fg, lab, cells, pieces, first, small, split_from)   # v3.7.15
    if not pieces:
        return {"pieces": 0, "elong": 1.0, "fill": 0.0, "boxes": [], "parts": [], "lab": lab, "cells": {}}
    top = max(pieces.values())
    keep = [(i, n) for i, n in pieces.items() if n >= MIN_PIECE and n >= MIN_PIECE_FRAC * top]
    keep.sort(key=lambda t: (-t[1], first[t[0]]))
    tot = float(sum(n for _, n in keep)) or 1.0
    el = fi = 0.0
    parts, kept = [], {}
    for i, n in keep:
        ys, xs = np.nonzero(cells[i])
        cov = np.cov(np.stack([xs, ys]).astype(np.float64)) if n > 2 else np.eye(2)
        ev = np.sort(np.linalg.eigvalsh(cov))
        e = min(float(np.sqrt((ev[1] + 0.25) / (ev[0] + 0.25))), 8.0)
        bw, bh = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
        f = n / float(bw * bh)
        el += e * n / tot
        fi += f * n / tot
        box = (2 * int(xs.min()), 2 * int(ys.min()), 2 * int(xs.max()) + 1, 2 * int(ys.max()) + 1)
        parts.append({"id": int(i), "n": int(n), "box": box, "elong": e, "fill": f})
        kept[int(i)] = cells[i]
    return {"pieces": len(parts), "elong": el, "fill": fi, "boxes": [p["box"] for p in parts],
            "parts": parts, "lab": lab, "cells": kept}


SPLIT_D = 120         # v3.7.10: for telling pieces apart: the pale grey rim / shadow (not darker than this) ...
SPLIT_RIM = 3         # ... within this many pixels of the open paper is left out ...
SPLIT_ERODE = 0       # ... and every thin neck (< 2*SPLIT_ERODE+1 px) is cut


def _grow(m, r):
    """m grown by r pixels (square)"""
    import numpy as np
    if r <= 0:
        return m.copy()
    h, w = m.shape
    p = np.pad(m, ((0, 0), (r, r)))
    o = np.zeros_like(m)
    for dx in range(2 * r + 1):                 # a square is a row then a column (v3.7.15: faster)
        o |= p[:, dx:dx + w]
    p = np.pad(o, ((r, r), (0, 0)))
    o = np.zeros_like(m)
    for dy in range(2 * r + 1):
        o |= p[dy:dy + h, :]
    return o


def _split_mask(a, fg, c_th):
    """the mask the pieces are told apart on (v3.7.10): the foreground without its outer pale rim (the
    blurred grey edge and the shadow on the paper: not colourful, not darker than SPLIT_D, and within
    SPLIT_RIM pixels of the open paper), then eroded by SPLIT_ERODE pixels (cuts the thin necks left
    between two herbs). Pale parts inside a herb (a 西洋參 slice's middle, a paler band across a 紅參)
    are not next to the open paper, so they stay, and they are as wide as the herb, so erosion keeps them."""
    import numpy as np
    pale = ((a.max(axis=2) - a.min(axis=2)) < c_th) & (a.max(axis=2) >= SPLIT_D)
    bg = ~fg
    lab = _labels(bg)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    outside = np.isin(lab, edge[edge >= 0])           # paper reaching the border (not a hole in a herb)
    m = fg & ~(pale & _grow(outside, SPLIT_RIM))
    return ~_grow(~m, SPLIT_ERODE) if SPLIT_ERODE else m


SPLIT_GAP = 3         # v3.7.14: the gap between two parts = pixels within this many pixels of both ...
SPLIT_GAP_C = 15      # ... and when a quarter of it or more is at least this colourful, it is herb, not paper


def _join_coloured(L, SM, chroma, big, sc):
    """v3.7.14: big parts (labels of L, the split mask's components) whose gap is coloured are one herb.
    A pale 西洋參 slice or rose bud in an over-bright picture (the paper at 255) is only partly colourful
    enough to be foreground, so its foreground falls apart into patches; between the patches is the
    herb's own pale yellow / pink (chroma 25-38). Between two herbs lying close together is the paper
    (chroma under 10, measured on the 650 photos). Joined parts are one part (sc of the first one gets
    the cells of all of them); returns the parts that are left."""
    import numpy as np
    grown = {c: _grow(L == c, SPLIT_GAP) for c in big}
    root = {c: c for c in big}

    def find(c):
        while root[c] != c:
            c = root[c]
        return c
    for i, c1 in enumerate(big):
        for c2 in big[i + 1:]:
            g = grown[c1] & grown[c2] & ~SM
            if g.sum() >= 3 and np.percentile(chroma[g], 25) >= SPLIT_GAP_C:
                r1, r2 = find(c1), find(c2)
                if r1 != r2:
                    root[max(r1, r2)] = min(r1, r2)
    left = []
    for c in big:
        r = find(c)
        if r != c:
            sc[r] = sc[r] | sc[c]
        elif r not in left:
            left.append(r)
    return [c for c in big if c in left]


PALE_C = 14           # v3.7.15: herb-ish: colour at least this (paper after the light fix: 2-10, also where
                      # the lamp leaves it darker, max 183-188, so brightness is no help) ...
PALE_W = 2            # ... and the filled-in outline at least 2*PALE_W+1 pixels wide (no thin bands)
PALE_DARK = 140       # only pale herbs: pieces whose foreground's median max is at least this
PALE_BODY = 160       # v3.7.17: a body this bright (median max) is a pale herb even when a piece is a dark tip
PALE_TIP = 20         # ... (a dark tip: median max down to PALE_DARK - PALE_TIP; 黨參 / 紅參 / 丹參 bodies < 155)
PALE_ELL = 0.93       # v3.7.17: two or more pieces become one only when the body is ellipse-like (_ellipse_fill)
PALE_ELL_SPLIT = 0.96 # ... and parts the v3.7.4 split told apart only when it is clearly one (two slices 1-2 px
                      # apart: 0.86-0.90; two straight bars end to end: 0.955)
PALE_WARM2 = 10       # v3.7.18: a second try for a ragged body: warm pale pixels (red - blue) count too
PALE_ADD = 0.25       # one piece is only grown when its body adds at least this part of its cells


def _fill(m):
    """m with its holes (background not reaching the border) filled"""
    import numpy as np
    lab = _labels(~m)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    return m | ((lab >= 0) & ~np.isin(lab, edge[edge >= 0]))


def _pale_bodies(a, fg, lab, cells, pieces, first, small, split_from):
    """v3.7.15: under the display box's bright lamp a 西洋參 slice is a thin brownish outline (colour 15-45,
    max 135-190) around a middle almost as white as the paper; only bits of the outline are foreground,
    so one slice was two pieces (#253) or the box covered half of it (#255, #256). Here the outline is
    found with a lower bar (PALE_C), closed by 1 px and filled in; a filled body at least
    2*PALE_W+1 pixels wide that touches a pale piece is added to it, and the pieces it touches are one.
    Dark herbs (紅參, 黨參, 丹參) are left as they are: between two of them lying close together the
    blurred edge is herb-ish too. Two parts the split above told apart (paper between them on the
    128x128 mask) are never joined here: two slices 1-2 px apart look like one filled body. The PL foreground (whether a herb is found at all) is unchanged."""
    import numpy as np
    mx = a.max(axis=2)
    up = lambda m: np.repeat(np.repeat(m, 2, 0), 2, 1)
    own = {i: fg & up(cells[i]) for i in pieces}
    pale = {i: bool(own[i].any()) and np.median(mx[own[i]]) >= PALE_DARK for i in pieces}
    if not any(i not in small and (pale[i] or np.median(mx[own[i]]) >= PALE_DARK - PALE_TIP)
               for i in pieces if own[i].any()):
        return                                            # dark herbs only: nothing to do
    H = fg | ((mx - a.min(axis=2)) >= PALE_C)
    F = _fill(~_grow(~_grow(H, 1), 1))                    # close 1 px, fill the middle
    F = _grow(~_grow(~F, PALE_W), PALE_W) & F             # opening: thin bands go
    if not F.any():
        return
    BL = _labels(F)
    BL2 = None
    for b in [int(x) for x in np.unique(BL[BL >= 0])]:
        bm = BL == b
        touch = [i for i in pieces if (own[i] & bm).any()]
        if not touch or all(i in small for i in touch):
            continue
        big = [i for i in touch if i not in small]
        if len(big) >= 2 and _ellipse_fill(bm) < PALE_ELL and PALE_WARM2:
            # v3.7.18: the outline is broken into many bits (#170628) so the filled body is ragged; look at
            # the same place once more with the slice's warm pale colour too (red - blue >= PALE_WARM2)
            if BL2 is None:
                H2 = H | ((a[:, :, 0] - a[:, :, 2]) >= PALE_WARM2)
                F2 = _fill(~_grow(~_grow(H2, 1), 1))
                BL2 = _labels(_grow(~_grow(~F2, PALE_W), PALE_W) & F2)
            ids2, n2 = np.unique(BL2[bm & (BL2 >= 0)], return_counts=True)
            if len(ids2):
                bm2 = BL2 == ids2[np.argmax(n2)]
                touch2 = [i for i in pieces if (own[i] & bm2).any()]
                if set(touch) <= set(touch2) and _ellipse_fill(bm2) >= PALE_ELL:
                    bm, touch = bm2, touch2
                    big = [i for i in touch if i not in small]
        if not all(pale[i] for i in touch) and np.median(mx[bm]) < PALE_BODY:
            continue          # v3.7.17: a dark piece only with a pale body (a 西洋參 slice's dark tip, #162111)
        if len(big) >= 2 and _ellipse_fill(bm) < PALE_ELL:
            continue          # v3.7.17: two herbs side by side (#160933), not one slice: leave them
        sib = [split_from[i] for i in big if i in split_from]
        if len(sib) != len(set(sib)) and _ellipse_fill(bm) < PALE_ELL_SPLIT:
            continue          # two of them were told apart just now (paper between them, v3.7.4): leave all,
                              # unless the body is clearly one slice (v3.7.17: #173421, 0.97)
        b64 = bm.reshape(64, 2, 64, 2).any(axis=(1, 3))
        if len(touch) == 1 and (b64 & ~cells[touch[0]]).sum() < PALE_ADD * pieces[touch[0]]:
            continue          # only its blurred rim: the piece is whole already (no change for ordinary photos)
        keep = min(touch, key=lambda i: (-pieces[i], first[i]))
        for i in touch:
            if i != keep:
                cells[keep] |= cells.pop(i)
                first[keep] = min(first[keep], first.pop(i))
                own[keep] |= own.pop(i)
                del pieces[i]
                lab[lab == i] = keep
        lab[b64 & (lab == -1)] = keep
        cells[keep] |= b64
        pieces[keep] = int(cells[keep].sum())


def _ellipse_fill(m):
    """pixels of m / area of the ellipse with m's second moments: 1 for a filled ellipse; measured 0.97-0.99
    for one 西洋參 slice, 0.86-0.90 for two slices side by side (#160933 and the 650 photos), 黨參 0.55-0.77"""
    import numpy as np
    ys, xs = np.nonzero(m)
    if len(xs) < 3:
        return 1.0
    c = np.cov(np.vstack([xs, ys]).astype(float))
    d = np.linalg.det(c)
    return float(len(xs) / (4 * np.pi * np.sqrt(d))) if d > 1e-9 else 1.0


HAND_ON = True        # v3.7.20: take the hand out of the view before looking for herbs (影片辨識)
HAND_T_SEED = 0.5     # skin.score above this: surely a hand ...
HAND_SEED_MIN = 150   # ... in a region of at least this many pixels that comes in from the edge of the view
                      # (or 4 times as big anywhere: a palm filling the view)
HAND_MIN_Y = 50       # a hand pixel is at least this bright (mean of R, G, B; light-corrected) ...
HAND_SEED_Y = 70      # ... and a hand region on average this bright (measured: hands 83 and up; 紅參 /
                      # its shadow mistaken for skin in the 650 photos: 26-36)
HAND_T_GROW = -1.0    # then grown through not-paper pixels with a score above this ...
HAND_GROW = 8         # ... at most this many pixels
HAND_RIM = 2          # and its blurred rim
HAND_YEL = 25         # v3.7.26: the hand grows only into pixels at most this much yellower ((G-B)-(R-G)) than its
                      # median: a pale 西洋參 slice on the palm (yellow +30, palm -15) scores like skin and the
                      # hand grew over all of it but the rim
HAND_DARK = 0.62      # v3.7.22: a pixel whose brightest channel is below this share of the hand's (median) is
                      # not hand: a dark 紅參 on the palm has skin-like colours (score up to 2.4) and the hand
                      # grew into it, leaving 2-3 bits of the herb (palm 133-183, 紅參 70-85, creases 110-130)
HAND_REST = 0.0       # a piece left next to the hand (within HAND_NEAR) whose mean score is above this is
HAND_NEAR = 3         # a bit of the hand (a finger edge), not a herb
HAND_THIN = 2         # v3.7.22: a piece next to the hand that is gone after HAND_THIN px of erosion except
HAND_THIN_MIN = 12    # fewer than this many pixels is a crease or the gap between fingers, not a herb
HAND_SHADE_RING = 0.9 # v3.7.22: a piece with at least this share of its 2-px rim on the hand ...
HAND_SHADE_DG = 0.01  # ... the hand's colour (chromaticity g within this, r within HAND_SHADE_DR) ...
HAND_SHADE_DR = (-0.03, 0.05)
HAND_SHADE_SC = -2.0  # ... and a mean score above this is the hand in its own shadow (between the fingers,
                      # the dark side of a finger), not a herb. Measured on the 200 photos of only a hand:
                      # these pieces have r +0.02 (-0.02..+0.08), g 0.00 (-0.02..+0.01) from the hand
HAND_THIN_SC = -2.5   # v3.7.23: ... and only if it is not clearly a herb (mean score above this): a 黨參 stick
                      # or a 丹參 root held in the fingers is thin too (黨參: -6.4; creases: -1.9 .. -0.7)
HAND_JOIN = True      # v3.7.23: pieces left in a hand photo that touch each other are one herb
HAND_EDGE_RING = 0.95 # v3.7.24: at the view's edge (where the hand comes in) a piece with this share of its rim
HAND_EDGE_DR = (-0.04, 0.10)   # on the hand and a shadowed-skin colour (redder and a little less green than
HAND_EDGE_DG = (-0.04, 0.012)  # the lit hand) is a finger in shadow (photos of only a hand: dr +0.04..+0.09,
                               # dg -0.036..-0.004); in the 680 photos of a held herb it never took the herb
HAND_COL = (0.015, -0.03, 0.06)  # v3.7.24: |dg|, dr range of "the hand's own colour": a thin piece of that colour
                                 # is the gap between two fingers and is not kept even when nothing else is left
HAND_TRIM = 0.1       # v3.7.27: a piece at least this share (and HAND_TRIM_MIN px) clearly yellower than the hand,
HAND_TRIM_MIN = 20    # the rest (bigger than the yellow part) the hand's colour, is cut back to its yellow part
HAND_TRIM_DG = 0.01   # ... yellower = chromaticity g this much above the hand's
HAND_THIN_KEEP = -1.5 # ... but when nothing else is left, the least skin-like of them stays if its mean score is
                      # below this and it is not at the view's edge (a small bud the hand cut thin)
PAPER_RGB = (200, 200, 200)


def hand_mask(a):
    """v3.7.20: True where the prepared, light-corrected 128x128 view shows a hand (all False: no hand).
    Measured on the user's photos (display box): 600+ herb photos without a hand: no herb lost and no
    piece count changed; 200 photos of only a hand: 131 have nothing left (the rest: small bits, which
    the model learns as 其他)."""
    import numpy as np
    from . import skin
    np_ = skin.not_paper(a)
    sc = skin.score(a)
    lum = a.astype(np.int16).sum(axis=2) // 3
    seed = np_ & (sc > HAND_T_SEED) & (lum >= HAND_MIN_Y)   # skin is never that dark (紅參 in shade is)
    if seed.sum() < HAND_SEED_MIN:
        return np.zeros(a.shape[:2], bool)
    seed = ~_grow(~_grow(seed, 1), 1) & np_
    if HAND_DARK and seed.any():      # v3.7.22: nothing much darker than this hand (紅參 on the palm scores like skin)
        mx = a.max(axis=2)
        lit = mx >= HAND_DARK * float(np.median(mx[seed]))
        np_ = np_ & lit
        seed &= lit
    lab = _labels(seed)
    ids, n = np.unique(lab[lab >= 0], return_counts=True)
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])).tolist())
    keep = [i for i, k in zip(ids.tolist(), n.tolist())
            if k >= HAND_SEED_MIN and (i in edge or k >= 4 * HAND_SEED_MIN) and lum[lab == i].mean() >= HAND_SEED_Y]
    h = np.isin(lab, keep)
    if not h.any():
        return h
    ok = np_ & (sc > HAND_T_GROW)
    if HAND_YEL is not None:          # v3.7.26: the hand does not grow into what is much yellower than itself
        a16 = a.astype(np.int16)
        yel = (a16[..., 1] - a16[..., 2]) - (a16[..., 0] - a16[..., 1])
        yok = yel <= float(np.median(yel[h])) + HAND_YEL
        ok &= yok
    for _ in range(HAND_GROW):
        h2 = h | (_grow(h, 1) & ok)
        if (h2 == h).all():
            break
        h = h2
    if HAND_RIM:
        h |= _grow(h, HAND_RIM) & np_ & (sc > HAND_T_GROW - 1.5) & (yok if HAND_YEL is not None else True)
    return h


def _at_edge(b, n=128):
    return b[0] <= 0 or b[1] <= 0 or b[2] >= n - 1 or b[3] >= n - 1


def drop_hand_bits(a, hand, sh):
    """v3.7.20: pieces left right next to the hand that look like skin (a finger's edge) are not herbs.
    Changes sh (shape_info) in place; the hand's 64x64 cells get lab -3 (piece_crop paints them)."""
    import numpy as np
    from . import skin
    if sh.get("lab") is not None:
        h64 = hand.reshape(64, 2, 64, 2).any(axis=(1, 3))
        sh["lab"][h64 & (sh["lab"] == -1)] = -3
    if not sh.get("parts"):
        return
    a16 = a.astype(np.int16)
    mx = a16.max(axis=2)
    fg = ((mx - a16.min(axis=2)) >= FG_C_TH) | (mx < FG_D_TH)
    sc = skin.score(a)
    near = _grow(hand, HAND_NEAR)
    if HAND_SHADE_RING:
        s3 = a.astype(np.float32).sum(axis=2) + 3
        cr, cg = (a[..., 0] + 1) / s3, (a[..., 1] + 1) / s3
        hr, hg = float(np.median(cr[hand])), float(np.median(cg[hand]))
    keep, thin = [], []
    if HAND_TRIM and HAND_SHADE_RING:
        for p in sh["parts"]:
            _trim_to_yellow(sh, p, hand, cg - hg > HAND_TRIM_DG, cr, cg, hr, hg)
    for p in sh["parts"]:
        m = np.repeat(np.repeat(sh["cells"][p["id"]], 2, 0), 2, 1) & fg & ~hand
        if m.any() and (m & near).any() and float(sc[m].mean()) > HAND_REST:
            continue
        handcol = False
        if HAND_SHADE_RING:
            mc = np.repeat(np.repeat(sh["cells"][p["id"]], 2, 0), 2, 1) & ~hand
            ring = _grow(mc, 2) & ~mc
            if mc.any() and ring.any():
                on = float((ring & hand).sum()) / float(ring.sum())
                dr = float(np.median(cr[mc])) - hr
                dg = float(np.median(cg[mc])) - hg
                s_ = float(sc[mc].mean())
                if on >= HAND_SHADE_RING and abs(dg) <= HAND_SHADE_DG and \
                        HAND_SHADE_DR[0] <= dr <= HAND_SHADE_DR[1] and s_ > HAND_SHADE_SC:
                    continue                              # v3.7.23: the hand in its own shadow
                if HAND_EDGE_RING and _at_edge(p["box"]) and on >= HAND_EDGE_RING and \
                        HAND_EDGE_DR[0] <= dr <= HAND_EDGE_DR[1] and HAND_EDGE_DG[0] <= dg <= HAND_EDGE_DG[1] \
                        and s_ > HAND_SHADE_SC:
                    continue                              # v3.7.24: a finger in shadow where the hand comes in
                handcol = abs(dg) <= HAND_COL[0] and HAND_COL[1] <= dr <= HAND_COL[2]
        if HAND_THIN and m.any() and ((m & near).any() or _at_edge(p["box"])) and float(sc[m].mean()) > HAND_THIN_SC:
            # v3.7.22: a thin dark line in the hand (a crease, the gap between two fingers, a finger's shadow
            # at the edge of the view). The view's edge counts as outside, so a strip along it is thin too.
            mc = np.repeat(np.repeat(sh["cells"][p["id"]], 2, 0), 2, 1) & ~hand
            mc[:HAND_THIN], mc[-HAND_THIN:], mc[:, :HAND_THIN], mc[:, -HAND_THIN:] = False, False, False, False
            if int((~_grow(~mc, HAND_THIN)).sum()) < HAND_THIN_MIN:
                thin.append((float(sc[m].mean()), _at_edge(p["box"]) or handcol, p))
                continue
        keep.append(p)
    herbish = [t for t in thin if t[0] < HAND_THIN_KEEP and not t[1]]
    if not keep and herbish:         # a held herb that the hand cut thin (a small bud): the least skin-like stays
        keep = [min(herbish, key=lambda t: t[0])[2]]
    if HAND_JOIN and len(keep) > 1:
        keep = _join_touching(sh, keep)
    sh["parts"], sh["boxes"], sh["pieces"] = keep, [p["box"] for p in keep], len(keep)


def _trim_to_yellow(sh, p, hand, yellow, cr, cg, hr, hg):
    """v3.7.27: a pale-yellow herb held in the fingers (a 黨參 stick) and the fingers in shadow above it
    made one piece, and the box took in the fingers. When a piece is part clearly yellower than the
    hand (chromaticity g more than HAND_TRIM_DG above it: 黨參 +0.016, fingers -0.004) and the rest is
    the hand's own colour (HAND_COL) and touches the hand, the
    piece is cut back to its yellow part (+3 px); the cut cells become hand (lab -3). Pieces with no
    yellow part (紅參, 丹參, roses) or whose other part is not skin-coloured (a 月季花's red body next
    to its yellow-green sepals) are left as they are."""
    import numpy as np
    cells = sh["cells"][p["id"]]
    m = np.repeat(np.repeat(cells, 2, 0), 2, 1) & ~hand
    n = int(m.sum())
    y = m & yellow
    y = _grow(~_grow(~y, 1), 1) & m                   # opened: lone yellowish pixels on the fingers go
    yl = _labels(y)
    ids, cnt = np.unique(yl[yl >= 0], return_counts=True)
    y = np.isin(yl, ids[cnt >= HAND_TRIM_MIN])
    if n == 0 or int(y.sum()) < max(HAND_TRIM_MIN, HAND_TRIM * n):
        return
    k = _grow(y, 3) & m
    r = m & ~k
    if int(r.sum()) < int(k.sum()) or not (_grow(r, 2) & hand).any():
        return                                        # the rest must be bigger than the herb: whole fingers,
                                                      # not the herb's own shaded side
    dr = float(np.median(cr[r])) - hr
    dg = float(np.median(cg[r])) - hg
    if not (abs(dg) <= HAND_COL[0] and HAND_COL[1] <= dr <= HAND_COL[2]):
        return                                        # 紅參 next to the fingers: dr +0.06..+0.12
    k64 = k.reshape(64, 2, 64, 2).any(axis=(1, 3)) & cells
    if not k64.any():
        return
    cut = cells & ~k64
    sh["cells"][p["id"]] = k64
    if sh.get("lab") is not None:
        sh["lab"][cut & (sh["lab"] == p["id"])] = -3
    ys, xs = np.nonzero(k64)
    p["n"] = int(k64.sum())
    p["box"] = (2 * int(xs.min()), 2 * int(ys.min()), 2 * int(xs.max()) + 1, 2 * int(ys.max()) + 1)
    p["fill"] = p["n"] / float((xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1))


def _join_touching(sh, parts):
    """v3.7.23 (a herb held in the hand only): pieces whose 64x64 cells touch are one herb - a 月季花 bud
    whose green sepals and red body were told apart was boxed twice. Herbs held in the hand are one."""
    import numpy as np
    parts = [dict(p) for p in parts]
    cells = sh["cells"]
    joined = True
    while joined:
        joined = False
        for i in range(len(parts)):
            gi = _grow(cells[parts[i]["id"]], 1)
            for j in range(i + 1, len(parts)):
                if (gi & cells[parts[j]["id"]]).any():
                    a, b = parts[i], parts[j]
                    m = cells[a["id"]] | cells[b["id"]]
                    cells[a["id"]] = m
                    if sh.get("lab") is not None:
                        sh["lab"][cells[b["id"]] & (sh["lab"] == b["id"])] = a["id"]
                    del cells[b["id"]]
                    ys, xs = np.nonzero(m)
                    a["n"] = int(m.sum())
                    a["box"] = (2 * int(xs.min()), 2 * int(ys.min()), 2 * int(xs.max()) + 1, 2 * int(ys.max()) + 1)
                    a["fill"] = a["n"] / float((xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1))
                    a["elong"] = max(a["elong"], b["elong"])
                    del parts[j]
                    joined = True
                    break
            if joined:
                break
    parts.sort(key=lambda p: -p["n"])
    return parts


def _nested(masks):
    """True when the centre of one part's box lies inside another part's box (64x64 cells). Herbs lying
    side by side never do that; one herb whose core falls apart (a 西洋參 slice with a broken ring, a
    紅參 with a pale band) does, so such a split is not made (v3.7.4)."""
    import numpy as np
    boxes = []
    for m in masks:
        ys, xs = np.nonzero(m)
        boxes.append((xs.min(), ys.min(), xs.max(), ys.max()))
    for i, a in enumerate(boxes):
        cx, cy = (a[0] + a[2]) / 2.0, (a[1] + a[3]) / 2.0
        for j, b in enumerate(boxes):
            if i != j and b[0] <= cx <= b[2] and b[1] <= cy <= b[3]:
                return True
    return False


def _span(v, th):
    lo = next((i for i, n in enumerate(v) if n >= th), None)
    if lo is None:
        return None
    hi = len(v) - 1 - next(i for i, n in enumerate(reversed(v)) if n >= th)
    return lo, hi


def find_bbox(rows, cols, count=None, min_line=MIN_LINE, min_area=MIN_AREA):
    """(x0, y0, x1, y1) inclusive in 128x128 image coordinates, or None."""
    if count is None:
        count = sum(rows)
    if count < min_area:
        return None
    ys, xs = _span(rows, min_line), _span(cols, min_line)
    if ys is None or xs is None:
        return None
    return xs[0], ys[0], xs[1], ys[1]


def to_screen(box, src_rect, dst_rect):
    """Map a 128x128 box to the screen.
    src_rect: (x, y, w, h) of the camera crop that became the 128x128 image,
              in camera pixels.
    dst_rect: (x, y, w, h) where that same crop is drawn on the screen.
    Returns (x0, y0, x1, y1) in screen pixels."""
    if box is None:
        return None
    del src_rect  # the 128x128 image covers exactly the crop drawn at dst_rect
    dx, dy, dw, dh = dst_rect
    fx, fy = dw / N, dh / N
    x0, y0, x1, y1 = box
    return (int(dx + x0 * fx), int(dy + y0 * fy),
            int(dx + (x1 + 1) * fx) - 1, int(dy + (y1 + 1) * fy) - 1)


GREEN = (40, 200, 80)
YELLOW = (240, 200, 40)
GREY = (160, 160, 160)


def style(conf, hi=0.70, lo=0.40):
    """Colour and label prefix for a confidence 0..1."""
    if conf >= hi:
        return GREEN, ""
    if conf >= lo:
        return YELLOW, "不確定："
    return GREY, "不確定："


class BoxSmoother:
    """Average the last n boxes so the video box does not jitter."""

    def __init__(self, n=3):
        self.hist = deque(maxlen=n)

    def push(self, box):
        if box is None:
            self.hist.clear()
            return None
        self.hist.append(box)
        k = len(self.hist)
        return tuple(int(round(sum(b[i] for b in self.hist) / k)) for i in range(4))


def draw(draw_ctx, rect, colour, label=None, font=None, width=3, blink_on=True):
    """Draw the box (and a label above it) with a PIL ImageDraw."""
    if rect is None or not blink_on:
        return
    x0, y0, x1, y1 = rect
    for i in range(width):
        draw_ctx.rectangle((x0 - i, y0 - i, x1 + i, y1 + i), outline=colour)
    if label:
        tb = draw_ctx.textbbox((0, 0), label, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        ty = y0 - th - 8 if y0 - th - 8 >= 0 else y1 + 4
        draw_ctx.rectangle((x0 - width + 1, ty, x0 + tw + 8, ty + th + 6), fill=colour)
        draw_ctx.text((x0 + 4, ty + 2 - tb[1]), label, fill=(0, 0, 0), font=font)
