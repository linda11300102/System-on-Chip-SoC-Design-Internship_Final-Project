# -*- coding: utf-8 -*-
"""
Herb classifier: hand-crafted colour + texture features and a softmax
(multinomial logistic regression) classifier, numpy only.

Feature vector (FEAT_VER 4, 236 + 2 values) - the 236 computed by the PL IP flower_feat
when /dev/flower_feat exists, otherwise by the bit-exact numpy model ego/feat.py:
  HSV 3-D colour histogram   18 H x 3 S x 3 V  = 162
  RGB mean / std                               =   6
  uniform LBP histogram (64x64 grey)           =  59
  gradient orientation histogram (|gx|+|gy|)   =   9

FEAT_VER 3: two PL passes. Pass 1 on the centre square finds the herb's bounding box;
pass 2 computes the 236 features on a square around the herb only (resized to 128x128),
so a small herb on a big white sheet is not drowned out by the paper.
FEAT_VER 5: every separate piece is cut out on its own (the other pieces painted over
with paper colour) and gets its own 238 values, both for training and for recognition,
so one photo with several different herbs gives one box + name per piece.
FEAT_VER 4: + 2 shape values from the pass-1 foreground mask (bbox.shape_info):
log(elongation) and fill ratio, so a long stick (黨參) and a flat slice (西洋參) of the
same colour can be told apart. The same mask also gives the number of pieces.
FEAT_VER 6 (v3.6, measured on the 650 real training photos, tests/TEST_REPORT.md):
  * light correction: the white paper in every picture is brought to the same grey (200)
    channel by channel BEFORE anything else (finding the herb, the PL features), so morning /
    afternoon / lamp light no longer decides the class. Done on the ARM before the picture goes
    to the PL, so the PL IP is unchanged.
  * training also learns each photo 0.8x and 1.3x as bright (clipped like a real camera).
  * a herb photo in which no herb is found is NOT learnt as "the whole view" any more (that
    taught 月季花 = empty paper in afternoon light); only 其他 learns whole views.
  * bbox.MIN_AREA 328 -> 48: small rose buds were "no herb" in 64-84 % of their photos; a
    "herb" made only of crumbs (no piece >= MIN_PIECE) is no herb either.
  * a "piece" running across the whole view (lamp stripes, the desk edge) is not a herb.
FEAT_VER 7 (v3.7): finding the herb also counts "clearly darker than the paper" (D_TH 96 -> 160 on
  the light-corrected picture, written to the PL's FG_CFG register; the PL IP is unchanged).
  Pale rose buds were not found at all. The 236 PL features are the same; the box / crop changes,
  so models must be retrained.
v3.7.4 (same FEAT_VER 7, models keep working): two herbs 1-2 pixels apart in the 128x128 view were one
  piece (the pieces were joined on the 64x64 grid). bbox.shape_info now also checks the full mask
  (SPLIT_FRAC); on the 650 photos 17 photos get the herbs they really have, the other 633 give exactly
  the same 238 values as before. SEG_VER makes the feature cache rebuild once.
v3.7.14 (SEG_VER 3, same FEAT_VER 7): in an over-bright picture a pale 西洋參 slice / rose bud fell
  apart into 2-4 pieces; parts with the herb's own pale colour between them stay one piece
  (bbox._join_coloured). The 600 herb photos of the 650 at their own brightness: no change.
v3.7.15 (SEG_VER 4): a 西洋參 slice under the display box's lamp is a thin outline round a near-white
  middle; the outline (colour >= 14) is filled in and the whole slice is one piece (bbox._pale_bodies).
v3.7.16 (SEG_VER 5): when nothing is found, analyze looks once more with warm pale pixels too
  (red - blue >= bbox.WARM_C; the paper never has them): a slice whose outline is too pale even for
  the foreground is found (3 photos of 西洋參 in the display box). What was found before is unchanged.
v3.7.17 (SEG_VER 6): the pale-body rule (v3.7.15) joins two or more pieces only when the joined body is
  ellipse-like (bbox._ellipse_fill >= PALE_ELL: one slice 0.97-0.99, two side by side 0.86-0.90), and
  a dark tip of a slice gets its pale body when the body itself is bright (PALE_BODY).
v3.7.18 (SEG_VER 7): when such a body is ragged (the outline broken into many bits), it is tried once
  more with warm pale pixels too (red - blue >= PALE_WARM2); taken only if it is then ellipse-like.
"""
import json
import os
import threading
import time

import numpy as np
from PIL import Image

from . import system

FEAT_VER = 7
N_FEAT = 238
SEG_VER = 14        # v3.7.4: how pieces are told apart (bbox.shape_info); the feature cache is rebuilt when it changes
                    # 3 = v3.7.14: parts of one pale herb (coloured gap between them) are not split
                    # 4 = v3.7.15: a pale slice's outline is filled in: the whole slice is one piece
                    # 5 = v3.7.16: nothing found -> a second look with warm pale pixels (analyze)
                    # 6 = v3.7.17: pale bodies: two slices side by side stay two, a slice's dark tip gets its body
                    # 7 = v3.7.18: a ragged pale body gets a second try with warm pale pixels
                    # 8 = v3.7.20: the hand is taken out (bbox.hand_mask), a held herb learns only itself
                    # 9 = v3.7.22: the hand does not take dark herbs (紅參 on the palm); creases are not herbs
                    # 10 = v3.7.23: the hand in its own shadow is not a herb; a thin held herb stays; the held
                    #      herb is the piece least like skin in total
                    # 11 = v3.7.24: shadowed fingers at the view's edge and gaps between fingers are the hand
                    # 12 = v3.7.25: a thin grey strip along the view's edge is a shadow
                    # 13 = v3.7.26: the hand does not grow into a much yellower herb (pale 西洋參 on the palm)
                    # 14 = v3.7.27: a pale-yellow herb joined to shadowed fingers is cut back to itself
