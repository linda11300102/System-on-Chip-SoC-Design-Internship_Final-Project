# -*- coding: utf-8 -*-
"""辨識結果：瀏覽 ~/herb/results/ 裡的每一筆結果（縮圖、類別、信心、時間），可放大與刪除。"""
from PIL import Image

from ego import hw, system
from ego.app import App
from ego.ui import Button, fit_text

ROWS = 3
ROW_H = 76


class Results(App):
    NAME = "辨識結果"
    ICON = "folder"
    COLOR = (220, 160, 40)
    ORDER = 30

    def __init__(self, ui):
        super().__init__(ui)
        self.items = []
        self.page = 0
        self.sel = None
        self.thumbs = {}
        self.confirm = False

    def open(self):
        self.items = system.list_results()
        self.page = 0
        self.sel = None
        self.confirm = False

    def thumb(self, info, size):
        key = (info["_jpg"], size)
        if key not in self.thumbs:
            try:
                self.thumbs[key] = hw.decode_jpeg(open(info["_jpg"], "rb").read(), size)
            except Exception:
                self.thumbs[key] = Image.new("RGB", size, (40, 40, 40))
            if len(self.thumbs) > 40:
                self.thumbs.pop(next(iter(self.thumbs)))
        return self.thumbs[key]

    # ---------------- actions
    def prev(self):
        self.page = max(0, self.page - 1)

    def next(self):
        if (self.page + 1) * ROWS < len(self.items):
            self.page += 1

    def select(self, i):
        self.sel = i
        self.confirm = False

    def delete(self):
        if not self.confirm:
            self.confirm = True
            self.ui.toast("再按一次「刪除」確認")
            return
        system.delete_result(self.items[self.sel])
        self.items.pop(self.sel)
        self.sel = None
        self.confirm = False
        self.page = min(self.page, max(0, (len(self.items) - 1) // ROWS))
        self.ui.toast("已刪除")

    # ---------------- drawing
    def render(self, img, d):
        th = self.ui.theme
        if self.sel is not None:
            info = self.items[self.sel]
            img.paste(self.thumb(info, (320, 240)), (0, 30))
            d.rectangle([320, 30, 479, 319], fill=th["panel"])
            d.text((400, 70), info["label"], font=fit_text(d, self.ui, info["label"], 30, 150), fill=th["fg"], anchor="mm")
            d.text((400, 104), "信心 %d%%" % round(info["conf"] * 100), font=self.ui.font(16), fill=th["accent"], anchor="mm")
            src = {"photo": "拍照", "video": "影片"}.get(info.get("source"), info.get("source", ""))
            lines = [info.get("time", ""), "來源：" + src]
            fe = info.get("feat") or {}
            if fe:
                lines.append(" ".join("%s%.2f" % (k, v) for k, v in list(fe.items())[:3]))
            if info.get("top"):
                lines.append(" ".join("%s%d%%" % (c, round(p * 100)) for c, p in info["top"][1:3]))
            for i, t in enumerate(lines):
                d.text((400, 132 + i * 20), t, font=fit_text(d, self.ui, t, 13, 150), fill=th["dim"], anchor="mm")
            d.text((8, 282), info.get("file", ""), font=fit_text(d, self.ui, info.get("file", ""), 13, 306),
                   fill=th["dim"], anchor="lm")
            d.text((8, 304), "第 %d / %d 筆" % (self.sel + 1, len(self.items)), font=self.ui.font(13),
                   fill=th["dim"], anchor="lm")
            self.buttons += [
                Button((320, 200, 80, 55), "上一筆", lambda: self.select(max(0, self.sel - 1))),
                Button((400, 200, 80, 55), "下一筆", lambda: self.select(min(len(self.items) - 1, self.sel + 1))),
                Button((320, 260, 80, 58), "刪除", self.delete, "danger"),
                Button((400, 260, 80, 58), "列表", lambda: self.select(None), "primary"),
            ]
            for b in self.buttons:
                b.size = 16
            return
        # list view
        if not self.items:
            d.text((240, 150), "還沒有辨識結果", font=self.ui.font(20), fill=th["dim"], anchor="mm")
            d.text((240, 185), "到「拍照辨識」或「影片辨識」按辨識", font=self.ui.font(14), fill=th["dim"], anchor="mm")
            return
        pages = (len(self.items) + ROWS - 1) // ROWS
        for r in range(ROWS):
            i = self.page * ROWS + r
            if i >= len(self.items):
                break
            info = self.items[i]
            y = 34 + r * ROW_H
            d.rounded_rectangle([4, y, 396, y + ROW_H - 6], radius=8, fill=th["panel"])
            img.paste(self.thumb(info, (88, 66)), (10, y + 2))
            d.text((110, y + 20), info["label"], font=self.ui.font(20), fill=th["fg"], anchor="lm")
            d.text((390, y + 20), "%d%%" % round(info["conf"] * 100), font=self.ui.font(16), fill=th["accent"], anchor="rm")
            src = {"photo": "拍照", "video": "影片"}.get(info.get("source"), "")
            d.text((110, y + 50), "%s   %s" % (info.get("time", "")[5:], src), font=self.ui.font(13),
                   fill=th["dim"], anchor="lm")
            b = Button((4, y, 392, ROW_H - 6), "", lambda i=i: self.select(i))
            b.invisible = True
            self.buttons.append(b)
        d.text((440, 50), "%d 筆" % len(self.items), font=self.ui.font(14), fill=th["dim"], anchor="mm")
        d.text((440, 180), "%d / %d" % (self.page + 1, pages), font=self.ui.font(14), fill=th["dim"], anchor="mm")
        self.buttons += [Button((402, 70, 76, 90), "上頁", self.prev), Button((402, 200, 76, 90), "下頁", self.next)]
