# -*- coding: utf-8 -*-
"""
影片辨識：
  即時模式  攝影機畫面連續辨識，最近 N 次投票得到穩定結果；可錄影 (videos/*.mjpeg + .csv)
  播放模式  播放錄好的影片並逐格辨識
"""
import csv
import os
import time
import uuid

from PIL import Image, ImageDraw

from ego import hw, system
from ego.app import App
from ego.camview import CamView, box_overlay
from ego.bbox import BoxSmoother
from ego.ui import Button, fit_text


AUTO_GAP = 3.0        # v3.7.29: auto save to 辨識紀錄 at most every 3 s ...
AUTO_RESET = 3        # ... and again for the same class after 3 frames without a herb
OTHER = "其他"


class VideoRecog(App):
    NAME = "影片辨識"
    ICON = "video"
    COLOR = (200, 90, 60)
    ORDER = 20

    def __init__(self, ui):
        super().__init__(ui)
        self.view = CamView(ui, 0, 30)
        self.mode = "live"            # live | list | play
        self.running = True
        self.smooth = system.Smoother()
        self.stable = None
        self.last_rec = 0
        self.rec = None               # (file, csv_writer, csv_file, start, frames)
        self.clips = []
        self.play = None              # dict(data, frames, i, name, next)
        self.last_res = None
        self.boxes = BoxSmoother(3)   # v3: average the last 3 boxes so the box does not jitter
        self.box = None
        self.saved_label = None       # v3.7.29: the stable result last put into 辨識紀錄 (auto save)
        self.last_save = 0.0
        self.misses = 0

    # ---------------- lifecycle
    def open(self):
        self.mode = "live"
        self.smooth = system.Smoother(int(self.ui.cfg.get("vote", 7)))
        self.stable = None
        self.saved_label = None
        self.running = True
        self.view.start()

    def close(self):
        self.stop_rec()
        self.view.stop()
        self.play = None

    # ---------------- actions
    def toggle_run(self):
        self.running = not self.running
        if not self.running:
            self.smooth.reset()

    def toggle_rec(self):
        if self.rec:
            self.stop_rec()
            return
        base = os.path.join(system.DIRS["videos"], time.strftime("clip_%Y%m%d_%H%M%S"))
        while os.path.exists(base + ".mjpeg") or os.path.exists(system.trash_path(base + ".mjpeg")):
            base = os.path.join(system.DIRS["videos"], time.strftime("clip_%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:4])
        f = open(base + ".mjpeg", "wb")
        cf = open(base + ".csv", "w", newline="", encoding="utf-8-sig")
        wr = csv.writer(cf)
        wr.writerow(["frame", "t", "label", "conf", "stable", "stable_conf"])
        self.rec = {"f": f, "cf": cf, "wr": wr, "t0": time.time(), "n": 0, "base": base}
        self.ui.toast("開始錄影")

    def stop_rec(self):
        if not self.rec:
            return
        r, self.rec = self.rec, None
        r["f"].close()
        r["cf"].close()
        system.own(r["base"] + ".mjpeg")
        system.own(r["base"] + ".csv")
        system.notify()
        self.ui.toast("已存 %s（%d 格）" % (os.path.basename(r["base"]), r["n"]))

    def save_now(self):
        if self.stable is None or self.view.jpeg is None:
            self.ui.toast("還沒有穩定結果")
            return
        res = dict(self.last_res, label=self.stable["label"], conf=self.stable["conf"],
                   votes="%d/%d" % (self.stable["votes"], self.stable["total"]))
        system.save_result(self.view.jpeg, res, "video")
        self.ui.toast("結果已儲存")

    def _auto_save(self, now, jpeg):
        """v3.7.29: a video result goes into 辨識紀錄 like a photo result (source "video"), by itself: when the
        stable result (majority of the full vote window, the herb found in this frame) becomes a class other
        than the one saved last, at most every AUTO_GAP s. Holding the same herb saves it once; taking it
        away for AUTO_RESET frames and showing it again saves it again."""
        res = self.last_res
        if not res or not res.get("found"):
            self.misses += 1
            if self.misses >= AUTO_RESET:
                self.saved_label = None
            return
        self.misses = 0
        s = self.stable
        if (not s or not jpeg or s["total"] < self.smooth.hist.maxlen or 2 * s["votes"] <= s["total"]
                or s["label"] == self.saved_label or now - self.last_save < AUTO_GAP
                or not self.ui.cfg.get("video_autosave", True)):
            return
        # v3.7.30: only a frame that itself says what the vote says, saved with its own label, confidence and
        # top 3 (before: the vote's label over another frame's bars - 「其他 99.9%」 above 「黨參 100%」); and
        # not a hand alone (其他 with a hand in view: the hand, not a result)
        if res.get("label") != s["label"]:
            return
        if res.get("hand") and s["label"] == OTHER:
            self.saved_label = s["label"]
            return
        out = dict(res, votes="%d/%d" % (s["votes"], s["total"]))
        try:
            system.save_result(jpeg, out, "video")
        except OSError:
            return
        self.saved_label, self.last_save = s["label"], now

    def show_list(self):
        self.stop_rec()
        self.clips = system.list_videos()[:5]
        self.mode = "list"
        self.view.stop()

    def start_play(self, path):
        data = open(path, "rb").read()
        frames = hw.split_mjpeg(data)
        if not frames:
            self.ui.toast("影片是空的")
            return
        self.play = {"data": data, "frames": frames, "i": 0, "name": os.path.basename(path), "next": 0}
        self.smooth.reset()
        self.stable = None
        self.mode = "play"

    def back_live(self):
        self.mode = "live"
        self.play = None
        self.smooth.reset()
        self.stable = None
        self.view.start()

    # ---------------- per-frame work
    def process(self, img, jpeg, now):
        rate = max(1, int(self.ui.cfg.get("video_rate", 3)))
        if self.running and now - self.last_rec >= 1.0 / rate:
            self.last_rec = now
            self.last_res = self.ui.recognizer.predict(img)
            self.stable = self.smooth.push(self.last_res)
            self.box = self.boxes.push(self.last_res.get("bbox"))
            r = dict(self.last_res, label=self.stable["label"], conf=self.stable["conf"], bbox=self.box)
            self.ui.remote.publish(r, None, "video")          # at most 2 results / s to the PC
            if self.mode == "live":
                self._auto_save(now, jpeg or self.view.jpeg)
            if self.rec:
                self.rec["wr"].writerow([self.rec["n"], "%.2f" % (now - self.rec["t0"]), self.last_res["label"],
                                         "%.3f" % self.last_res["conf"], self.stable["label"],
                                         "%.3f" % self.stable["conf"]])
            self._panel()
        if self.rec and jpeg:
            self.rec["f"].write(jpeg)
            self.rec["n"] += 1

    def overlay(self):
        if not self.stable:
            return None

        def rec_dot(d, img):
            if self.rec:
                d.ellipse([294, 10, 310, 26], fill=(230, 40, 40))
        return box_overlay(self.ui, self.last_res, self.stable["label"], self.stable["conf"],
                           self.box, rec_dot)

    def tick(self, now):
        if self.mode == "live":
            if self.view.poll():
                self.process(self.view.img, self.view.jpeg, now)
                self.view.show(self.overlay())
        elif self.mode == "play" and self.play and now >= self.play["next"]:
            p = self.play
            s, e = p["frames"][p["i"]]
            jpeg = p["data"][s:e]
            try:
                img = hw.decode_jpeg(jpeg)
            except Exception:
                img = None
            if img is not None:
                self.view.img, self.view.jpeg = img, jpeg
                self.process(img, None, now)
                self.view.show(self.overlay())
            p["i"] = (p["i"] + 1) % len(p["frames"])
            p["next"] = now + 0.12

    # ---------------- drawing
    def _panel(self):
        img = Image.new("RGB", (160, 160), self.ui.theme["panel"])
        self._draw_panel(ImageDraw.Draw(img), 0, 0)
        self.ui.fb.blit(img, 320, 30)
        st = Image.new("RGB", (320, 50), self.ui.theme["bg"])
        self._draw_status(ImageDraw.Draw(st), 0, 0)
        self.ui.fb.blit(st, 0, 270)

    def _draw_panel(self, d, ox, oy):
        th = self.ui.theme
        d.rectangle([ox, oy, ox + 159, oy + 159], fill=th["panel"])
        d.text((ox + 10, oy + 14), "穩定結果", font=self.ui.font(14), fill=th["dim"], anchor="lm")
        if self.stable:
            s = self.stable
            d.text((ox + 80, oy + 60), s["label"], font=fit_text(d, self.ui, s["label"], 30, 150),
                   fill=th["fg"], anchor="mm")
            d.text((ox + 80, oy + 96), "信心 %d%%" % round(s["conf"] * 100), font=self.ui.font(16),
                   fill=th["accent"], anchor="mm")
            d.text((ox + 80, oy + 120), "投票 %d/%d" % (s["votes"], s["total"]), font=self.ui.font(13),
                   fill=th["dim"], anchor="mm")
            last = self.last_res
            d.text((ox + 80, oy + 142), "本格：%s" % last["label"], font=self.ui.font(13), fill=th["dim"], anchor="mm")
        else:
            d.text((ox + 80, oy + 80), "—", font=self.ui.font(30), fill=th["dim"], anchor="mm")

    def _draw_status(self, d, ox, oy):
        th = self.ui.theme
        if self.mode == "play" and self.play:
            p = self.play
            t1 = "播放 %s" % p["name"]
            t2 = "第 %d / %d 格" % (p["i"] + 1, len(p["frames"]))
        else:
            t1 = ("● 錄影中 %d 格" % self.rec["n"]) if self.rec else ("辨識中" if self.running else "已暫停")
            t2 = "FPS %.1f   辨識 %d 次/秒   投票 %d" % (self.view.fps, int(self.ui.cfg.get("video_rate", 3)),
                                                     int(self.ui.cfg.get("vote", 7)))
        d.text((ox + 8, oy + 12), t1, font=fit_text(d, self.ui, t1, 14, 306),
               fill=th["warn"] if self.rec else th["fg"], anchor="lm")
        d.text((ox + 8, oy + 34), t2, font=self.ui.font(13), fill=th["dim"], anchor="lm")

    def render(self, img, d):
        th = self.ui.theme
        if self.mode == "list":
            d.text((240, 50), "選擇要播放的影片（最新 5 部）", font=self.ui.font(16), fill=th["fg"], anchor="mm")
            if not self.clips:
                d.text((240, 160), "還沒有錄影", font=self.ui.font(18), fill=th["dim"], anchor="mm")
            for i, path in enumerate(self.clips):
                n = os.path.getsize(path) // 1024
                b = Button((20, 68 + i * 42, 440, 40), "%s   %d KB" % (os.path.basename(path)[5:-6], n),
                           lambda p=path: self.start_play(p))
                b.size = 15
                self.buttons.append(b)
            self.buttons.append(Button((340, 280, 130, 38), "回即時", self.back_live, "primary"))
            return
        if self.view.img is not None:
            img.paste(self.view.img, (0, 30))
        else:
            self.view.placeholder(d, "等待攝影機畫面…")
        self._draw_panel(d, 320, 30)
        self._draw_status(d, 0, 270)
        if self.mode == "play":
            self.buttons += [
                Button((320, 190, 80, 65), "暫停" if self.running else "辨識", self.toggle_run),
                Button((400, 190, 80, 65), "存結果", self.save_now, "primary"),
                Button((320, 255, 80, 65), "影片", self.show_list),
                Button((400, 255, 80, 65), "回即時", self.back_live),
            ]
        else:
            self.buttons += [
                Button((320, 190, 80, 65), "暫停" if self.running else "開始", self.toggle_run),
                Button((400, 190, 80, 65), "存結果", self.save_now, "primary"),
                Button((320, 255, 80, 65), "停止錄影" if self.rec else "錄影", self.toggle_rec,
                       "danger" if self.rec else "normal"),
                Button((400, 255, 80, 65), "播放", self.show_list),
            ]
            self.buttons[2].size = 15 if self.rec else 18
