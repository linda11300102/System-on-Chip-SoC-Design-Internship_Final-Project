"""v3.7.4: two herbs whose nearest edges are only 1-2 pixels apart (in the 128x128 view) are two pieces,
a small bit next to a herb (a tip, a sepal) stays part of that herb, and the feature cache of the old
piece finding is not reused.

    EGO_FAKE=1 python3 -m pytest -q tests/test_v374.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ego import bbox, model  # noqa: E402

PAPER = (200, 200, 200)
HERB = (95, 78, 58)            # brown, darker than the paper -> foreground


def view(rects):
    """a prepared 128x128 view: paper with dark rectangles (x0, y0, x1, y1), inclusive"""
    a = np.zeros((128, 128, 3), np.uint8)
    a[:] = PAPER
    for x0, y0, x1, y1 in rects:
        a[y0:y1 + 1, x0:x1 + 1] = HERB
    return a


def grid_pieces(a):
    """how many pieces the 64x64 grid alone sees (the rule up to v3.7.3)"""
    fg = ((a.max(2).astype(int) - a.min(2)) >= bbox.FG_C_TH) | (a.max(2) < bbox.FG_D_TH)
    g = fg.reshape(64, 2, 64, 2).any(axis=(1, 3))
    lab = bbox._labels(g)
    ids, n = np.unique(lab[lab >= 0], return_counts=True)
    return int((n >= bbox.MIN_PIECE).sum())


def test_two_sticks_two_pixels_apart_are_two_pieces():
    for gap in (1, 2):
        a = view([(30, 30, 100, 40), (30, 41 + gap, 100, 51 + gap)])
        assert grid_pieces(a) == 1                      # what v3.7.3 counted
        sh = bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)
        assert sh["pieces"] == 2, (gap, sh["boxes"])
        top, low = sorted(sh["boxes"], key=lambda b: b[1])
        assert top[1] <= 30 and top[3] <= 41 and low[1] >= 40 and low[3] >= 51 + gap, sh["boxes"]


def test_two_buds_under_one_wide_grey_shadow_stay_one_piece():
    """buds whose grey rims / shadows overlap into one wide grey area stay one piece: only the pale rim
    next to the open paper (SPLIT_RIM) is left out when telling pieces apart, and here the grey between
    the buds is surrounded by them. Leave a gap (README)."""
    a = np.zeros((128, 128, 3), np.uint8)
    a[:] = PAPER
    yy, xx = np.mgrid[0:128, 0:128]
    for cx in (50, 72):
        a[(((xx - cx) / 13.0) ** 2 + ((yy - 64) / 12.0) ** 2) <= 1] = (140, 138, 136)   # grey rim + shadow
    for cx in (50, 72):
        a[(((xx - cx) / 9.0) ** 2 + ((yy - 62) / 9.0) ** 2) <= 1] = (120, 40, 70)       # the bud: colourful
    sh = bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)
    assert sh["pieces"] == 1, sh["boxes"]


def test_two_sticks_joined_only_by_a_thin_grey_rim_are_two_pieces():
    """v3.7.10: like the user's 黨參 photo: two sticks apart, only their pale blurred rims touch"""
    a = view([(30, 30, 100, 40), (30, 47, 100, 57)])
    a[41:47, 30:101] = PAPER
    a[41:47, 95:101] = (150, 146, 140)              # the rims of the two right ends run into each other
    assert grid_pieces(a) == 1
    sh = bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)
    assert sh["pieces"] == 2, sh["boxes"]


def test_user_photos_v3710():
    """the user's own photos (2026-12-01): 2 黨參 apart (v3.7.9: 1 piece); 2 紅參 with a paler band in one
    of them (#180, #154; v3.7.8: 3 pieces, one 紅參 cut in two)"""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    for name, want in (("v3710_dangshen_2.jpg", 2), ("v3710_redginseng_2_paleband.jpg", 2),
                       ("v3710_redginseng_2_paleband_b.jpg", 2)):
        img = model.load_image(os.path.join(here, name))
        an = model.analyze(model.prepare(model.light_fix(img)[0]))
        assert an["shape"]["pieces"] == want, (name, an["shape"]["boxes"])


def test_herb_with_a_paler_band_is_one_piece():
    """like 紅參 #180 on the board (v3.7.8 made it two overlapping pieces): a dark cap, a paler band
    (foreground, but neither colourful nor darker than 96), then the dark body"""
    a = view([(30, 40, 60, 48), (30, 52, 62, 75)])
    a[49:52, 30:61] = (150, 146, 140)
    assert grid_pieces(a) == 1
    sh = bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)
    assert sh["pieces"] == 1, sh["boxes"]


def test_pale_bud_with_coloured_bits_is_not_cut_up():
    """a pale 月季花 bud: only small parts are colourful (core < CORE_MIN) -> it stays one piece"""
    a = np.zeros((128, 128, 3), np.uint8)
    a[:] = PAPER
    yy, xx = np.mgrid[0:128, 0:128]
    a[(((xx - 64) / 16.0) ** 2 + ((yy - 64) / 12.0) ** 2) <= 1] = (150, 135, 140)       # pale body
    a[56:62, 52:60] = (170, 90, 130)                                                    # pink tip
    a[66:72, 68:76] = (110, 130, 60)                                                    # green sepal
    sh = bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)
    assert sh["pieces"] == 1, sh["boxes"]


