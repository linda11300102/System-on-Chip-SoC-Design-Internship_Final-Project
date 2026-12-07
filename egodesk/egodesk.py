#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EgoDesk - touch desktop for the EGO-XZ7 3.5" SPI LCD (480x320)

    sudo python3 /opt/egodesk/egodesk.py            # normally started by egodesk.service

Apps live in apps/*.py. Each file defines a class derived from ego.app.App
with NAME / ICON / COLOR / ORDER; the desktop finds them automatically, so a
new function = a new file in apps/.
"""
import importlib.util
import os
import signal
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from PIL import Image, ImageDraw                      # noqa: E402

from ego import hw, model, remote, system, ui as uikit   # noqa: E402
from ego.app import App                               # noqa: E402

VERSION = "3.0"
BAR_H = 30


class UI:
    """the context object every app receives as self.ui"""

    def __init__(self):
        system.init_folders()
        self.cfg = system.Config()
        system.apply_timezone(self.cfg)      # v3.7.15: Taiwan time, not the board's UTC
        self.fb = hw.FrameBuffer()
        self.console = hw.Console()
        self.touch = hw.Touch(system.CAL_FILE)
        self.cam = hw.Camera()
        self.cam.controls = hw.camera_controls(self.cfg.get("camera_power_line", 2),   # v3.5.3: no stripes
                                               self.cfg.get("camera_exposure", 83),
                                               self.cfg.get("camera_gain", 64))
        self.fonts = uikit.Fonts(self.cfg)
        uikit.set_icon_font(lambda s: self.fonts.get(s, None))
        model.USE_HW = bool(self.cfg.get("fpga", True))
        self.recognizer = model.Recognizer(self.cfg)
        self.trainer = model.Trainer(self.recognizer, self.cfg)
        self.screen = Image.new("RGB", (hw.W, hw.H))
        self.toast_msg, self.toast_until = None, 0
        self.running = True
        self.apps = self._load_apps()
        self.desktop = [a for a in self.apps if a.NAME == "桌面"][0]
        self.current = None
        self.stack = []
        self.remote = remote.Remote(self)                 # v3: MQTT + RISC-V (BTNC / LEDs)
        self.web = None
        self._start_web()                                  # v3.2: SQLite index + web page :8080

    def _start_web(self):
        try:
            from ego import db, webserver
            database = db.get()
            database.start(self.remote.status)
            w = self.cfg.get("web") or {}
            m = self.cfg.get("mqtt") or {}
            self.web = webserver.WebApp(self, int(w.get("port", 8080)), w.get("user") or m.get("user") or "ego",
                                        w.get("password") or m.get("password") or None, database)
            if w.get("enabled", True):
                self.web.start()
                if self.web.local_only:
                    print("web: no password in config.json -> only http://127.0.0.1:%d on the board" % self.web.port)
            self.remote.attach_rpc(self.web)               # v3.4: the same operations over MQTT
        except Exception as e:                             # the touch desktop must still start
            print("web:", e)

    # ---------------- helpers for apps
    @property
    def theme(self):
        return uikit.THEMES.get(self.cfg.get("theme"), uikit.THEMES["dark"])

    def font(self, size):
        return self.fonts.get(size)

    def launcher_apps(self):
        return [a for a in self.apps if a.SHOW_ON_DESKTOP]

    def open(self, app):
        if isinstance(app, str):
            app = [a for a in self.apps if a.NAME == app or type(a).__name__ == app][0]
        if self.current is app:
            return
        if self.current:
            self._safe(self.current.close)
            if self.current is not self.desktop:
                self.stack.append(self.current)
        self.current = app
        app.dirty = True
        self._safe(app.open)

    def home(self):
        self.stack.clear()
        self.open(self.desktop)

    def toast(self, msg, secs=2.0):
        self.toast_msg, self.toast_until = msg, time.time() + secs
        self._draw_toast()

    def redraw(self):
        if self.current:
            self.current.dirty = True

    def quit(self):
        self.running = False

    # ---------------- internals
    def _load_apps(self):
        apps = []
        adir = os.path.join(HERE, "apps")
        for fn in sorted(os.listdir(adir)):
            if not fn.endswith(".py") or fn.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location("apps." + fn[:-3], os.path.join(adir, fn))
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                for obj in vars(mod).values():
                    if isinstance(obj, type) and issubclass(obj, App) and obj is not App and obj.NAME:
                        apps.append(obj(self))
            except Exception:
                traceback.print_exc()
        apps.sort(key=lambda a: (a.ORDER, a.NAME))
        return apps

    def _safe(self, fn, *a):
        try:
            return fn(*a)
        except Exception as e:
            traceback.print_exc()
            self.toast("錯誤：%s" % e, 3)

    def _title_bar(self, img, app):
        th = self.theme
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, hw.W, BAR_H - 1], fill=th["bar"])
        d.text((hw.W // 2, BAR_H // 2), app.NAME, font=self.font(17), fill=(255, 255, 255), anchor="mm")
        d.text((hw.W - 8, BAR_H // 2), time.strftime("%H:%M"), font=self.font(14), fill=(200, 205, 210), anchor="rm")
        d.rounded_rectangle([3, 3, 78, BAR_H - 4], radius=6, fill=(62, 72, 88))
        d.polygon([(12, BAR_H // 2), (22, BAR_H // 2 - 7), (22, BAR_H // 2 + 7)], fill=(255, 255, 255))
        d.text((50, BAR_H // 2), "桌面", font=self.font(14), fill=(255, 255, 255), anchor="mm")

    def render(self):
        app = self.current
        img = Image.new("RGB", (hw.W, hw.H), self.theme["bg"])
        d = ImageDraw.Draw(img)
        app.buttons = []
        if app.TITLE_BAR:
            self._title_bar(img, app)
        self._safe(app.render, img, d)
        for b in app.buttons:
            if not getattr(b, "invisible", False):
                uikit.draw_button(d, self, b, size=getattr(b, "size", 18))
        self.screen = img
        self.fb.blit(img)
        app.dirty = False
        if self.toast_msg and time.time() < self.toast_until:
            self._draw_toast()

    def _draw_toast(self):
        if not self.toast_msg:
            return
        f = self.font(16)
        tmp = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        w = min(hw.W - 20, int(tmp.textlength(self.toast_msg, font=f)) + 30)
        x, y, h = (hw.W - w) // 2, hw.H - 46, 34
        box = self.screen.crop((x, y, x + w, y + h))
        d = ImageDraw.Draw(box)
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=10, fill=(0, 0, 0), outline=self.theme["accent"])
        d.text((w // 2, h // 2), self.toast_msg, font=f, fill=(255, 255, 255), anchor="mm")
        self.fb.blit(box, x, y)

    def press(self, b):
        if getattr(b, "invisible", False):
            x, y, w, h = b.rect
            img = self.screen.crop((x, y, x + w, y + h))
            ImageDraw.Draw(img).rounded_rectangle([2, 2, w - 3, h - 3], radius=10, outline=self.theme["accent"], width=3)
            self.fb.blit(img, x, y)
            time.sleep(0.08)
            return
        img = self.screen.crop((b.rect[0], b.rect[1], b.rect[0] + b.rect[2], b.rect[1] + b.rect[3]))
        d = ImageDraw.Draw(img)
        bb = uikit.Button((0, 0, b.rect[2], b.rect[3]), b.label, None, b.kind)
        uikit.draw_button(d, self, bb, pressed=True, size=getattr(b, "size", 18))
        self.fb.blit(img, b.rect[0], b.rect[1])
        time.sleep(0.06)

    def handle_tap(self, x, y):
        app = self.current
        if app.TITLE_BAR and y < BAR_H and x < 82:
            self._safe(app.close)
            self.current = None
            self.home()
            return
        for b in list(app.buttons):
            if b.hit(x, y):
                self.press(b)
                self._safe(b.action)
                self.redraw()
                return
        self._safe(app.tap, x, y)

    def step(self, timeout=0.03):
        app = self.current
        if not app.RAW_TOUCH:
            for x, y in self.touch.taps(timeout):
                self.handle_tap(x, y)
                app = self.current
        else:
            time.sleep(0.005)
        self._safe(app.tick, time.time())
        self._safe(self.remote.poll)
        app = self.current
        if app.dirty:
            self.render()
        if self.toast_msg and time.time() >= self.toast_until:
            self.toast_msg = None
            self.redraw()

    def run(self):
        if self.touch.present and self.touch.cal is None:
            self.open("觸控校正")
        else:
            self.home()
        while self.running:
            self.step()
        self.shutdown()

    def shutdown(self):
        if self.web:
            self._safe(self.web.stop)
        self._safe(self.remote.stop)
        if self.current:
            self._safe(self.current.close)
        self.cam.users = 0
        self.cam.stop()
        self.fb.blit(Image.new("RGB", (hw.W, hw.H), (0, 0, 0)))
        self.console.restore()


def main():
    u = UI()

    def stop(*_):
        u.running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    u.run()


if __name__ == "__main__":
    main()
