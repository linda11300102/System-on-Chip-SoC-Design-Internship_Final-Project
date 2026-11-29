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


def shape_info(rgb, c_th=C_TH_DEFAULT, d_th=D_TH_DEFAULT):
    """Pieces and shape of the herb(s) in a prepared 128x128 image (same foreground rule as the PL).
    Returns {"pieces": n, "elong": e, "fill": f, "boxes": [...], "parts": [...], "lab": 64x64}:
      pieces  number of separate pieces (touching / overlapping pieces count as one)
      elong   area-weighted sqrt(major / minor axis variance): 1 = round, 4 = a long stick
      fill    area-weighted piece area / its own box area: low for a diagonal stick
      parts   one dict per piece, biggest first: id, n (cells), box (128x128 coords), elong, fill
      lab     64x64 component labels (-1 = paper) used to mask the other pieces
    Computed on a 64x64 grid (2x2 'any'), about 10 ms on the Zynq ARM."""
    import numpy as np
    a = rgb.astype(np.int16)
    fg = ((a.max(axis=2) - a.min(axis=2)) >= c_th) | (a.max(axis=2) < d_th)
    g = fg.reshape(64, 2, 64, 2).any(axis=(1, 3))
    lab = _labels(g)
    ids, sizes = np.unique(lab[lab >= 0], return_counts=True)
    if len(ids) == 0:
        return {"pieces": 0, "elong": 1.0, "fill": 0.0, "boxes": [], "parts": [], "lab": lab}
    keep = [(i, n) for i, n in zip(ids, sizes) if n >= MIN_PIECE and n >= MIN_PIECE_FRAC * sizes.max()]
    keep.sort(key=lambda t: -t[1])
    tot = float(sum(n for _, n in keep)) or 1.0
    el = fi = 0.0
    parts = []
    for i, n in keep:
        ys, xs = np.nonzero(lab == i)
        cov = np.cov(np.stack([xs, ys]).astype(np.float64)) if n > 2 else np.eye(2)
        ev = np.sort(np.linalg.eigvalsh(cov))
        e = min(float(np.sqrt((ev[1] + 0.25) / (ev[0] + 0.25))), 8.0)
        bw, bh = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
        f = n / float(bw * bh)
        el += e * n / tot
        fi += f * n / tot
        box = (2 * int(xs.min()), 2 * int(ys.min()), 2 * int(xs.max()) + 1, 2 * int(ys.max()) + 1)
        parts.append({"id": int(i), "n": int(n), "box": box, "elong": e, "fill": f})
    return {"pieces": len(parts), "elong": el, "fill": fi, "boxes": [p["box"] for p in parts],
            "parts": parts, "lab": lab}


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