HERB_SC_CAP = 6.0                           # v3.7.23: _herb_in_hand
MAX_PARTS = 8                               # pieces recognised per photo
CROP_MARGIN = 0.15                          # paper kept around the herb, each side
SIZE = 128
EDGE_STRIP_C = 12                           # v3.7.25: a thin strip along the view's edge with colour <= this is a shadow
EDGE_STRIP_THIN = 2                         #          thin = gone after this many px of erosion (the edge is outside)
EDGE_STRIP_LEN = 30                         #          and at least this long (shadows: 36-52 px)
SPAN = 120                                  # a piece this wide / tall (of 128) is not a herb
CACHE_FILE = os.path.join(system.DIRS["models"], "feature_cache.npz")
LIGHT_TARGET = 200.0                        # paper grey after the light correction
PAPER_SAT = 0.15                            # v3.7.20: paper is greyish: (max - min) / max below this ...
PAPER_MIN = 0.05                            # ... and at least this part of the view, else the older rule
AUG_BRIGHT = (0.8, 1.3)                     # training: each photo also this much darker / brighter
OTHER_LABEL = "其他"                         # the only class that learns whole views (no herb)
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
SD_IMAGES = os.path.join(os.environ.get("EGO_SD", "/boot/sd"), "herb_images")


# ------------------------------------------------------------------ features (FEAT_VER 2, bit-exact with the PL IP)
from . import feat as _feat                # noqa: E402
from . import fpga as _fpga                # noqa: E402

LBP_TABLE, LBP_BINS = _feat.LBP_TABLE, 59
_HW = None
USE_HW = True                              # switched by the "FPGA 加速" app / config


def hw():
    global _HW
    if _HW is None:
        _HW = _fpga.FlowerFeat()
    return _HW


def hw_ready():
    """the PL is used only when it finds the herb with the same rule as the numpy model (v3.7: FG_CFG
    written and read back); otherwise everything runs on the ARM, never a mix of the two rules"""
    if not (USE_HW and hw().available):
        return False
    from . import bbox as _bbox
    return hw().ensure_fg(_bbox.FG_CFG)


CENTER = 0.85     # the recognizer only looks at this centre square (side = CENTER x the short side);
                  # v3.6.2: the web page and the touch screen draw it on the live camera view


def prepare(img):
    """centre-crop to 85 % and resize to SIZE x SIZE RGB"""
    img = img.convert("RGB")
    w, h = img.size
    s = int(min(w, h) * CENTER)
    l, t = (w - s) // 2, (h - s) // 2
    return img.crop((l, t, l + s, t + s)).resize((SIZE, SIZE), Image.BILINEAR)


def prepare_rect(size):
    """(left, top, side) of the centre square prepare() takes from an image of this size"""
    w, h = size
    s = int(min(w, h) * CENTER)
    return (w - s) // 2, (h - s) // 2, s


def light_gains(img):
    """(gain per channel, paper colour): the paper is the brighter 60 % of the centre view"""
    a = np.asarray(prepare(img), np.float32).reshape(-1, 3)
    mx = a.max(1)
    bright = mx >= np.percentile(mx, 40)
    grey = bright & ((mx - a.min(1)) < PAPER_SAT * np.maximum(mx, 1.0))
    if grey.sum() >= PAPER_MIN * len(a):
        # v3.7.20: only the greyish bright pixels: a palm filling half the view is bright too, and taking
        # it for paper made the whole picture (and the hand) brown. Ordinary photos: unchanged (< 0.4 %)
        return np.clip(LIGHT_TARGET / np.maximum(np.median(a[grey], axis=0), 1.0), 0.4, 3.0), np.median(a[grey], axis=0)
    paper = np.median(a[bright], axis=0)
    if paper.max() - paper.min() > 0.5 * max(float(paper.max()), 1.0):   # really saturated (a hand, a cloth
        # covers most of the view), not lamp-tinted paper -> brightness only
        paper = np.full(3, paper.mean(), np.float32)
    return np.clip(LIGHT_TARGET / np.maximum(paper, 1.0), 0.4, 3.0), paper


def light_fix(img):
    """(corrected picture, info): every channel scaled so the paper becomes LIGHT_TARGET grey"""
    img = img.convert("RGB")
    g, paper = light_gains(img)
    lut = []
    for k in g:
        lut += [min(255, int(i * k)) for i in range(256)]
    info = {"paper": [int(round(float(x))) for x in paper], "gain": [round(float(x), 3) for x in g],
            "over": bool(paper.max() >= 250), "dark": bool(paper.max() < 60)}
    return img.point(lut), info


def brighter(img, f):
    """the photo f times as bright, clipped at 255 like a camera (training augmentation)"""
    return img.convert("RGB").point([min(255, int(i * f)) for i in range(256)] * 3)


def analyze(img):
    """prepared 128x128 image -> counts + projections + bounding box (PL when available)"""
    from . import bbox as _bbox
    a = np.asarray(img, dtype=np.uint8)
    a0, hand = a, None
    if _bbox.HAND_ON:                                 # v3.7.20: the hand is painted paper first
        h = _bbox.hand_mask(a)
        if h.any():
            hand = h
            a = a.copy()
            a[h] = _bbox.PAPER_RGB
    out = None
    if hw_ready():
        try:
            out = hw().analyze(a)
            out["hw"] = True
        except OSError:
            out = None
    if out is None:
        out = {"counts": _feat.counts(a), "rows": None, "hw": False, "total_us": None}
    if out.get("rows") is None:                       # v2 driver or no PL: same rule in numpy
        out["rows"], out["cols"], out["fg_count"] = _bbox.projections_sw(a, _bbox.FG_C_TH, _bbox.FG_D_TH)
    out["bbox"] = _bbox.find_bbox(out["rows"], out["cols"], out["fg_count"])
    out["shape"] = _bbox.shape_info(a, _bbox.FG_C_TH, _bbox.FG_D_TH) if out["bbox"] is not None else \
        {"pieces": 0, "elong": 1.0, "fill": 0.0, "boxes": [], "parts": [], "lab": None}
    _herbs_left(out, a)
    if out["bbox"] is None and _bbox.WARM_C:
        # v3.7.16: nothing found. Under the display box's lamp a pale 西洋參 slice can be only a thin
        # yellowish outline that is too pale for the foreground rule (colour >= 40 or darker than 160).
        # Look once more with warm pale pixels too (red - blue >= WARM_C): the paper (also the box's
        # bluish paper) never has them. The PL rule and everything found by it stay as they are.
        r2, c2, n2 = _bbox.projections_warm(a, _bbox.FG_C_TH, _bbox.FG_D_TH)
        b2 = _bbox.find_bbox(r2, c2, n2)
        if b2 is not None:
            sh2 = _bbox.shape_info(a, _bbox.FG_C_TH, _bbox.FG_D_TH, warm=_bbox.WARM_C)
            sh2["parts"] = [p for p in sh2["parts"] if p["n"] >= _bbox.WARM_MIN]   # a whole slice, not a sliver
            sh2["boxes"], sh2["pieces"] = [p["box"] for p in sh2["parts"]], len(sh2["parts"])
            second = {"bbox": b2, "shape": sh2}
            _herbs_left(second, a)
            if second["bbox"] is not None:          # the box of the herbs that are left
                bx = sh2["boxes"]
                second["bbox"] = (min(b[0] for b in bx), min(b[1] for b in bx), max(b[2] for b in bx), max(b[3] for b in bx))
            if second["bbox"] is not None:
                out.update(second)
                out["rows"], out["cols"], out["fg_count"] = r2, c2, n2
                out["warm"] = True
    if hand is not None:
        out["hand"] = hand
        _bbox.drop_hand_bits(a0, hand, out["shape"])
        sh = out["shape"]
        if not sh["parts"]:
            out["bbox"] = None
        elif out["bbox"] is not None:
            bx = sh["boxes"]
            out["bbox"] = (min(b[0] for b in bx), min(b[1] for b in bx), max(b[2] for b in bx), max(b[3] for b in bx))
    return out


