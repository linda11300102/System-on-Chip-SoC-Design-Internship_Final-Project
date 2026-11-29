# -*- coding: utf-8 -*-
"""桌面：自動列出 apps/ 裡所有 App 的圖示，點一下就開啟。"""
import glob
import os
import subprocess
import time

from ego import system, ui as uikit
from ego.app import App

COLS, ROWS = 5, 2
CELL_W, CELL_H = 96, 112
TOP = 34


def ip_address():
    try:
        out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=1).stdout.split()
        return out[0] if out else "無網路"
    except Exception:
        return "無網路"


def cpu_temp():
    for p in glob.glob("/sys/class/hwmon/hwmon*/temp1_input") + \
            glob.glob("/sys/bus/iio/devices/iio:device*/in_temp0_input"):
        try:
            v = int(open(p).read()) / 1000.0
            if 0 < v < 150:
                return "%.0f°C" % v
        except (OSError, ValueError):
            pass
    return "--"


def mem_used():
    try:
        m = dict(l.split(":", 1) for l in open("/proc/meminfo"))
        tot = int(m["MemTotal"].split()[0])
        avail = int(m["MemAvailable"].split()[0])
        return "%d%%" % round(100 * (tot - avail) / tot)
    except Exception:
        return "--"


class Desktop(App):
    NAME = "桌面"
    ORDER = 0
    TITLE_BAR = False
    SHOW_ON_DESKTOP = False

    def __init__(self, ui):
        super().__init__(ui)
        self.page = 0
        self.next_refresh = 0
        self.info = ("", "", "")

    def open(self):
        self.next_refresh = 0

    def tick(self, now):
        if now >= self.next_refresh:
            self.info = (ip_address(), cpu_temp(), mem_used())
            self.next_refresh = now + 10
            self.dirty = True

    def render(self, img, d):
        th = self.ui.theme
        # status bar
        d.rectangle([0, 0, 480, 29], fill=th["bar"])
        d.text((10, 15), "EGO-XZ7", font=self.ui.font(16), fill=th["accent"], anchor="lm")
        d.text((98, 15), "中藥材辨識系統", font=self.ui.font(15), fill=(230, 230, 230), anchor="lm")
        d.text((470, 15), time.strftime("%m/%d  %H:%M"), font=self.ui.font(15), fill=(230, 230, 230), anchor="rm")
        # icons
        apps = self.ui.launcher_apps()
        per = COLS * ROWS
        pages = max(1, (len(apps) + per - 1) // per)
        self.page %= pages
        for i, app in enumerate(apps[self.page * per:(self.page + 1) * per]):
            cx = (i % COLS) * CELL_W + CELL_W // 2
            cy = TOP + (i // COLS) * CELL_H
            uikit.draw_icon(d, app.ICON, cx, cy + 38, 60, app.COLOR)
            f = uikit.fit_text(d, self.ui, app.NAME, 15, CELL_W - 6)
            d.text((cx, cy + 88), app.NAME, font=f, fill=th["fg"], anchor="mm")
            self.buttons.append(_IconHit((cx - CELL_W // 2, cy, CELL_W, CELL_H), app, self.ui))
        # info strip
        y0 = TOP + ROWS * CELL_H + 4
        d.line([8, y0, 472, y0], fill=th["line"])
        ip, temp, mem = self.info
        n_res = len(system.list_results()) if os.path.isdir(system.DIRS["results"]) else 0
        d.text((10, y0 + 22), "IP %s   CPU %s   記憶體 %s   結果 %d 筆" % (ip, temp, mem, n_res),
               font=self.ui.font(13), fill=th["dim"], anchor="lm")
        if pages > 1:
            d.text((440, y0 + 22), "%d/%d" % (self.page + 1, pages), font=self.ui.font(13), fill=th["dim"], anchor="mm")
            self.buttons.append(_PageHit((400, y0, 80, 40), self))

    def tap(self, x, y):
        pass


class _IconHit(uikit.Button):
    """invisible button covering an icon cell"""

    def __init__(self, rect, app, ui):
        super().__init__(rect, "", lambda: ui.open(app))
        self.invisible = True


class _PageHit(uikit.Button):
    def __init__(self, rect, desk):
        def nxt():
            desk.page += 1
        super().__init__(rect, "", nxt)
        self.invisible = True
