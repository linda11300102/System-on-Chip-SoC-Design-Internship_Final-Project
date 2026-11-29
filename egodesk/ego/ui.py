# -*- coding: utf-8 -*-
"""Fonts, theme, widgets and icons."""
import glob
import os

from PIL import Image, ImageDraw, ImageFont

from . import system

# ------------------------------------------------------------------ fonts
FONT_DIRS = ["/usr/share/fonts", "/usr/local/share/fonts"]
CJK_KEYS = ["wqy", "cwtex", "cwming", "cwkai", "cwyen", "cwheib", "cwfs", "ukai", "uming",
            "CJK", "DroidSansFallback", "bkai", "bsmi", "TW-", "Huninn", "LXGW", "hanazono"]
NICE = [  # (substring of file name, display name)
    ("wqy-microhei", "文泉驛微米黑"), ("wqy-zenhei", "文泉驛正黑"),
    ("cwming", "cwTeX 明體"), ("cwkai", "cwTeX 楷書"), ("cwyen", "cwTeX 圓體"),
    ("cwheib", "cwTeX 粗黑體"), ("cwfs", "cwTeX 仿宋"),
    ("ukai", "文鼎 PL 中楷"), ("uming", "文鼎 PL 明體"),
    ("NotoSansCJK-Bold", "思源黑體 粗"), ("NotoSansCJK", "思源黑體"),
    ("NotoSerifCJK-Bold", "思源宋體 粗"), ("NotoSerifCJK", "思源宋體"),
    ("DroidSansFallback", "Droid 備援黑體"), ("bkai", "文鼎 PL 新中楷"), ("bsmi", "文鼎 PL 細上海宋"),
]
SAMPLE = "中藥材辨識 紅參 丹參"
PREFERRED = ["文泉驛微米黑", "思源黑體", "文泉驛正黑", "cwTeX 圓體", "cwTeX 明體"]


def _nice_name(path):
    base = os.path.basename(path)
    for key, name in NICE:
        if key.lower() in base.lower():
            return name
    return os.path.splitext(base)[0]


def _ttc_index(path):
    """pick the Traditional Chinese face of a .ttc collection if there is one"""
    if not path.lower().endswith(".ttc"):
        return 0
    best = 0
    for i in range(10):
        try:
            fam = ImageFont.truetype(path, 12, index=i).getname()[0]
        except OSError:
            break
        if fam.endswith((" TC", " TW")) or " TC " in fam:
            return i
    return best


def scan_fonts():
    """[{'id', 'name', 'path', 'index', 'cjk'}] sorted, CJK fonts first"""
    files = []
    for d in FONT_DIRS + [system.DIRS["fonts"]]:
        for ext in ("ttf", "ttc", "otf", "TTF", "TTC", "OTF"):
            files += glob.glob(os.path.join(d, "**", "*." + ext), recursive=True)
    out, seen = [], set()
    for p in sorted(set(files)):
        base = os.path.basename(p)
        user = p.startswith(system.DIRS["fonts"])
        cjk = user or any(k.lower() in base.lower() for k in CJK_KEYS)
        if not cjk and not base.startswith("DejaVuSans."):
            continue
        name = _nice_name(p)
        if name in seen:
            continue
        seen.add(name)
        out.append({"id": base, "name": name if cjk else name + "（無中文）", "path": p,
                    "index": _ttc_index(p), "cjk": cjk})
    out.sort(key=lambda f: (not f["cjk"], f["name"]))
    return out


class Fonts:
    def __init__(self, cfg):
        self.cfg = cfg
        self.cache = {}
        self.reload()

    def reload(self):
        self.cache.clear()
        self.available = scan_fonts()
        sel = [f for f in self.available if f["id"] == self.cfg.get("font")]
        cjk = sorted((f for f in self.available if f["cjk"]),
                     key=lambda f: PREFERRED.index(f["name"]) if f["name"] in PREFERRED else 99)
        self.current = sel[0] if sel else (cjk[0] if cjk else (self.available[0] if self.available else None))
        self.cjk = bool(self.current and self.current["cjk"])

    def select(self, font_id):
        self.cfg["font"] = font_id
        self.cfg.save()
        self.reload()

    def get(self, size, font=None):
        f = font or self.current
        size = max(8, int(round(size * (self.cfg.get("font_scale", 1.0) if font is None else 1.0))))
        key = (f["path"] if f else None, size)
        if key not in self.cache:
            try:
                self.cache[key] = ImageFont.truetype(f["path"], size, index=f["index"]) if f \
                    else ImageFont.load_default()
            except OSError:
                self.cache[key] = ImageFont.load_default()
        return self.cache[key]


