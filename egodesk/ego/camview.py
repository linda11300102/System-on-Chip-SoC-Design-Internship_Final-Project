# -*- coding: utf-8 -*-
"""Camera preview helper shared by the camera apps."""
import time

from PIL import ImageDraw

from . import hw


class CamView:
    """pulls new frames from the shared camera and blits them at (x, y)"""

    def __init__(self, ui, x=0, y=30, size=(320, 240)):
        self.ui, self.x, self.y, self.size = ui, x, y, size
        self.last = -1
        self.img = None
        self.jpeg = None
        self.frozen = False
        self.fps = 0.0
        self._n, self._t = 0, time.time()

    def start(self):
        self.ui.cam.start()
        self.last = -1
        self.frozen = False

    def stop(self):
        self.ui.cam.stop()

    def poll(self):
        """returns True when a new frame was decoded into self.img / self.jpeg"""
        now = time.time()
        if now - self._t >= 1.0:
            self.fps, self._n, self._t = self._n / (now - self._t), 0, now
        if self.frozen:
            return False
        jpeg, count = self.ui.cam.latest()
        if jpeg is None or count == self.last:
            return False
        self.last = count
        try:
            self.img = hw.decode_jpeg(jpeg, self.size)
        except Exception:
            return False
        self.jpeg = jpeg
        self._n += 1
        return True

    def show(self, overlay=None):
        if self.img is None:
            return
        img = self.img.copy()
        d = ImageDraw.Draw(img)
        area_overlay(d, img)                  # v3.6.2: where the recognizer looks (herbs outside = not found)
        if overlay:
            overlay(d, img)
        self.ui.fb.blit(img, self.x, self.y)

    def placeholder(self, d, text):
        th = self.ui.theme
        x, y = self.x, self.y
        w, h = self.size
        d.rectangle([x, y, x + w - 1, y + h - 1], fill=(0, 0, 0))
        d.text((x + w // 2, y + h // 2), text, font=self.ui.font(16), fill=th["dim"], anchor="mm")


AREA_COLOUR = (224, 49, 49)


def area_overlay(d, img):
    """red square = model.prepare(): the centre part of the picture the recognizer looks at"""
    from .model import prepare_rect
    l, t, s = prepare_rect(img.size)
    d.rectangle([l, t, l + s - 1, t + s - 1], outline=AREA_COLOUR, width=2)


def label_overlay(ui, text, conf, color=(56, 176, 112)):
    def draw(d, img):
        f = ui.font(20)
        s = "%s %d%%" % (text, round(conf * 100))
        w = int(d.textlength(s, font=f)) + 16
        d.rectangle([4, 4, 4 + w, 34], fill=(0, 0, 0))
        d.rectangle([4, 4, 9, 34], fill=color)
        d.text((14, 19), s, font=f, fill=(255, 255, 255), anchor="lm")
    return draw


def box_overlay(ui, res, label=None, conf=None, box=None, extra=None):
    """v3: draw the herb's bounding box + name on the image the recognizer saw.
    label/conf/box override res (video: the voted label and the smoothed box)."""
    from . import bbox as _bbox

    def draw(d, img):
        if res is None:
            return
        lab = res["label"] if label is None else label
        cf = res["conf"] if conf is None else conf
        b = res.get("bbox") if box is None else box
        if "crop" in res and b is None:                  # v3 result, but no herb found
            f = ui.font(18)
            s = "未偵測到藥材"
            w = int(d.textlength(s, font=f)) + 16
            d.rectangle([4, 4, 4 + w, 32], fill=(0, 0, 0))
            d.text((12, 18), s, font=f, fill=(170, 170, 170), anchor="lm")
        elif len(res.get("objects") or []) > 1:          # several pieces: one box + name each
            l, t, s = res["crop"]
            for o in res["objects"]:
                rect = _bbox.to_screen(o["box"], None, (l, t, s, s))
                colour, prefix = _bbox.style(o["conf"])
                _bbox.draw(d, rect, colour, "%s %d%%" % (o["label"], round(o["conf"] * 100)), font=ui.font(14),
                           width=2)
        elif b is not None:
            l, t, s = res["crop"]
            rect = _bbox.to_screen(b, None, (l, t, s, s))
            colour, prefix = _bbox.style(cf)
            n = res.get("pieces")
            cnt = " ×%d" % n if n else ""                 # v3: number of separate pieces
            _bbox.draw(d, rect, colour, "%s%s%s %d%%" % (prefix, lab, cnt, round(cf * 100)), font=ui.font(16))
        else:                                            # old result without a box
            label_overlay(ui, lab, cf)(d, img)
        if extra:
            extra(d, img)
    return draw


def jpeg_of(img, quality=80):
    import io
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()
