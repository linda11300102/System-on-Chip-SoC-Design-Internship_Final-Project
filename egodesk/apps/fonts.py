# -*- coding: utf-8 -*-
"""字型設定：列出所有中文字型（每一行用該字型顯示範例），點一下立即套用；可調字級與深淺色主題。"""
from ego import ui as uikit
from ego.app import App
from ego.ui import Button

ROWS = 4
ROW_H = 54
SCALES = [(0.85, "小"), (1.0, "中"), (1.15, "大")]


class FontSettings(App):
    NAME = "字型設定"
    ICON = "font"
    COLOR = (60, 160, 160)
    ORDER = 60

    def __init__(self, ui):
        super().__init__(ui)
        self.page = 0

    def open(self):
        self.ui.fonts.reload()
        cur = self.ui.fonts.current
        fl = self.ui.fonts.available
        if cur in fl:
            self.page = fl.index(cur) // ROWS

    def choose(self, f):
        self.ui.fonts.select(f["id"])
        self.ui.toast("已套用：" + f["name"])

    def scale(self):
        cur = self.ui.cfg.get("font_scale", 1.0)
        vals = [s for s, _ in SCALES]
        nxt = vals[(min(range(len(vals)), key=lambda i: abs(vals[i] - cur)) + 1) % len(vals)]
        self.ui.cfg["font_scale"] = nxt
        self.ui.cfg.save()
        self.ui.fonts.cache.clear()

    def theme(self):
        self.ui.cfg["theme"] = "light" if self.ui.cfg.get("theme") == "dark" else "dark"
        self.ui.cfg.save()

    def render(self, img, d):
        th = self.ui.theme
        fl = self.ui.fonts.available
        pages = max(1, (len(fl) + ROWS - 1) // ROWS)
        self.page %= pages
        cur = self.ui.fonts.current
        for r in range(ROWS):
            i = self.page * ROWS + r
            if i >= len(fl):
                break
            f = fl[i]
            y = 34 + r * ROW_H
            on = cur is not None and f["id"] == cur["id"]
            d.rounded_rectangle([4, y, 380, y + ROW_H - 4], radius=8, fill=th["accent"] if on else th["panel"],
                                outline=th["line"])
            col = (255, 255, 255) if on else th["fg"]
            d.text((14, y + 15), f["name"], font=self.ui.fonts.get(15, f), fill=col, anchor="lm")
            d.text((14, y + 36), uikit.SAMPLE + " Aa123", font=self.ui.fonts.get(17, f), fill=col, anchor="lm")
            b = Button((4, y, 376, ROW_H - 4), "", lambda f=f: self.choose(f))
            b.invisible = True
            self.buttons.append(b)
        if not fl:
            d.text((190, 150), "找不到字型", font=self.ui.font(18), fill=th["dim"], anchor="mm")
        d.text((192, 304), "共 %d 種字型　第 %d/%d 頁　自訂字型放 ~/herb/fonts/" % (len(fl), self.page + 1, pages),
               font=self.ui.font(12), fill=th["dim"], anchor="mm")
        scale_name = dict(SCALES).get(self.ui.cfg.get("font_scale", 1.0), "中")
        self.buttons += [
            Button((384, 34, 94, 60), "上頁", lambda: setattr(self, "page", (self.page - 1) % pages)),
            Button((384, 96, 94, 60), "下頁", lambda: setattr(self, "page", (self.page + 1) % pages)),
            Button((384, 160, 94, 60), "字級 " + scale_name, self.scale),
            Button((384, 222, 94, 60), "淺色" if self.ui.cfg.get("theme") == "dark" else "深色", self.theme),
        ]
        for b in self.buttons[-4:]:
            b.size = 16