def _grey_edge_strip(a, sh, p):
    """v3.7.25: a thin grey strip along the edge of the view is a shadow on the paper (the box's edge,
    a hand just outside the view), not a herb: 4 px tall, colour 6-7 (the herbs: 20 and up)"""
    from . import bbox as _bbox
    if a is None or sh.get("cells") is None or not _bbox._at_edge(p["box"]):
        return False
    b = p["box"]
    if max(b[2] - b[0], b[3] - b[1]) + 1 < EDGE_STRIP_LEN:
        return False                              # a bud just inside the edge is short (8-25 px), a shadow long
    m = np.repeat(np.repeat(sh["cells"][p["id"]], 2, 0), 2, 1)
    if not m.any():
        return False
    t = EDGE_STRIP_THIN
    mm = m.copy()
    mm[:t], mm[-t:], mm[:, :t], mm[:, -t:] = False, False, False, False
    if int((~_bbox._grow(~mm, t)).sum()) >= _bbox.HAND_THIN_MIN:
        return False
    px = a[m].astype(np.int16)
    return float(np.median(px.max(axis=1) - px.min(axis=1))) <= EDGE_STRIP_C


def _herbs_left(out, a=None):
    """drop crumbs and view-wide stripes from out["shape"]; out["bbox"] = None when no herb is left
    v3.7.25: and thin grey strips along the view's edge (a shadow), when the view `a` is given"""
    sh = out["shape"]
    if out["bbox"] is not None and not sh["parts"]:
        out["bbox"] = None                        # v3.6: only crumbs (pieces < MIN_PIECE) = no herb
    if sh["parts"]:
        span = [p for p in sh["parts"] if p["box"][2] - p["box"][0] + 1 >= SPAN or p["box"][3] - p["box"][1] + 1 >= SPAN
                or (EDGE_STRIP_C and _grey_edge_strip(a, sh, p))]
        if span:                                  # v3.6: across the whole view = stripes / desk edge, not a herb
            sh["parts"] = [p for p in sh["parts"] if p not in span]
            sh["boxes"], sh["pieces"] = [p["box"] for p in sh["parts"]], len(sh["parts"])
            out["dropped"] = len(span)
            if not sh["parts"]:
                out["bbox"] = None
            else:                                 # the herbs that are left
                bx = [p["box"] for p in sh["parts"]]
                out["bbox"] = (min(b[0] for b in bx), min(b[1] for b in bx), max(b[2] for b in bx), max(b[3] for b in bx))


def shape_vec(an):
    sh = an.get("shape") or {"pieces": 0, "elong": 1.0, "fill": 0.0}
    if not sh["pieces"]:
        return np.zeros(2, np.float32)
    return np.array([np.log(sh["elong"]), sh["fill"]], np.float32)


def counts(img, use_hw=None):
    """raw 236 counters of a prepared 128x128 image; PL when available"""
    a = np.asarray(img, dtype=np.uint8)
    if (hw_ready() if use_hw is None else use_hw):
        try:
            return hw().counts(a)
        except OSError:
            pass
    return _feat.counts(a)


def herb_crop(img, an=None):
    """(128x128 square around the herb, pass-1 analysis); the square is None if no herb"""
    img = img.convert("RGB")
    if an is None:
        an = analyze(prepare(img))
    if an["bbox"] is None:
        return None, an
    W, H = img.size
    l, t, sd = prepare_rect(img.size)
    f = sd / float(SIZE)
    x0, y0, x1, y1 = an["bbox"]
    X0, Y0, X1, Y1 = l + x0 * f, t + y0 * f, l + (x1 + 1) * f, t + (y1 + 1) * f
    side = max(X1 - X0, Y1 - Y0) * (1 + 2 * CROP_MARGIN)
    side = min(max(side, sd * 0.25), min(W, H))  # tiny herb: keep a quarter of the view
    cx = min(max((X0 + X1) / 2, side / 2), W - side / 2)
    cy = min(max((Y0 + Y1) / 2, side / 2), H - side / 2)
    box = (int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2))
    return img.crop(box).resize((SIZE, SIZE), Image.BILINEAR), an


def _square(img, box128):
    """image-pixel square (x0, y0, x1, y1) around a 128x128-coordinate box, with margin"""
    W, H = img.size
    l, t, sd = prepare_rect(img.size)
    f = sd / float(SIZE)
    x0, y0, x1, y1 = box128
    X0, Y0, X1, Y1 = l + x0 * f, t + y0 * f, l + (x1 + 1) * f, t + (y1 + 1) * f
    side = max(X1 - X0, Y1 - Y0) * (1 + 2 * CROP_MARGIN)
    side = min(max(side, sd * 0.25), min(W, H))
    cx = min(max((X0 + X1) / 2, side / 2), W - side / 2)
    cy = min(max((Y0 + Y1) / 2, side / 2), H - side / 2)
    return int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2)


