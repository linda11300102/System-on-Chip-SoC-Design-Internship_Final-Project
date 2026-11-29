# -*- coding: utf-8 -*-
"""
collect.py - the touch screen's 訓練資料 (training photos) from the web page and MQTT (v3.5)

  preview      the camera's latest picture (320x240) + what the current model sees in it
  shot         1 photo           (prefix cam -> source "photo", like the touch screen)
  burst        10 photos, 0.4 s apart
  video        10 s at 5 per second (prefix vid -> source "video"); "stop" ends it early
  live         即時學習: after every batch retrain model_live (200 iterations), like the touch screen
  undo         last batch -> recycle bin (restorable), retrain if 即時學習 is on
  upload       a picture from the PC: checked, re-encoded as a plain 640 px JPEG (prefix up -> "web")

The camera is shared with the touch screen (ui.cam, reference counted). A web/MQTT preview keeps
it on for 8 s after the last request, then gives it back.
"""
import base64
import binascii
import io
import threading
import time

from PIL import Image

from . import hw, system

LABELS = list(system.CLASS_DIRS)
BURST_N, BURST_GAP = 10, 0.4
VIDEO_SECS, VIDEO_FPS = 10, 5
LEASE = 8.0
MAX_UPLOAD = 1536 * 1024               # bytes of picture (base64 makes the request ~2 MB)
MAX_PIXELS = 40_000_000                # bigger "pictures" are refused before decoding (bombs)
UPLOAD_FORMATS = ("JPEG", "PNG", "WEBP", "BMP", "GIF")


