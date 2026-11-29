# -*- coding: utf-8 -*-
"""
訓練資料（即時學習）：
  選類別 → 拍 1 張 / 連拍 10 張（照片訓練集）或 錄影 10 秒（影片訓練集，每秒 5 張）
  即時學習 開啟時，每拍完一批就在背景重新訓練並改用新模型；
  預覽畫面左上角即時顯示目前模型的辨識結果，可以邊拍邊看模型變準。
"""
from PIL import Image, ImageDraw

from ego import model, system
from ego.app import App
from ego.camview import CamView, label_overlay
from ego.ui import Button, fit_text

LABELS = system.CLASSES + ["其他"]
VIDEO_SECS = 10
VIDEO_FPS = 5


class Training(App):
    NAME = "訓練資料"
    ICON = "training"
    COLOR = (130, 90, 200)
    ORDER = 40

    def __init__(self, ui):
        super().__init__(ui)
        self.view = CamView(ui, 0, 30)
        self.label = LABELS[0]
        self.counts = {}
        self.burst = 0
        self.next_shot = 0
        self.video_until = 0
        self.video_n = 0
        self.pred = None
        self.next_pred = 0
        self.was_busy = False
        self.batch = []
        self.last_batch = []

    @property
    def live(self):
        return bool(self.ui.cfg.get("live_learning", True))

    def open(self):
        self.counts = system.training_counts()
        self.burst = 0
        self.video_until = 0
        self.view.start()

    def close(self):
        self.view.stop()

    # ---------------- actions
    def pick(self, lab):
        self.label = lab

    def _save(self, prefix):
        self.batch.append(system.save_training(self.view.jpeg, self.label, prefix))
        self.counts[self.label] = self.counts.get(self.label, 0) + 1

    def undo(self):
        if not self.last_batch:
            return self.ui.toast("沒有可以復原的照片")
        import os
        n = system.move_to_trash(self.last_batch)         # v3.2: recoverable from the web 回收桶
        self.last_batch = []
        self.counts = system.training_counts()
        msg = "已刪除上一批 %d 張" % n
        if self.live:
            self.ui.trainer.train(slot="model_live", epochs=200)
            msg += "，重新訓練中…"
        self.ui.toast(msg, 2.5)

    def shot(self):
        if self.view.jpeg is None:
            self.ui.toast("還沒有畫面")
            return
        self.batch = []
        self._save("cam")
        self._batch_done("拍攝 1 張")

    def start_burst(self):
        self.batch = []
        self.burst, self.next_shot = 10, 0

    def start_video(self):
        if self.video_until:
            self.video_until = 0          # stop early
            self._batch_done("錄影擷取 %d 張" % self.video_n)
            return
        import time
        self.batch = []
        self.video_until, self.video_n, self.next_shot = time.time() + VIDEO_SECS, 0, 0

    def toggle_live(self):
        self.ui.cfg["live_learning"] = not self.live
        self.ui.cfg.save()

    def _batch_done(self, what):
        self.last_batch, self.batch = self.batch, []
        msg = "%s：%s 共 %d 張" % (what, self.label, self.counts.get(self.label, 0))
        if self.live:
            self.ui.trainer.train(slot="model_live", epochs=200)
            msg += "，即時學習中…"
        self.ui.toast(msg, 2.5)
        self.dirty = True

    # ---------------- loop
    def tick(self, now):
        new = self.view.poll()
        if self.burst and now >= self.next_shot and self.view.jpeg is not None:
            self._save("cam")
            self.burst -= 1
            self.next_shot = now + 0.4
            if not self.burst:
                self._batch_done("連拍")
        if self.video_until:
            if now >= self.video_until:
                self.video_until = 0
                self._batch_done("錄影擷取 %d 張" % self.video_n)
            elif new and now >= self.next_shot:
                self._save("vid")
                self.video_n += 1
                self.next_shot = now + 1.0 / VIDEO_FPS
        if new and self.ui.recognizer.model and now >= self.next_pred:
            self.next_pred = now + 0.5
            self.pred = self.ui.recognizer.predict(self.view.img)
        if new:
            self.view.show(self._overlay())
        busy = self.ui.trainer.busy
        if int(now * 2) != getattr(self, "_t", 0):
            self._t = int(now * 2)
            self._status()
        if self.was_busy and not busy:
            self.dirty = True
            if self.ui.trainer.msg:
                self.ui.toast(self.ui.trainer.msg, 3)
        self.was_busy = bool(busy)

    def _overlay(self):
        ov = label_overlay(self.ui, self.pred["label"], self.pred["conf"]) if self.pred else None

        def draw(d, img):
            if ov:
                ov(d, img)
            if self.video_until:
                d.ellipse([294, 10, 310, 26], fill=(230, 40, 40))
            elif self.burst:
                d.ellipse([294, 10, 310, 26], fill=(240, 180, 40))
        return draw

    # ---------------- drawing
    def _status(self):
        im = Image.new("RGB", (320, 50), self.ui.theme["bg"])
        self._draw_status(ImageDraw.Draw(im), 0, 0)
        self.ui.fb.blit(im, 0, 270)

    def _draw_status(self, d, ox, oy):
        th = self.ui.theme
        import time
        if self.video_until:
            t1 = "● 錄影擷取中 %d 張　剩 %d 秒" % (self.video_n, max(0, int(self.video_until - time.time()) + 1))
            col = th["warn"]
        elif self.burst:
            t1, col = "連拍中，剩 %d 張" % self.burst, th["warn"]
        else:
            t1, col = "類別：%s　已有 %d 張" % (self.label, self.counts.get(self.label, 0)), th["fg"]
        d.text((ox + 8, oy + 12), t1, font=fit_text(d, self.ui, t1, 15, 306), fill=col, anchor="lm")
        tr = self.ui.trainer
        if tr.busy:
            stage, i, n = tr.progress
            t2 = "背景訓練中 %s %d/%d" % (stage or "", i, n)
        else:
            t2 = self.ui.recognizer.name
        d.text((ox + 8, oy + 36), t2, font=fit_text(d, self.ui, t2, 12, 306), fill=th["dim"], anchor="lm")

    def render(self, img, d):
        if self.view.img is not None:
            sub = self.view.img.copy()
            self._overlay()(ImageDraw.Draw(sub), sub)
            img.paste(sub, (0, 30))
        else:
            self.view.placeholder(d, "等待攝影機畫面…")
        self._draw_status(d, 0, 270)
        for i, lab in enumerate(LABELS):
            x = 320 + (i % 2) * 80
            y = 30 + (i // 2) * 33                 # 7 labels -> 4 rows, ends at y 162
            b = Button((x, y, 80, 33), "%s %d" % (lab, self.counts.get(lab, 0)), lambda l=lab: self.pick(l),
                       "on" if lab == self.label else "normal")
            b.size = 13
            self.buttons.append(b)
        busy_cap = bool(self.burst or self.video_until)
        self.buttons += [
            Button((320, 164, 80, 52), "拍 1 張", self.shot, "primary", enabled=not busy_cap),
            Button((400, 164, 80, 52), "連拍 10", self.start_burst, enabled=not busy_cap),
            Button((320, 218, 80, 52), "停止" if self.video_until else "錄影 10 秒", self.start_video,
                   "danger" if self.video_until else "normal", enabled=not self.burst),
            Button((400, 218, 80, 52), "即時學習 開" if self.live else "即時學習 關", self.toggle_live,
                   "on" if self.live else "normal"),
            Button((320, 272, 80, 46), "復原上一批", self.undo, "danger" if self.last_batch else "normal",
                   enabled=bool(self.last_batch) and not busy_cap),
            Button((400, 272, 80, 46), "照片管理", lambda: self.ui.open("照片管理")),
        ]
        for b in self.buttons[-6:]:
            b.size = 14
        self.buttons[-3].size = 12
        self.buttons[-2].size = 12