def piece_crop(img, an, part):
    """128x128 square around one piece; the other pieces inside it are painted paper colour"""
    img = img.convert("RGB")
    bx0, by0, bx1, by1 = _square(img, part["box"])
    C = np.asarray(img.crop((bx0, by0, bx1, by1)).resize((SIZE, SIZE), Image.BILINEAR)).copy()
    lab = an["shape"].get("lab")
    if lab is not None and (an["shape"]["pieces"] > 1 or an.get("hand") is not None):
        l, t, sd = prepare_rect(img.size)
        f = sd / float(SIZE)
        u = (np.arange(SIZE) + 0.5) * (bx1 - bx0) / SIZE + bx0           # image x of each column
        v = (np.arange(SIZE) + 0.5) * (by1 - by0) / SIZE + by0
        gx = np.floor((u - l) / f / 2).astype(int)                       # 64x64 grid cell
        gy = np.floor((v - t) / f / 2).astype(int)
        ok = (gx[None, :] >= 0) & (gx[None, :] < 64) & (gy[:, None] >= 0) & (gy[:, None] < 64)
        iy, ix = np.clip(gy, 0, 63)[:, None], np.clip(gx, 0, 63)[None, :]
        L = np.where(ok, lab[iy, ix], -1)
        other = ((L >= 0) & (L != part["id"])) | (L == -3)                # v3.7.20: -3 = the hand
        mine = an["shape"].get("cells", {}).get(part["id"])
        if mine is not None:                     # v3.7.4: a cell shared with another piece, not this one's
            other |= (L == -2) & ~np.where(ok, mine[iy, ix], False)
        if other.any():
            paper = C[L == -1]
            C[other] = np.median(paper, axis=0) if len(paper) else 255
    return Image.fromarray(C)


def part_vec(crop, part, use_hw=None):
    base = _feat.normalize(counts(crop, use_hw))
    return np.concatenate([base, [np.log(part["elong"]), part["fill"]]]).astype(np.float32)


def image_vectors(img, use_hw=None, info=None):
    """(vectors, flipped vectors): one 238-value vector per piece (biggest first, at most
    MAX_PARTS), or one whole-view vector if no herb is found (e.g. empty paper).
    info (a dict, v3.7.20): gets "hand" (a hand was taken out) and "best" (index of the piece that
    looks least like skin: the herb in the hand)"""
    img = light_fix(img)[0]
    an = analyze(prepare(img))
    parts = an["shape"]["parts"][:MAX_PARTS]
    if info is not None:
        info["hand"] = an.get("hand") is not None
        info["best"] = _herb_in_hand(prepare(img), an, parts) if info["hand"] and parts else None
    if not parts:
        pr = prepare(img)
        z = np.zeros(2, np.float32)
        return ([np.concatenate([_feat.normalize(counts(pr, use_hw)), z])],
                [np.concatenate([_feat.normalize(counts(pr.transpose(Image.FLIP_LEFT_RIGHT), use_hw)), z])])
    out, outf = [], []
    for part in parts:
        c = piece_crop(img, an, part)
        out.append(part_vec(c, part, use_hw))
        outf.append(part_vec(c.transpose(Image.FLIP_LEFT_RIGHT), part, use_hw))   # shape is mirror-proof
    return out, outf


def _herb_in_hand(view, an, parts):
    """v3.7.20: of the pieces left after the hand is taken out, the one most like a herb.
    v3.7.23: how unlike skin, summed over the piece (skin score below 0, each pixel counted up to
    HERB_SC_CAP), halved for a piece the hand closes in on all sides (HAND_SHADE_RING of its rim on the
    hand) - before, the biggest piece with a slightly-not-skin colour won, which was often the dark side
    of a finger next to a held 黨參 stick (stick: score -6, finger: -1)"""
    from . import bbox as _bbox, skin
    a = np.asarray(view, dtype=np.uint8)
    hand = an["hand"]
    w = np.clip(-skin.score(a), 0, HERB_SC_CAP) * (skin.not_paper(a) & ~hand)
    best, top = 0, -1.0
    for i, p in enumerate(parts):
        m = np.repeat(np.repeat(an["shape"]["cells"][p["id"]], 2, 0), 2, 1) & ~hand
        v = float(w[m].sum())
        ring = _bbox._grow(m, 2) & ~m
        if ring.any() and (ring & hand).sum() >= _bbox.HAND_SHADE_RING * ring.sum():
            v *= 0.5
        if v > top:
            best, top = i, v
    return best


def features(img, use_hw=None):
    """238 values of the biggest piece (or of the whole view)"""
    return image_vectors(img, use_hw)[0][0]


def load_image(path):
    im = Image.open(path)
    if im.format == "JPEG":
        im.draft("RGB", (256, 256))
    return im.convert("RGB")


def find_herbs(path):
    """v3.7.2: where the recognizer finds herbs in a saved photo, in that photo's own pixels
    (the same steps as recognition: 320x240 draft, light correction, centre square, PL pass 1).
    -> {w, h, area: [left, top, w, h], found, boxes: [[x0, y0, x1, y1], ...] biggest first, hw}"""
    with Image.open(path) as im:
        W, H = im.size
    img = load_image(path)
    fixed, _ = light_fix(img)
    an = analyze(prepare(fixed))
    w, h = img.size
    kx, ky = W / float(w), H / float(h)
    l, t, s = prepare_rect(img.size)
    f = s / float(SIZE)
    parts = an["shape"]["parts"] if an["bbox"] is not None else []
    box = lambda b: [int(round((l + b[0] * f) * kx)), int(round((t + b[1] * f) * ky)),
                     int(round((l + (b[2] + 1) * f) * kx)), int(round((t + (b[3] + 1) * f) * ky))]
    return {"w": W, "h": H, "area": [int(round(l * kx)), int(round(t * ky)), int(round(s * kx)), int(round(s * ky))],
            "found": bool(parts), "boxes": [box(p["box"]) for p in parts], "hw": bool(an.get("hw"))}


# ------------------------------------------------------------------ softmax classifier
def train_softmax(X, y, n_cls, iters=400, lr=0.5, l2=1e-3):
    n, d = X.shape
    W = np.zeros((d, n_cls), np.float32)
    b = np.zeros(n_cls, np.float32)
    Y = np.eye(n_cls, dtype=np.float32)[y]
    cw = n / (n_cls * np.maximum(np.bincount(y, minlength=n_cls), 1))   # class balance
    sw = cw[y][:, None].astype(np.float32)
    for _ in range(iters):
        z = X @ W + b
        z -= z.max(1, keepdims=True)
        p = np.exp(z)
        p /= p.sum(1, keepdims=True)
        gz = (p - Y) * sw / n
        W -= lr * (X.T @ gz + l2 * W)
        b -= lr * gz.sum(0)
    return W, b


