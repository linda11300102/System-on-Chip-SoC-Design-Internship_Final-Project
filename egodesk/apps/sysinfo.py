# -*- coding: utf-8 -*-
"""系統資訊：硬體、網路、各資料夾的檔案數量；「儲存空間」頁顯示 USB 系統碟、SD 卡與資料夾大小（v3）。"""
import os
import platform
import time

from ego import storage, system
from ego.app import App
from ego.ui import Button, fit_text


def uptime():
    try:
        s = float(open("/proc/uptime").read().split()[0])
        return "%d 小時 %d 分" % (s // 3600, s % 3600 // 60)
    except OSError:
        return "--"


def count(path, ext):
    n = 0
    for root, _, files in os.walk(path):
        n += sum(1 for f in files if f.endswith(ext))
    return n


class SysInfo(App):
    NAME = "系統資訊"
    ICON = "info"
    COLOR = (90, 110, 130)
    ORDER = 70

    def __init__(self, ui):
        super().__init__(ui)
        self.next = 0
        self.page = "info"           # info | storage

    def open(self):
        self.page = "info"

    def toggle(self):
        self.page = "storage" if self.page == "info" else "info"
        self.next = 0

    def tick(self, now):
        if now >= self.next:
            self.next = now + 3
            self.dirty = True

    def render(self, img, d):
        if self.page == "storage":
            self.render_storage(img, d)
        else:
            self.render_info(img, d)
        self.buttons.append(Button((372, 270, 100, 42), "系統資訊" if self.page == "storage" else "儲存空間",
                                   self.toggle, "primary"))

    def render_storage(self, img, d):
        th = self.ui.theme
        d.text((14, 46), "儲存空間（≥ 90% 變紅）", font=self.ui.font(15), fill=th["dim"], anchor="lm")
        y = storage.draw_bars(d, 14, 62, 452, self.ui.font(15), row_h=40, bar_h=10)
        m, r = self.ui.remote.summary()
        d.text((14, y + 8), m, font=fit_text(d, self.ui, m, 13, 340), fill=th["dim"], anchor="lm")
        d.text((14, y + 30), r, font=self.ui.font(13), fill=th["dim"], anchor="lm")

    def render_info(self, img, d):
        from apps.desktop import cpu_temp, ip_address, mem_used   # shared helpers
        th = self.ui.theme
        used, total = system.disk_usage()
        left = [
            ("系統", "Ubuntu %s" % (platform.freedesktop_os_release().get("VERSION_ID", "")
                                     if hasattr(platform, "freedesktop_os_release") else "")),
            ("核心", platform.release()),
            ("CPU 溫度", cpu_temp()),
            ("記憶體", mem_used()),
            ("隨身碟", "%.1f / %.1f GB" % (used / 1e9, total / 1e9)),
            ("IP", ip_address()),
            ("開機時間", uptime()),
            ("攝影機", "有" if self.ui.cam.present else "沒有"),
            ("觸控", "有" if self.ui.touch.present else "沒有"),
        ]
        right = [
            ("辨識結果", "%d 筆" % count(system.DIRS["results"], ".json")),
            ("錄影", "%d 部" % count(system.DIRS["videos"], ".mjpeg")),
            ("訓練資料", "%d 張" % count(system.DIRS["dataset"], ".jpg")),
            ("模型檔", "%d 個" % len(os.listdir(system.DIRS["models"])) if os.path.isdir(system.DIRS["models"]) else "0"),
            ("照片", "%d 張" % count(system.DIRS["captures"], ".jpg")),
            ("字型", self.ui.fonts.current["name"] if self.ui.fonts.current else "--"),
            ("辨識模型", self.ui.recognizer.name),
        ]
        for i, (k, v) in enumerate(left):
            y = 44 + i * 26
            d.text((10, y), k, font=self.ui.font(14), fill=th["dim"], anchor="lm")
            d.text((88, y), v, font=fit_text(d, self.ui, v, 14, 150), fill=th["fg"], anchor="lm")
        d.line([244, 36, 244, 312], fill=th["line"])
        for i, (k, v) in enumerate(right):
            y = 44 + i * 26
            d.text((254, y), k, font=self.ui.font(14), fill=th["dim"], anchor="lm")
            d.text((336, y), v, font=fit_text(d, self.ui, v, 14, 140), fill=th["fg"], anchor="lm")
        d.text((254, 236), "資料夾：" + system.HOME, font=self.ui.font(12), fill=th["dim"], anchor="lm")
        d.text((254, 254), time.strftime("%Y-%m-%d %H:%M:%S"), font=self.ui.font(13), fill=th["dim"], anchor="lm")
