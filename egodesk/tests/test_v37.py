"""v3.7: pale herbs (rose buds) are found; the PL uses the same rule as numpy (FG_CFG written and
read back, otherwise everything runs on the ARM).

    EGO_FAKE=1 python3 -m pytest -q tests/test_v37.py
"""
import os
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ego import bbox, fpga, model  # noqa: E402


def pale_bud(x=165, y=115, w=26, h=18):
    """like the user's 月季花 photos: light paper, a small bud that is neither colourful nor dark"""
    rng = np.random.default_rng(3)
    im = Image.new("RGB", (320, 240), (214, 219, 210))
    d = ImageDraw.Draw(im)
    d.ellipse((x, y, x + w, y + h), fill=(150, 132, 140))          # chroma 18, brightness 150
    d.ellipse((x - 6, y + 4, x + 4, y + 10), fill=(140, 150, 120))  # a greenish sepal
    a = np.asarray(im, np.float32) + rng.normal(0, 2.5, (240, 320, 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def test_pale_bud_found_now_and_not_with_the_old_rule():
    fixed, _ = model.light_fix(pale_bud())
    p = model.prepare(fixed)
    a = np.asarray(p, np.uint8)
    old_rows, old_cols, old_n = bbox.projections_sw(a, 40, 96)
    old = bbox.find_bbox(old_rows, old_cols, old_n)
    old_parts = bbox.shape_info(a, 40, 96)["parts"]
    assert old is None or not old_parts                  # the v3.6 rule: 找不到藥材
    an = model.analyze(p)
    assert an["bbox"] is not None and an["shape"]["pieces"] == 1, an["bbox"]
    x0, y0, x1, y1 = an["bbox"]
    assert 40 <= x0 and x1 <= 90 and 30 <= y0 and y1 <= 80, an["bbox"]      # around the bud, not the whole view


def test_empty_paper_and_vignetting_still_no_herb():
    for light in (1.0, 0.75, 1.2):
        im = Image.new("RGB", (320, 240), (214, 219, 210))
        a = np.asarray(im, np.float32) * light
        yy, xx = np.mgrid[0:240, 0:320]
        r = np.hypot((xx - 160) / 160.0, (yy - 120) / 120.0)
        a = a * (1 - 0.25 * np.clip(r - 0.4, 0, None))[..., None]           # darker corners like the C310
        an = model.analyze(model.prepare(model.light_fix(Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)))[0]))
        assert an["bbox"] is None, (light, an["bbox"])


def test_constants():
    assert (bbox.FG_C_TH, bbox.FG_D_TH, bbox.FG_CFG) == (40, 160, 0xA028)
    assert model.FEAT_VER == 7
    # the ioctl numbers of ego_ioctl.h
    assert fpga.IOC_GET_INFO == 0x80344601 and fpga.IOC_SET_FG == 0x40044603


class FakeIoctl:
    """the driver's FF_IOC_GET_INFO / FF_IOC_SET_FG on a fake register"""
    def __init__(self, reg=0x6028, accept=True):
        self.reg, self.accept, self.sets = reg, accept, 0

    def __call__(self, fd, req, arg=0):
        if req == fpga.IOC_GET_INFO:
            info = [0] * 13
            info[fpga.INFO_FG_CFG] = self.reg
            arg[:] = struct.pack("<13I", *info)
            return 0
        if req == fpga.IOC_SET_FG:
            self.sets += 1
            if self.accept:
                self.reg = struct.unpack("<I", arg)[0] & 0xFFFF
            return 0
        raise OSError(25, "ENOTTY")


def _ff(monkeypatch, fake):
    import fcntl
    monkeypatch.setattr(fcntl, "ioctl", fake)
    ff = fpga.FlowerFeat.__new__(fpga.FlowerFeat)
    ff.fd, ff.error = 99, None
    return ff


def test_fg_cfg_written_and_checked(monkeypatch):
    fake = FakeIoctl(0x6028)                   # PL just programmed: reset value
    ff = _ff(monkeypatch, fake)
    assert ff.ensure_fg(0xA028) and fake.reg == 0xA028 and fake.sets == 1
    assert ff.ensure_fg(0xA028) and fake.sets == 1          # remembered: no ioctl per picture


def test_fg_cfg_not_accepted_means_no_pl(monkeypatch):
    fake = FakeIoctl(0x6028, accept=False)     # e.g. an old driver without FF_IOC_SET_FG
    ff = _ff(monkeypatch, fake)
    assert not ff.ensure_fg(0xA028) and "FG_CFG" in ff.error
    monkeypatch.setattr(model, "_HW", ff)
    monkeypatch.setattr(model, "USE_HW", True)
    monkeypatch.setattr(fpga.FlowerFeat, "available", property(lambda s: True))
    assert model.hw_ready() is False                         # the herb is then found on the ARM, same rule