def softmax(z):
    z = z - z.max(-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(-1, keepdims=True)


# ------------------------------------------------------------------ dataset
SOURCES = {"web": "網路", "photo": "照片", "video": "影片"}
_LOCK = threading.Lock()          # one feature-cache writer at a time


def source_of(fn):
    if fn.startswith(("sd_", "up_")):            # SD card / uploaded from the PC
        return "web"
    if fn.startswith("vid_"):
        return "video"
    return "photo"


def dataset_files(sources=None):
    """[(label, path)] for every class folder with images, filtered by source"""
    out = []
    for label, sub in system.CLASS_DIRS.items():
        d = os.path.join(system.DIRS["dataset"], sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if fn.lower().endswith(IMG_EXT) and (sources is None or source_of(fn) in sources):
                out.append((label, os.path.join(d, fn)))
    return out


def dataset_counts():
    """{label: {source: n}}"""
    out = {lab: {s: 0 for s in SOURCES} for lab in system.CLASS_DIRS}
    for lab, path in dataset_files():
        out[lab][source_of(os.path.basename(path))] += 1
    return out


def import_from_sd(src=SD_IMAGES, progress=None):
    """copy SD images into the dataset as JPEG (max 640 px). returns (new, total)"""
    jobs = []
    for label, sub in system.CLASS_DIRS.items():
        d = os.path.join(src, sub)
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                if fn.lower().endswith(IMG_EXT):
                    jobs.append((sub, os.path.join(d, fn)))
    # names already used anywhere (any class, disabled, recycle bin): an SD photo that was
    # imported before and then moved, disabled or deleted is not imported again
    used = set()
    for top in (system.DIRS["dataset"], system.trash_path(system.DIRS["dataset"])):
        for dp, _, fns in os.walk(top):
            used.update(fn.split("~")[0] + (os.path.splitext(fn)[1] if "~" in fn else "") for fn in fns)
    n = 0
    for i, (sub, path) in enumerate(jobs):
        dst_dir = os.path.join(system.DIRS["dataset"], sub)
        system.makedirs(dst_dir)
        stem = os.path.splitext(os.path.basename(path))[0]
        old_name = "sd_" + stem + ".jpg"                      # v3.2 and before
        new_name = "sd_%s_%s.jpg" % (sub, stem)               # v3.3: class in the name, unique
        dst = os.path.join(dst_dir, new_name)
        if old_name not in used and new_name not in used and not os.path.exists(dst):
            used.add(new_name)
            try:
                im = Image.open(path).convert("RGB")
                im.thumbnail((640, 640))
                im.save(dst, "JPEG", quality=88)
                system.own(dst)
                n += 1
            except Exception:
                pass
        if progress:
            progress(i + 1, len(jobs))
    system.notify()
    return n, len(jobs)


def build_features(files, progress=None, with_aug=False):
    """X, Xf (flipped), keep: one row per piece; keep[i] = (label, path) of that row's photo.
    with_aug (v3.6): also Xa, keep_a = the same photos AUG_BRIGHT darker / brighter (no flips).
    The last value of a row is the fill ratio: 0 = no herb found, the row is the whole view."""
    with _LOCK:
        cache = {}
        if os.path.exists(CACHE_FILE):
            try:
                z = np.load(CACHE_FILE, allow_pickle=False)
                if int(z["ver"]) == FEAT_VER and "seg" in z.files and int(z["seg"]) == SEG_VER:
                    rows = np.split(z["feats"], np.cumsum(z["lens"])[:-1])
                    for k, f in zip(z["keys"], rows):
                        cache[str(k)] = f
            except Exception:
                cache = {}
        X, Xf, keep, Xa, keep_a = [], [], [], [], []
        added = False
        for i, (label, path) in enumerate(files):
            try:
                key = "%s|%d" % (path, int(os.path.getmtime(path)))
            except OSError:
                continue
            rows = cache.get(key)
            img = None
            if rows is None:
                try:
                    img = load_image(path)
                    info = {}
                    v, vf = image_vectors(img, info=info)
                    if info.get("best") is not None and label != OTHER_LABEL:
                        b = info["best"]                     # v3.7.20: a herb in a hand: only the herb is
                        v, vf = [v[b]], [vf[b]]              # learnt, not the bits of the hand left over
                    rows = np.stack(v + vf)                  # first half: pieces, second: flipped
                    cache[key] = rows
                    added = True
                except Exception:
                    rows = None
            if rows is not None:
                k = len(rows) // 2
                for j in range(k):
                    X.append(rows[j])
                    Xf.append(rows[k + j])
                    keep.append((label, path))
                if with_aug:
                    akey = key + "|aug"
                    arows = cache.get(akey)
                    if arows is None:
                        try:
                            img = load_image(path) if img is None else img
                            arows = []
                            for f in AUG_BRIGHT:
                                info = {}
                                va = image_vectors(brighter(img, f), info=info)[0]
                                if info.get("best") is not None and label != OTHER_LABEL:
                                    va = [va[info["best"]]]
                                arows += va
                            arows = np.stack(arows)
                            cache[akey] = arows
                            added = True
                        except Exception:
                            arows = None
                    if arows is not None:
                        for r in arows:
                            Xa.append(r)
                            keep_a.append((label, path))
            if progress:
                progress(i + 1, len(files))
        if added:
            alive = {k: v for k, v in cache.items() if os.path.exists(k.split("|", 1)[0])}
            keys = list(alive)
            system.makedirs(system.DIRS["models"])
            tmp = CACHE_FILE + ".tmp.npz"
            np.savez(tmp, ver=FEAT_VER, seg=SEG_VER, keys=np.array(keys), lens=np.array([len(alive[k]) for k in keys]),
                     feats=np.concatenate([alive[k] for k in keys]))
            os.replace(tmp, CACHE_FILE)
            system.own(CACHE_FILE)
    X, Xf = np.array(X, np.float32).reshape(-1, N_FEAT), np.array(Xf, np.float32).reshape(-1, N_FEAT)
    if with_aug:
        return X, Xf, keep, np.array(Xa, np.float32).reshape(-1, N_FEAT), keep_a
    return X, Xf, keep


def herb_rows(X, keep):
    """v3.6: rows that may be learnt - a whole-view row (no herb found, fill 0) only for 其他"""
    return np.array([X[i, -1] > 0 or keep[i][0] == OTHER_LABEL for i in range(len(keep))], bool)


# ------------------------------------------------------------------ model files
def slot_label(sources):
    return "＋".join(SOURCES[s] for s in SOURCES if s in sources)


def model_path(slot):
    return os.path.join(system.DIRS["models"], slot + ".npz")


def list_models():
    """[(slot, info)] newest first"""
    d = system.DIRS["models"]
    out = []
    if os.path.isdir(d):
        for fn in os.listdir(d):
            if fn.endswith(".npz") and not fn.startswith("feature_cache") and ".tmp" not in fn:
                slot = fn[:-4]
                out.append((slot, load_info(slot) or {"label": slot, "time": ""}))
    out.sort(key=lambda x: x[1].get("time", ""), reverse=True)
    return out


def load_info(slot):
    try:
        return json.load(open(os.path.join(system.DIRS["models"], slot + ".json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None


def delete_model(slot):
    system.move_to_trash([os.path.join(system.DIRS["models"], slot + ext) for ext in (".npz", ".json")])


def save_model(slot, params, info):
    system.makedirs(system.DIRS["models"])
    tmp = model_path(slot) + ".tmp.npz"
    np.savez(tmp, ver=FEAT_VER, classes=np.array(info["classes"]), **params)
    os.replace(tmp, model_path(slot))
    system.own(model_path(slot))
    jp = os.path.join(system.DIRS["models"], slot + ".json")
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=1)
    system.own(jp)
    system.notify()


def load_params(slot):
    z = np.load(model_path(slot), allow_pickle=False)
    return {k: z[k] for k in ("W", "b", "mu", "sd")}, [str(c) for c in z["classes"]]


# v3.7.29: the acceptance rule is "every photo's own confidence >= 95%". On the user's 1605 photos (5-fold, the
# same as 重新診斷): l2 1e-3 + brightness augmentation gave 72-95% of the photos of a class >= 0.95; l2 1e-5,
# no augmentation, 2000 epochs gives 95.1-98.7% with the same or better 判對率 (98.3-100%). The display box is
# lit the same every time, so the darker / brighter copies of v3.6 only blurred 西洋參 and 黨參.
TRAIN_L2 = 1e-5
TRAIN_AUG = False


def train_momentum(A, ya, k, epochs, lr=0.3, l2=None, sw=None):
    """the trainer's own steps (TrainJob) without the history: for 重新診斷, so its numbers are the model's"""
    l2 = TRAIN_L2 if l2 is None else l2
    n = len(ya)
    Y = np.eye(k, dtype=np.float32)[ya]
    if sw is None:
        cw = n / (k * np.maximum(np.bincount(ya, minlength=k), 1))
        sw = cw[ya][:, None].astype(np.float32)
    W = np.zeros((A.shape[1], k), np.float32)
    b = np.zeros(k, np.float32)
    vW, vb = np.zeros_like(W), np.zeros_like(b)
    for _ in range(int(epochs)):
        p = softmax(A @ W + b)
        g = (p - Y) * sw / n
        vW = 0.9 * vW - lr * (A.T @ g + l2 * W)
        vb = 0.9 * vb - lr * g.sum(0)
        W += vW
        b += vb
    return W, b


# ------------------------------------------------------------------ iterative training (visible epochs)
class TrainJob:
    """
    One training run. Steps: collect files -> features -> 80/20 split ->
    gradient descent with momentum, reporting loss / train acc / val acc
    every `report` iterations -> save model (training/models/<slot>.npz/.json).
    `resume` = slot of an existing model: continue its iterations on the same dataset.
    """

    @staticmethod
    def _new_slot():
        """a model name no other model has (also disabled or in the recycle bin)"""
        md = system.DIRS["models"]
        slot = time.strftime("model_%Y%m%d_%H%M%S")
        while any(os.path.exists(os.path.join(d, slot + ".npz")) for d in
                  (md, os.path.join(md, "_disabled"), system.trash_path(md),
                   system.trash_path(os.path.join(md, "_disabled")))):
            slot = time.strftime("model_%Y%m%d_%H%M%S_") + "%04d" % (int(time.time() * 1e4) % 10000)
        return slot

    def __init__(self, sources, classes, epochs, slot=None, resume=None, lr=0.3, l2=None, report=10):
        self.sources = [s for s in SOURCES if s in sources]
        self.classes_req = [c for c in system.CLASS_DIRS if c in classes]
        self.epochs, self.lr, self.l2, self.report = int(epochs), lr, (TRAIN_L2 if l2 is None else l2), report
        self.resume = resume
        self.slot = slot or resume or self._new_slot()
        self.stage, self.i, self.n = "準備", 0, 1
        self.hist = []                       # (iter, loss, train_acc, val_acc)
        self.stop = False
        self.info = None

    def _prog(self, stage, i, n):
        self.stage, self.i, self.n = stage, i, n

    def run(self):
        t0 = time.time()
        prev = load_info(self.resume) if self.resume else None
        if prev:                                            # continue: same dataset as before
            self.sources = prev.get("sources", self.sources)
            self.classes_req = prev.get("classes", self.classes_req)
            self.hist = [tuple(h) for h in prev.get("history", [])]
        files = [(l, p) for l, p in dataset_files(set(self.sources)) if l in self.classes_req]
        counts = {}
        for lab, _ in files:
            counts[lab] = counts.get(lab, 0) + 1
        classes = [c for c in self.classes_req if counts.get(c, 0) >= 5]
        if prev:
            classes = prev["classes"]
        if len(classes) < 2:
            raise RuntimeError("至少要 2 個類別、每類 5 張以上（請到「資料集」分頁調整）")
        files = [(l, p) for l, p in files if l in classes]
        X, Xf, keep, Xa, keep_a = build_features(files, lambda i, n: self._prog("特徵", i, n), with_aug=True) \
            if TRAIN_AUG else build_features(files, lambda i, n: self._prog("特徵", i, n)) + (np.zeros((0, N_FEAT), np.float32), [])
        ok = herb_rows(X, keep)                            # v3.6: herb photos without a herb are not learnt
        self.no_herb = sorted({p for (l, p), g in zip(keep, ok) if not g})
        X, Xf, keep = X[ok], Xf[ok], [k for k, g in zip(keep, ok) if g]
        if not len(keep):
            raise RuntimeError("所有照片都找不到藥材，無法訓練")
        y = np.array([classes.index(l) for l, _ in keep])
        val = np.zeros(len(y), bool)                      # every 5th photo of a class -> validation
        paths = [p for _, p in keep]                       # (all pieces of that photo go with it)
        for c, lab in enumerate(classes):
            ph = sorted({p for (l, p) in keep if l == lab})
            vset = set(ph[::5])
            val |= np.array([(l == lab and p in vset) for (l, p) in keep])
        del paths
        vphotos = {p for (l, p), v in zip(keep, val) if v}
        aok = herb_rows(Xa, keep_a) if len(keep_a) else np.zeros(0, bool)
        atr = np.array([g and p not in vphotos for (l, p), g in zip(keep_a, aok)], bool)   # never a validation photo
        Xtr = np.concatenate([X[~val], Xf[~val], Xa[atr].reshape(-1, X.shape[1])])
        ytr = np.concatenate([y[~val], y[~val], np.array([classes.index(l) for (l, p), g in zip(keep_a, atr) if g], int)])
        if prev and load_params(self.resume)[0]["W"].shape[0] != X.shape[1]:
            prev, self.hist = None, []                     # older feature version: start a new model
        if prev:
            params, _ = load_params(self.resume)
            mu, sd, W, b = params["mu"], params["sd"], params["W"].copy(), params["b"].copy()
        else:
            mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-3      # floor: a value never seen in training must not explode
            W = np.zeros((X.shape[1], len(classes)), np.float32)
            b = np.zeros(len(classes), np.float32)
        A = ((Xtr - mu) / sd).astype(np.float32)
        V = ((X[val] - mu) / sd).astype(np.float32)
        yv = y[val]
        n, k = len(ytr), len(classes)
        Y = np.eye(k, dtype=np.float32)[ytr]
        cw = n / (k * np.maximum(np.bincount(ytr, minlength=k), 1))
        sw = cw[ytr][:, None].astype(np.float32)
        vW, vb = np.zeros_like(W), np.zeros_like(b)
        start = self.hist[-1][0] if self.hist else 0

        def record(itn, p):
            loss = float(-(sw[:, 0] * np.log(p[np.arange(n), ytr] + 1e-9)).sum() / sw.sum())
            tacc = float((p.argmax(1) == ytr).mean())
            vacc = float((softmax(V @ W + b).argmax(1) == yv).mean()) if len(yv) else None
            self.hist.append((itn, round(loss, 4), round(tacc, 4), None if vacc is None else round(vacc, 4)))

        if not self.hist:
            record(0, softmax(A @ W + b))
        for it in range(1, self.epochs + 1):
            if self.stop:
                break
            p = softmax(A @ W + b)
            g = (p - Y) * sw / n
            vW = 0.9 * vW - self.lr * (A.T @ g + self.l2 * W)
            vb = 0.9 * vb - self.lr * g.sum(0)
            W += vW
            b += vb
            if it % self.report == 0 or it == self.epochs:
                record(start + it, p)
            self._prog("迭代", it, self.epochs)
        pv = softmax(V @ W + b).argmax(1) if len(yv) else np.array([], int)
        per = {name: (float((pv[yv == c] == c).mean()) if (yv == c).any() else None) for c, name in enumerate(classes)}
        conf = np.zeros((k, k), int)
        for t, q in zip(yv, pv):
            conf[t, q] += 1
        last = self.hist[-1] if self.hist else (0, None, None, None)
        self.info = {
            "slot": self.slot, "label": slot_label(self.sources) + "｜" + "、".join(classes),
            "sources": self.sources, "classes": classes, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "counts": {c: counts.get(c, 0) for c in classes}, "epochs": int(last[0]),
            "loss": last[1], "train_acc": last[2], "val_acc": last[3], "per_class": per,
            "confusion": conf.tolist(), "history": self.hist[-200:], "seconds": round(time.time() - t0, 1),
            "features": int(X.shape[1]), "lr": self.lr, "l2": self.l2, "stopped": self.stop, "feat_ver": FEAT_VER,
            "no_herb": len(self.no_herb), "aug_rows": int(atr.sum()),
            "fpga": hw_ready()}
        save_model(self.slot, {"W": W, "b": b, "mu": mu, "sd": sd}, self.info)
        return self.info


# ------------------------------------------------------------------ recognizer used by the apps
class Recognizer:
    """uses the model chosen in config ('model'), else the newest one, else the colour demo"""

    def __init__(self, cfg=None):
        self.cfg = cfg if cfg is not None else {}
        self.demo = system.Recognizer()
        self.model = None
        self.key = None
        self.info = None
        self.reload()

    @property
    def name(self):
        return ("模型：" + self.info.get("label", "")) if self.model else self.demo.name

    def model_id(self):
        """v3.7.12: which model made a result: its slot (model_live = 即時學習) and when it was trained"""
        if self.model and self.key:
            return {"model_slot": self.key[0], "model_time": (self.info or {}).get("time")}
        return {"model_slot": "demo", "model_time": None}

    def active_slot(self):
        want = self.cfg.get("model", "")
        if want == "demo":
            return None
        if want and os.path.exists(model_path(want)):
            return want
        ms = list_models()
        return ms[0][0] if ms else None

    def use(self, slot):
        self.cfg["model"] = slot or "demo"
        if hasattr(self.cfg, "save"):
            self.cfg.save()
        self.reload()

    def reload(self):
        slot = self.active_slot()
        if slot is None:
            self.model, self.key, self.info = None, None, None
            return
        try:
            key = (slot, os.path.getmtime(model_path(slot)))
        except OSError:
            self.model, self.key = None, None
            return
        if key == self.key:
            return
        self.problem = None
        try:
            z = np.load(model_path(slot), allow_pickle=False)
            if int(z["ver"]) != FEAT_VER:
                self.problem = "目前的模型 %s 是舊版（第 %d 版特徵），新版辨識用不了，暫時改用示範規則；請到「模型」重新訓練" % (
                    slot, int(z["ver"]))
                raise ValueError("old feature version")
            self.model = {k: z[k] for k in ("W", "b", "mu", "sd")}
            self.model["classes"] = [str(c) for c in z["classes"]]
            self.key = key
            self.info = load_info(slot) or {"label": slot}
        except Exception:
            self.model, self.key, self.info = None, None, None

    def model_problem(self):
        """v3.6: why the chosen model is not used (old feature version), or None"""
        try:
            self.reload()
        except Exception:
            pass
        return getattr(self, "problem", None) if self.active_slot() else None

    def classes(self):
        return list(self.model["classes"]) if self.model else list(system.CLASSES)

    def predict(self, img):
        """v3: also the herb's bounding box. res['bbox'] = (x0, y0, x1, y1) in the 128x128
        image, res['crop'] = (left, top, side) of that image inside img, res['found']"""
        self.reload()
        t0 = time.time()
        crop = prepare_rect(img.size)
        raw = img
        img, light = light_fix(img)                  # v3.6: the same light correction as in training
        an = analyze(prepare(img))
        extra = {"bbox": an["bbox"], "crop": crop, "size": list(img.size), "found": an["bbox"] is not None, "hw": bool(an.get("hw")),
                 "light": light,
                 "fg_count": an.get("fg_count"), "feat_us": an.get("total_us"), "dma": an.get("mode") == "dma",
                 "pieces": an["shape"]["pieces"], "shape": {k: round(float(an["shape"][k]), 3) for k in ("elong", "fill")},
                 **self.model_id()}
        if not self.model:
            # demo rules: look only inside the box the PL found, compared with the paper
            # brightness of the whole centre square (not the desk / cable at the edges)
            img = raw                                  # the demo rules compare with the paper themselves
            l, t, sd = crop
            sq = img.crop((l, t, l + sd, t + sd)).convert("RGB").resize((64, 64))
            ref = float(np.median(np.asarray(sq, np.float32).mean(axis=2))) / 255.0
            region = img
            if an["bbox"] is not None:
                x0, y0, x1, y1 = an["bbox"]
                f = sd / 128.0
                region = img.crop((int(l + x0 * f), int(t + y0 * f), int(l + (x1 + 1) * f), int(t + (y1 + 1) * f)))
            res = self.demo.predict(region, ref=ref)
            res.update(extra)
            return res
        m = self.model
        parts = an["shape"]["parts"][:MAX_PARTS]
        t2 = time.time()
        vecs = [part_vec(piece_crop(img, an, pt), pt) for pt in parts] or \
            [np.concatenate([_feat.normalize(an["counts"]), np.zeros(2, np.float32)])]
        if parts and extra.get("feat_us") is not None:
            extra["feat_us"] += int((time.time() - t2) * 1e6)     # pass 2: one PL run per piece
        P = softmax(((np.array(vecs) - m["mu"]) / m["sd"]) @ m["W"] + m["b"])
        objects = []
        for i, p in enumerate(P):
            k = int(p.argmax())
            top = sorted(zip(m["classes"], p.tolist()), key=lambda x: -x[1])[:3]
            objects.append({"label": m["classes"][k], "conf": float(p[k]),
                            "box": parts[i]["box"] if parts else an["bbox"],
                            "top": [[c, round(v, 3)] for c, v in top]})
        main = objects[0]                                          # the biggest piece
        if an.get("hand") is not None and parts:
            # v3.7.20: a hand was taken out; bits of it the model calls 其他 are not herbs. The result is
            # the piece least like skin (a held herb is often smaller than what is left of the fingers)
            keep = [i for i, o in enumerate(objects) if o["label"] != OTHER_LABEL]
            if keep:
                b = _herb_in_hand(prepare(img), an, [parts[i] for i in keep])
                main = objects[keep[b]]                            # the piece least like skin
                objects = [main] + [objects[i] for i in keep if objects[i] is not main]
            if HAND_ONE_HERB:
                # v3.7.30: a hand holds one herb at a time. What is left besides the piece least like skin
                # is the hand (a finger in shadow, the gap between fingers): in video those were boxed as
                # 紅參 / 月季花 100% and saved as 「共 2 個」
                objects = [main]
                if main.get("box") is not None:
                    extra["bbox"] = tuple(main["box"])   # the board's own screen draws res["bbox"] (all pieces before)
            extra["hand"] = True
        summary = {}
        for o in objects:
            summary[o["label"]] = summary.get(o["label"], 0) + 1
        f = vecs[0]
        return {"label": main["label"], "conf": main["conf"], "ms": int((time.time() - t0) * 1000),
                "feat": {"R": round(float(f[162]), 3), "G": round(float(f[163]), 3), "B": round(float(f[164]), 3)},
                "hw": bool(an.get("hw")), "top": main["top"], "model": self.name,
                "objects": objects if parts else [], "summary": summary if parts else {}, **extra}


# ------------------------------------------------------------------ background trainer shared by the apps
EPOCH_CHOICES = [100, 300, 600, 1000, 2000]
HAND_ONE_HERB = True    # v3.7.30: with a hand in view the result is the one held herb only (Recognizer.predict)


class Trainer:
    def __init__(self, recognizer, cfg):
        self.rec, self.cfg = recognizer, cfg
        self.busy = None          # "import" | "train"
        self.job = None
        self.prog = (None, 0, 0)
        self.msg = ""
        self.last = None
        self.pending = None

    # dataset selection (saved in config.json)
    def sources(self):
        return [s for s in self.cfg.get("train_sources", list(SOURCES)) if s in SOURCES] or list(SOURCES)

    def classes(self):
        return [c for c in self.cfg.get("train_classes", list(system.CLASS_DIRS)) if c in system.CLASS_DIRS]

    def epochs(self):
        return int(self.cfg.get("epochs", 300))

    def _thread(self, kind, fn):
        self.busy = kind

        def run():
            try:
                fn()
            except Exception as e:
                self.msg = "錯誤：%s" % e
            self.busy, self.job = None, None
            if self.pending:
                args, self.pending = self.pending, None
                self.train(**args)
        threading.Thread(target=run, daemon=True).start()

    def train(self, slot=None, resume=None, epochs=None, activate=True):
        if self.busy:
            self.pending = {"slot": slot, "resume": resume, "epochs": epochs, "activate": activate}
            return False
        job = TrainJob(self.sources(), self.classes(), epochs or self.epochs(), slot=slot, resume=resume)
        self.job = job

        def fn():
            info = job.run()
            self.last = info
            va = info["val_acc"]
            self.msg = "%s：迭代 %d　驗證準確率 %s" % ("已停止" if info["stopped"] else "訓練完成", info["epochs"],
                                               "--" if va is None else "%d%%" % round(va * 100))
            if activate:
                self.rec.use(info["slot"])
            self.rec.reload()
        self._thread("train", fn)
        return True

    def stop(self):
        if self.job:
            self.job.stop = True

    @property
    def progress(self):
        if self.job:
            return self.job.stage, self.job.i, self.job.n
        return self.prog

    def import_sd(self):
        if self.busy:
            return False

        def fn():
            n, total = import_from_sd(progress=lambda i, t: setattr(self, "prog", ("匯入", i, t)))
            self.msg = "匯入完成：新增 %d 張（SD 卡共 %d 張）" % (n, total)
        self.prog = ("匯入", 0, 1)
        self._thread("import", fn)
        return True
