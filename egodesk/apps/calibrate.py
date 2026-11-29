# -*- coding: utf-8 -*-
"""觸控校正：依序點 4 個十字，算出觸控座標 → 螢幕座標的轉換。"""
import time

from PIL import Image, ImageDraw

from ego.app import App

TARGETS = [(x, y) for y in (40, 160, 280) for x in (40, 240, 440)]   # 3x3 grid, row by row


class Calibrate(App):
    NAME = "觸控校正"
    ICON = "touch"
    COLOR = (150, 120, 60)
    ORDER = 80
    TITLE_BAR = False
    SHOW_ON_DESKTOP = False
    RAW_TOUCH = True

    def open(self):
        self.i = 0
        self.raws = []
        self.done_at = 0

    def render(self, img, d):
        th = self.ui.theme
        if self.i >= len(TARGETS):
            d.text((240, 140), "校正完成", font=self.ui.font(26), fill=th["accent"], anchor="mm")
            d.text((240, 180), "即將回到桌面", font=self.ui.font(16), fill=th["dim"], anchor="mm")
            return
        tx, ty = TARGETS[self.i]
        d.text((240, 104), "觸控校正", font=self.ui.font(24), fill=th["fg"], anchor="mm")
        d.text((240, 220), "請用筆尖或指甲點紅色十字中心（%d/%d）" % (self.i + 1, len(TARGETS)),
               font=self.ui.font(15), fill=th["dim"], anchor="mm")
        d.line([tx - 18, ty, tx + 18, ty], fill=(255, 70, 70), width=3)
        d.line([tx, ty - 18, tx, ty + 18], fill=(255, 70, 70), width=3)
        d.ellipse([tx - 6, ty - 6, tx + 6, ty + 6], outline=(255, 70, 70), width=2)

    def tick(self, now):
        if self.i >= len(TARGETS):
            if now >= self.done_at:
                self.ui.home()
            return
        for raw in self.ui.touch.raw_taps(0.03):
            self.raws.append(raw)
            self.i += 1
            self.dirty = True
            if self.i == len(TARGETS):
                err = self.ui.touch.save_cal(self.raws, TARGETS)
                if err:                          # one of the taps missed its cross: start over
                    self.ui.toast("有一點沒點準，請重新校正", 3)
                    self.i, self.raws = 0, []
                    break
                self.done_at = now + 1.5
            break
