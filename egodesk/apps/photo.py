# -*- coding: utf-8 -*-
"""拍照辨識：即時預覽 → 拍照定格 → 辨識 → 結果自動存到 ~/herb/results/"""
import os
import time

from ego import system
from ego.app import App
from ego.camview import CamView, box_overlay, jpeg_of
from ego.ui import Button, fit_text


class PhotoRecog(App):
    NAME = "拍照辨識"
    ICON = "camera"
    COLOR = (56, 150, 220)
    ORDER = 10

    def __init__(self, ui):
        super().__init__(ui)
        self.view = CamView(ui, 0, 30)
        self.result = None
        self.status = "就緒"

    def open(self):
        self.result = None
        self.status = "就緒" if self.ui.cam.present else "找不到攝影機"
        self.view.start()

    def close(self):
        self.view.stop()

    # ---------------- actions
    def shoot(self):
        if self.view.frozen:
            self.view.frozen = False
            self.result = None
            self.status = "即時預覽"
        elif self.view.img is not None:
            self.view.frozen = True
            self.status = "已拍照，按「辨識」"

    def recognize(self, source="touch"):
        if self.view.img is None:
            self.ui.toast("還沒有畫面")
            self.ui.remote.rv_result(None)
            return
        self.view.frozen = True
        self.status = "辨識中…"
        self.result = self.ui.recognizer.predict(self.view.img)
        path = system.save_result(self.view.jpeg, self.result,
                                  "photo" if source == "touch" else str(source).lower())   # btnc / mqtt / web
        self.status = "已存 results/%s" % os.path.basename(path)
        self.ui.toast("辨識完成，結果已儲存" if self.result.get("found", True) else "未偵測到藥材")
        # v3: the picture with its box goes to the PC (MQTT), the class to the RISC-V LEDs
        shot = self.view.img.copy()
        from PIL import ImageDraw
        box_overlay(self.ui, self.result)(ImageDraw.Draw(shot), shot)
        self.ui.remote.publish(self.result, jpeg_of(shot), "photo", source)
        self.ui.remote.rv_result(self.result)

    def remote_capture(self, source):
        """BTNC (RISC-V) or the PC (MQTT): take the live picture and recognize it"""
        if self.view.frozen:
            self.view.frozen = False
            self.view.poll()
        self.recognize(source)

    def save_photo(self):
        if self.view.jpeg is None:
            return
        fn = os.path.join(system.DIRS["captures"], time.strftime("%Y%m%d_%H%M%S.jpg"))
        with open(fn, "wb") as f:
            f.write(self.view.jpeg)
        system.own(fn)
        self.ui.toast("照片已存到 captures/")

    # ---------------- drawing
    def render(self, img, d):
        th = self.ui.theme
        if self.view.img is not None:
            img.paste(self.view.img, (0, 30))
            if self.result:
                ov = box_overlay(self.ui, self.result)
                sub = img.crop((0, 30, 320, 270))
                from PIL import ImageDraw
                ov(ImageDraw.Draw(sub), sub)
                img.paste(sub, (0, 30))
        else:
            self.view.placeholder(d, "等待攝影機畫面…")
        # status
        d.text((8, 282), "狀態：" + self.status, font=fit_text(d, self.ui, "狀態：" + self.status, 14, 306),
               fill=th["fg"], anchor="lm")
        d.text((8, 304), "%s   FPS %.1f" % ("定格" if self.view.frozen else "即時", self.view.fps),
               font=self.ui.font(13), fill=th["dim"], anchor="lm")
        # result panel
        d.rectangle([320, 30, 479, 189], fill=th["panel"])
        d.text((330, 44), "辨識結果", font=self.ui.font(14), fill=th["dim"], anchor="lm")
        if self.result and not self.result.get("found", True):
            d.text((400, 100), "未偵測到", font=self.ui.font(22), fill=th["dim"], anchor="mm")
            d.text((400, 130), "藥材", font=self.ui.font(22), fill=th["dim"], anchor="mm")
        elif self.result and len(self.result.get("objects") or []) > 1:     # several herbs
            r = self.result
            d.text((470, 44), "共 %d 個" % len(r["objects"]), font=self.ui.font(14), fill=th["accent"], anchor="rm")
            for i, (lab, n) in enumerate(sorted(r["summary"].items(), key=lambda t: -t[1])[:5]):
                s = "%s ×%d" % (lab, n)
                d.text((400, 74 + i * 24), s, font=fit_text(d, self.ui, s, 20, 150), fill=th["fg"], anchor="mm")
            d.text((400, 178), "%d ms" % r["ms"], font=self.ui.font(13), fill=th["dim"], anchor="mm")
        elif self.result:
            r = self.result
            d.text((400, 92), r["label"], font=fit_text(d, self.ui, r["label"], 30, 150), fill=th["fg"], anchor="mm")
            d.text((400, 128), "信心 %d%%" % round(r["conf"] * 100), font=self.ui.font(16), fill=th["accent"], anchor="mm")
            n = r.get("pieces")
            d.text((400, 152), ("數量 %d・" % n if n else "") + "%d ms" % r["ms"], font=self.ui.font(13),
                   fill=th["dim"], anchor="mm")
            d.text((400, 172), "（%s）" % r["model"], font=fit_text(d, self.ui, r["model"], 12, 150),
                   fill=th["dim"], anchor="mm")
        else:
            d.text((400, 110), "—", font=self.ui.font(30), fill=th["dim"], anchor="mm")
        self.buttons += [
            Button((320, 190, 80, 65), "即時" if self.view.frozen else "拍照", self.shoot),
            Button((400, 190, 80, 65), "辨識", self.recognize, "primary"),
            Button((320, 255, 80, 65), "存照片", self.save_photo),
            Button((400, 255, 80, 65), "結果", lambda: self.ui.open("辨識結果")),
        ]

    def tick(self, now):
        if self.view.poll():
            if self.view.img is not None and self.result is None:
                self.view.show()
            if getattr(self, "_first", True):
                self._first = False
                self.dirty = True
        if int(now * 2) != getattr(self, "_t", 0):          # refresh FPS text twice a second
            self._t = int(now * 2)
            if not self.view.frozen:
                self._status_line()

    def _status_line(self):
        from PIL import Image, ImageDraw
        th = self.ui.theme
        im = Image.new("RGB", (320, 20), th["bg"])
        dd = ImageDraw.Draw(im)
        dd.text((8, 10), "即時   FPS %.1f" % self.view.fps, font=self.ui.font(13), fill=th["dim"], anchor="lm")
        self.ui.fb.blit(im, 0, 294)