class Collector:
    def __init__(self, ui, ui_call, log):
        self.ui, self.ui_call, self.log = ui, ui_call, log
        self.lock = threading.Lock()
        self.busy = None                # None | "burst" | "video"
        self.left = 0
        self.until = 0
        self.stop_flag = False
        self.label = LABELS[0]
        self.last_batch, self.last_label, self.last_what = [], None, ""
        self.msg = ""
        self.lease_until = 0
        self.cam_on = False
        self.pred, self.pred_time, self.pred_count = None, 0, -1
        self.good_frames, self.bad_frames, self.last_bad = 0, 0, None
        threading.Thread(target=self._lease_loop, daemon=True, name="collect-lease").start()

    # ------------------------------------------------------------ camera
    @property
    def cam(self):
        return getattr(self.ui, "cam", None)

    def _want_camera(self):
        cam = self.cam
        if cam is None or not cam.present:
            raise ValueError("板子上沒有攝影機（/dev/video0）")
        self.lease_until = time.time() + LEASE
        if not self.cam_on:
            self.cam_on = True
            self.ui.remote.q.append(cam.start)          # camera on/off in the GUI thread

    def _lease_loop(self):
        while True:
            time.sleep(1.0)
            if self.cam_on and not self.busy and time.time() > self.lease_until:
                self.cam_on = False
                self.ui.remote.q.append(self.cam.stop)

    def _latest(self, newer_than=-1, wait=2.0):
        """(jpeg, count, 320x240 picture) of a frame newer than `newer_than` that really decodes.
        v3.5.3: a USB camera now and then sends a broken frame (cut short, bad data). The touch
        screen always skipped those; the web page / MQTT showed 伺服器錯誤：OSError and could even
        save one as a training photo. Now a broken frame is counted and the next one is used."""
        end = time.time() + wait
        tried = newer_than
        while True:
            jpeg, count = self.cam.latest()
            if jpeg is not None and count != tried:
                tried = count
                try:
                    img = hw.decode_jpeg(jpeg, (320, 240))
                    self.good_frames += 1
                    return jpeg, count, img
                except Exception:
                    self.bad_frames += 1
                    self.last_bad = time.strftime("%H:%M:%S")
            if time.time() > end:
                if self.cam.error:
                    raise ValueError("攝影機沒有畫面（%s）" % self.cam.error)
                if tried != newer_than:
                    raise ValueError("攝影機送來的畫面都是壞的（%d 秒內沒有一張解得開）。請檢查 USB 線、插頭，"
                                     "或攝影機的供電是否不足" % wait)
                raise ValueError("攝影機沒有畫面（等了 %d 秒）" % wait)
            time.sleep(0.03)

    def frame(self):
        """small JPEG for the preview"""
        self._want_camera()
        _, _, im = self._latest(wait=3.0)
        b = io.BytesIO()
        im.save(b, "JPEG", quality=72)
        return b.getvalue()

    def _predict(self):
        """what the current model sees in the latest frame (at most once a second, GUI thread)"""
        rec = getattr(self.ui, "recognizer", None)
        if rec is None or not self.cam_on or time.time() - self.pred_time < 1.0:
            return self.pred
        try:
            jpeg, count = self.cam.latest()
            if jpeg is None or count == self.pred_count:
                return self.pred
            try:
                img = hw.decode_jpeg(jpeg, (320, 240))
            except Exception:                  # broken frame: keep the last answer, try the next one
                return self.pred
            r = self.ui_call(lambda: rec.predict(img), 3.0)
            self.pred = {"label": r.get("label"), "conf": r.get("conf"), "found": bool(r.get("found")),
                         "model": r.get("model")}
            self.pred_time, self.pred_count = time.time(), count
        except Exception:
            pass
        return self.pred

    # ------------------------------------------------------------ status
    def status(self):
        tr = getattr(self.ui, "trainer", None)
        return {"labels": LABELS, "label": self.label, "counts": system.training_counts(),
                "busy": self.busy, "left": self.left,
                "seconds_left": max(0, round(self.until - time.time(), 1)) if self.busy == "video" else 0,
                "live": bool(self.ui.cfg.get("live_learning", True)), "last_batch": len(self.last_batch),
                "last_label": self.last_label, "last_what": self.last_what, "msg": self.msg,
                "camera": bool(self.cam is not None and self.cam.present), "camera_on": self.cam_on,
                "pred": self._predict(), "train_busy": getattr(tr, "busy", None) if tr else None,
                "burst_n": BURST_N, "video_secs": VIDEO_SECS,
                "frames": {"good": self.good_frames, "bad": self.bad_frames, "last_bad": self.last_bad},
                "camera_controls": dict(getattr(self.cam, "control_result", {}) or {}),
                "camera_settings": dict(getattr(self.cam, "controls", {}) or {}),
                "camera_actual": dict(getattr(self.cam, "control_actual", {}) or {})}

    # ------------------------------------------------------------ actions
    def act(self, b):
        action = b.get("action")
        if not isinstance(action, str):
            raise ValueError("action 要是文字")
        if action == "live":
            on = b.get("on")
            if not isinstance(on, bool):
                raise ValueError("on 要是 true 或 false")
            self.ui.cfg["live_learning"] = on
            self.ui.cfg.save()
            return "即時學習 " + ("開" if on else "關")
        if action == "stop":
            if self.busy:
                self.stop_flag = True
                return "已要求停止"
            return "沒有在拍"
        if action == "undo":
            return self._undo()
        if action not in ("shot", "burst", "video"):
            raise ValueError("不支援的動作")
        label = b.get("label")
        if not isinstance(label, str) or label not in system.CLASS_DIRS:
            raise ValueError("類別不對")
        with self.lock:
            if self.busy:
                raise ValueError("正在%s，請等它拍完或按停止" % ("連拍" if self.busy == "burst" else "錄影擷取"))
            self._want_camera()
            self.label, self.stop_flag, self.msg = label, False, ""
            if action == "shot":
                jpeg, _, _ = self._latest(wait=3.0)
                name = self._save(jpeg, "cam")
                self._done([name], "拍攝 1 張")
                return "已拍 1 張：%s" % label
            self.busy = action
            self.left = BURST_N if action == "burst" else 0
            self.until = time.time() + VIDEO_SECS if action == "video" else 0
        threading.Thread(target=self._burst if action == "burst" else self._video, daemon=True).start()
        return "開始連拍 %d 張" % BURST_N if action == "burst" else "開始錄影擷取 %d 秒" % VIDEO_SECS

    def _save(self, jpeg, prefix):
        import os
        return os.path.basename(system.save_training(jpeg, self.label, prefix))   # names only, no board paths

    def _burst(self):
        names, count = [], -1
        try:
            while self.left > 0 and not self.stop_flag:
                self.lease_until = time.time() + LEASE
                jpeg, count, _ = self._latest(count, 3.0)
                names.append(self._save(jpeg, "cam"))
                self.left -= 1
                if self.left:
                    time.sleep(BURST_GAP)
        except Exception as e:
            self.msg = "連拍中斷：%s" % e
        finally:
            self._finish(names, "連拍")

    def _video(self):
        names, count = [], -1
        try:
            while time.time() < self.until and not self.stop_flag:
                self.lease_until = time.time() + LEASE
                t0 = time.time()
                jpeg, count, _ = self._latest(count, 3.0)
                names.append(self._save(jpeg, "vid"))
                time.sleep(max(0.0, 1.0 / VIDEO_FPS - (time.time() - t0)))
        except Exception as e:
            self.msg = "錄影擷取中斷：%s" % e
        finally:
            self._finish(names, "錄影擷取")

    def _finish(self, names, what):
        with self.lock:
            self.busy, self.left, self.until = None, 0, 0
            self.lease_until = time.time() + LEASE
            if names:
                self._done(names, "%s %d 張" % (what, len(names)))

    def _done(self, names, what):
        self.last_batch, self.last_label, self.last_what = names, self.label, what
        self.log("遠端拍訓練照片", self.label, len(names), what)
        msg = "%s：%s 共 %d 張" % (what, self.label, system.training_counts().get(self.label, 0))
        if self.ui.cfg.get("live_learning", True):
            msg += self._retrain()
        self.msg = msg

    def _retrain(self):
        tr = getattr(self.ui, "trainer", None)
        if tr is None or tr.busy:
            return "（訓練器忙碌，這批沒有即時學習）" if tr else ""
        try:
            self.ui_call(lambda: tr.train(slot="model_live", epochs=200), 3.0)
            return "，即時學習中…"
        except Exception:
            return ""

    def _undo(self):
        with self.lock:
            if self.busy:
                raise ValueError("正在拍，不能復原")
            if not self.last_batch:
                raise ValueError("沒有可以復原的一批")
            import os
            paths = []
            for n in self.last_batch:            # wherever the photo is now (it may have been moved)
                for sub in system.CLASS_DIRS.values():
                    for p in (os.path.join(system.DIRS["dataset"], sub, n),
                              os.path.join(system.DIRS["dataset"], sub, "_disabled", n)):
                        if os.path.isfile(p):
                            paths.append(p)
            n = system.move_to_trash(paths)
            self.log("復原上一批", self.last_label, n, self.last_what)
            self.last_batch, self.last_what = [], ""
            msg = "已把上一批 %d 張移到回收桶" % n
            if self.ui.cfg.get("live_learning", True):
                msg += self._retrain().replace("即時學習中", "重新訓練中")
            self.msg = msg
            return msg