def test_herb_whose_core_falls_apart_inside_itself_is_not_cut():
    """like the user's 紅參 (#154) and a 西洋參 slice: one herb whose dark / colourful core falls apart
    around a paler band; one part lies inside the other part's box -> still one piece"""
    a = np.zeros((128, 128, 3), np.uint8)
    a[:] = PAPER
    a[40:60, 43:73] = (150, 146, 140)              # pale band (foreground, not core)
    a[40:71, 30:43] = HERB                         # L-shaped dark part: vertical bar
    a[60:71, 30:73] = HERB                         # ... and horizontal bar
    a[42:58, 46:71] = HERB                         # second dark part, in the corner of the L
    assert grid_pieces(a) == 1
    sh = bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)
    assert sh["pieces"] == 1, sh["boxes"]


def test_far_apart_and_touching_are_unchanged():
    sh = bbox.shape_info(view([(10, 10, 50, 20), (10, 60, 50, 70)]), bbox.FG_C_TH, bbox.FG_D_TH)
    assert sh["pieces"] == 2
    sh = bbox.shape_info(view([(10, 10, 50, 20), (10, 21, 50, 31)]), bbox.FG_C_TH, bbox.FG_D_TH)
    assert sh["pieces"] == 1                            # really touching: still one piece (README)


def test_small_bit_next_to_a_herb_stays_part_of_it():
    a = view([(20, 60, 90, 70), (92, 61, 97, 66)])     # a stick and a small tip 1 pixel away
    sh = bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)
    assert sh["pieces"] == 1, sh["boxes"]
    assert sh["boxes"][0][2] >= 97                      # the box still covers the tip


def test_single_piece_gives_the_same_numbers_as_the_grid():
    """a herb that is on its own: box, size, elong and fill are counted on the 64x64 grid as before"""
    a = view([(20, 30, 80, 44)])
    sh = bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)
    p = sh["parts"][0]
    assert sh["pieces"] == 1 and p["box"] == (20, 30, 81, 45) and p["n"] == 31 * 8
    assert abs(p["fill"] - 1.0) < 1e-9


def test_user_photo_three_sticks():
    """like the user's photo: two sticks above each other whose left ends almost touch, one more below"""
    im = Image.new("RGB", (320, 240), (236, 242, 236))
    d = ImageDraw.Draw(im)
    d.polygon([(148, 66), (240, 64), (242, 70), (152, 76)], fill=(92, 80, 55))        # top stick
    d.polygon([(156, 79), (246, 88), (244, 96), (158, 87)], fill=(98, 84, 52))       # second, left end 3 px below
    d.polygon([(150, 186), (246, 148), (250, 156), (154, 192)], fill=(95, 82, 54))    # third, far away
    fixed, _ = model.light_fix(im)
    an = model.analyze(model.prepare(fixed))
    assert an["shape"]["pieces"] == 3, an["shape"]["boxes"]


def test_piece_crop_paints_the_close_neighbour():
    """a piece's crop does not carry the herb 2 pixels away (it is painted paper colour)"""
    im = Image.new("RGB", (320, 240), PAPER)
    d = ImageDraw.Draw(im)
    d.rectangle((130, 80, 200, 92), fill=HERB)
    d.rectangle((130, 96, 200, 108), fill=HERB)                  # 3 px of 320 = about 2 px of 128
    fixed, _ = model.light_fix(im)
    an = model.analyze(model.prepare(fixed))
    parts = an["shape"]["parts"]
    assert len(parts) == 2, an["shape"]["boxes"]
    for pt in parts:
        c = np.asarray(model.piece_crop(fixed, an, pt), np.int16)
        dark = (c.max(2) < 160).mean()
        assert dark < 0.30, dark                                 # one bar of the two, not both


def test_old_feature_cache_is_rebuilt(tmp_path, monkeypatch):
    path = tmp_path / "a.jpg"
    im = Image.new("RGB", (320, 240), PAPER)
    ImageDraw.Draw(im).rectangle((140, 100, 180, 140), fill=HERB)
    im.save(path)
    key = "%s|%d" % (path, int(os.path.getmtime(path)))
    cache = tmp_path / "feature_cache.npz"
    bogus = np.full((2, model.N_FEAT), 7.0, np.float32)
    np.savez(cache, ver=model.FEAT_VER, keys=np.array([key]), lens=np.array([2]), feats=bogus)   # no "seg": v3.7.3
    monkeypatch.setattr(model, "CACHE_FILE", str(cache))
    X, Xf, keep = model.build_features([("紅參", str(path))])
    assert len(X) == 1 and not np.allclose(X[0], 7.0)
    z = np.load(cache)
    assert int(z["seg"]) == model.SEG_VER
    X2, _, _ = model.build_features([("紅參", str(path))])     # now the cache is used
    assert np.array_equal(X, X2)