# ------------------------------------------------------------------ theme
THEMES = {
    "dark":  {"bg": (16, 20, 26), "panel": (30, 36, 46), "fg": (235, 238, 240), "dim": (130, 140, 150),
              "accent": (56, 176, 112), "btn": (44, 54, 68), "btn_hl": (56, 176, 112),
              "bar": (10, 12, 16), "warn": (230, 90, 70), "line": (60, 68, 80)},
    "light": {"bg": (236, 240, 244), "panel": (255, 255, 255), "fg": (24, 28, 34), "dim": (110, 118, 128),
              "accent": (30, 140, 90), "btn": (210, 218, 228), "btn_hl": (30, 140, 90),
              "bar": (40, 48, 60), "warn": (200, 60, 50), "line": (190, 198, 208)},
}


class Button:
    def __init__(self, rect, label, action, kind="normal", enabled=True, icon=None):
        self.rect, self.label, self.action, self.kind, self.enabled, self.icon = rect, label, action, kind, enabled, icon

    def hit(self, x, y):
        bx, by, bw, bh = self.rect
        return self.enabled and bx <= x < bx + bw and by <= y < by + bh


def draw_button(d, ui, b, pressed=False, size=18):
    th = ui.theme
    x, y, w, h = b.rect
    if b.kind == "primary":
        fill = th["accent"]
    elif b.kind == "danger":
        fill = th["warn"]
    elif b.kind == "on":
        fill = th["accent"]
    else:
        fill = th["btn"]
    if pressed:
        fill = tuple(min(255, c + 50) for c in fill)
    if not b.enabled:
        fill = th["panel"]
    d.rounded_rectangle([x + 2, y + 2, x + w - 3, y + h - 3], radius=8, fill=fill)
    col = th["fg"] if b.enabled else th["dim"]
    if b.kind in ("primary", "danger", "on") and b.enabled:
        col = (255, 255, 255)
    d.text((x + w // 2, y + h // 2), b.label, font=ui.font(size), fill=col, anchor="mm")


def fit_text(d, ui, text, size, max_w):
    """shrink font until text fits"""
    while size > 9:
        f = ui.font(size)
        if d.textlength(text, font=f) <= max_w:
            return f
        size -= 1
    return ui.font(size)


# ------------------------------------------------------------------ icons (drawn, no image files)
def draw_icon(d, kind, cx, cy, s, color, fg=(255, 255, 255)):
    """s = icon size (square). draws a rounded tile with a simple glyph."""
    x0, y0 = cx - s // 2, cy - s // 2
    d.rounded_rectangle([x0, y0, x0 + s, y0 + s], radius=s // 5, fill=color)
    u = s / 10.0

    def R(a, b, c, e, **k):
        d.rectangle([cx + a * u, cy + b * u, cx + c * u, cy + e * u], **k)

    def E(a, b, c, e, **k):
        d.ellipse([cx + a * u, cy + b * u, cx + c * u, cy + e * u], **k)

    def L(pts, w=2):
        d.line([(cx + px * u, cy + py * u) for px, py in pts], fill=fg, width=max(2, int(w * u / 2)))

    if kind == "camera":
        d.rounded_rectangle([cx - 3.6 * u, cy - 2.2 * u, cx + 3.6 * u, cy + 2.8 * u], radius=int(u), fill=fg)
        R(-1.6, -3.2, 1.0, -2.0, fill=fg)
        E(-1.7, -1.3, 1.7, 2.1, fill=color)
        E(-1.0, -0.6, 1.0, 1.4, fill=fg)
    elif kind == "video":
        d.rounded_rectangle([cx - 3.8 * u, cy - 2.4 * u, cx + 1.6 * u, cy + 2.4 * u], radius=int(u), fill=fg)
        d.polygon([(cx + 1.6 * u, cy - 0.6 * u), (cx + 3.8 * u, cy - 2.0 * u),
                   (cx + 3.8 * u, cy + 2.0 * u), (cx + 1.6 * u, cy + 0.6 * u)], fill=fg)
        E(-2.6, -1.4, -0.6, 0.6, fill=color)
    elif kind == "folder":
        d.polygon([(cx - 3.8 * u, cy - 2.6 * u), (cx - 1.0 * u, cy - 2.6 * u), (cx, cy - 1.6 * u),
                   (cx + 3.8 * u, cy - 1.6 * u), (cx + 3.8 * u, cy + 2.8 * u), (cx - 3.8 * u, cy + 2.8 * u)], fill=fg)
        L([(-2.4, 0.6), (-0.6, 2.0), (2.4, -0.8)], 3)
        d.line([(cx - 2.4 * u, cy + 0.6 * u), (cx - 0.6 * u, cy + 2.0 * u), (cx + 2.4 * u, cy - 0.8 * u)],
               fill=color, width=max(2, int(1.2 * u)))
    elif kind == "training":
        for i, h in enumerate((2.0, 3.6, 5.0)):
            R(-3.4 + i * 2.4, 2.8 - h, -1.8 + i * 2.4, 2.8, fill=fg)
        L([(-3.6, -1.6), (-1.0, -2.6), (1.2, -3.4), (3.6, -3.8)], 2)
    elif kind == "font":
        d.text((cx, cy + 0.3 * u), "字", font=ImageFont.load_default() if not _ICON_FONT else _ICON_FONT(int(5.5 * u)),
               fill=fg, anchor="mm")
        R(-3.6, 3.0, 3.6, 3.6, fill=fg)
    elif kind == "info":
        E(-3.8, -3.8, 3.8, 3.8, outline=fg, width=max(2, int(0.7 * u)))
        E(-0.6, -2.6, 0.6, -1.4, fill=fg)
        R(-0.55, -0.6, 0.55, 2.6, fill=fg)
    elif kind == "power":
        d.arc([cx - 3.4 * u, cy - 3.0 * u, cx + 3.4 * u, cy + 3.8 * u], 300, 240, fill=fg, width=max(2, int(0.9 * u)))
        R(-0.5, -4.0, 0.5, 0.4, fill=fg)
    elif kind == "touch":
        E(-3.6, -3.6, 3.6, 3.6, outline=fg, width=max(2, int(0.6 * u)))
        E(-1.6, -1.6, 1.6, 1.6, outline=fg, width=max(2, int(0.6 * u)))
        R(-0.3, -4.4, 0.3, 4.4, fill=fg)
        R(-4.4, -0.3, 4.4, 0.3, fill=fg)
    elif kind == "photo":
        d.rounded_rectangle([cx - 3.8 * u, cy - 3.0 * u, cx + 3.8 * u, cy + 3.0 * u], radius=int(u), fill=fg)
        d.polygon([(cx - 3.0 * u, cy + 2.2 * u), (cx - 0.8 * u, cy - 0.6 * u), (cx + 0.8 * u, cy + 1.0 * u),
                   (cx + 1.8 * u, cy), (cx + 3.0 * u, cy + 2.2 * u)], fill=color)
        E(1.2, -2.2, 2.6, -0.8, fill=color)
    elif kind == "chip":
        d.rounded_rectangle([cx - 2.6 * u, cy - 2.6 * u, cx + 2.6 * u, cy + 2.6 * u], radius=int(0.6 * u), fill=fg)
        d.rectangle([cx - 1.2 * u, cy - 1.2 * u, cx + 1.2 * u, cy + 1.2 * u], fill=color)
        for i in (-1.6, 0, 1.6):
            for a, b2, c2, e2 in ((i - 0.35, -4.0, i + 0.35, -2.6), (i - 0.35, 2.6, i + 0.35, 4.0),
                                  (-4.0, i - 0.35, -2.6, i + 0.35), (2.6, i - 0.35, 4.0, i + 0.35)):
                R(a, b2, c2, e2, fill=fg)
    elif kind == "model":
        pts_l = [(-3.0, -2.6), (-3.0, 0), (-3.0, 2.6)]
        pts_m = [(0, -1.5), (0, 1.5)]
        pts_r = [(3.0, 0)]
        for a in pts_l:
            for b in pts_m:
                L([a, b], 1.2)
        for a in pts_m:
            for b in pts_r:
                L([a, b], 1.2)
        for px, py in pts_l + pts_m + pts_r:
            E(px - 0.9, py - 0.9, px + 0.9, py + 0.9, fill=fg)
    else:  # generic app
        R(-3, -3, -0.5, -0.5, fill=fg)
        R(0.5, -3, 3, -0.5, fill=fg)
        R(-3, 0.5, -0.5, 3, fill=fg)
        R(0.5, 0.5, 3, 3, fill=fg)


_ICON_FONT = None


def set_icon_font(fn):
    global _ICON_FONT
    _ICON_FONT = fn