# ------------------------------------------------------------ upload from the PC
def upload(label, b64):
    """picture from the PC -> checked -> plain 640 px JPEG in the training photos. Returns the name."""
    if not isinstance(label, str) or label not in system.CLASS_DIRS:
        raise ValueError("類別不對")
    if not isinstance(b64, str) or not b64:
        raise ValueError("沒有照片內容")
    if len(b64) > MAX_UPLOAD * 4 // 3 + 4:
        raise ValueError("照片太大（最多 %.1f MB）" % (MAX_UPLOAD / 1048576))
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("照片內容不是 base64")
    try:
        im = Image.open(io.BytesIO(raw))
        if im.format not in UPLOAD_FORMATS:
            raise ValueError("只接受 JPEG、PNG、WEBP、BMP、GIF 照片")
        w, h = im.size
        if w < 32 or h < 32 or w * h > MAX_PIXELS:
            raise ValueError("照片大小不合理（%d×%d）" % (w, h))
        if im.format == "JPEG":
            im.draft("RGB", (1280, 1280))
        im = im.convert("RGB")                 # decodes; anything after the picture data is dropped
        im.thumbnail((640, 640))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=88)      # a fresh, plain JPEG (no metadata, no extra bytes)
    except ValueError:
        raise
    except Exception:
        raise ValueError("看不懂這個檔案，不是照片")
    import os
    return os.path.basename(system.save_training(out.getvalue(), label, "up"))
