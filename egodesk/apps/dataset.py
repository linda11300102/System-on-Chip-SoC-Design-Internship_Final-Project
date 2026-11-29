# -*- coding: utf-8 -*-
"""
照片管理：瀏覽 training/dataset/ 的訓練照片（縮圖），可勾選後刪除，或移到別的類別。
刪掉模糊、拍錯、標錯的照片後，到「模型訓練」重新訓練，準確率就會回來。
"""
import os
import shutil

from PIL import Image, ImageDraw

from ego import hw, model, system
from ego.app import App
from ego.ui import Button, fit_text

LABELS = list(system.CLASS_DIRS)
COLS, ROWS = 4, 3
TW, TH = 92, 69
GX, GY = 2, 104
FILTERS = [("all", "全部"), ("web", "網路"), ("photo", "照片"), ("video", "影片")]


class DatasetManager(App):
    NAME = "照片管理"
    ICON = "photo"
    COLOR = (200, 110, 150)
    ORDER = 42

    def __init__(self, ui):
        super().__init__(ui)
        self.label = LABELS[0]
        self.filter = "all"
        self.page = 0
        self.files = []
        self.sel = set()
        self.thumbs = {}
        self.armed = False
        self.moving = False
        self.viewing = None
        self.counts = {}

    def open(self):
        self.reload()

    def reload(self):
        d = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS[self.label])
        fs = []
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d), reverse=True):          # newest first
                if fn.lower().endswith(model.IMG_EXT) and (self.filter == "all" or model.source_of(fn) == self.filter):
                    fs.append(os.path.join(d, fn))
        self.files = fs
        self.counts = system.training_counts()
        self.sel &= set(fs)
        self.page = min(self.page, max(0, (len(fs) - 1) // (COLS * ROWS)))
        self.armed = False

    def thumb(self, path, size=(TW, TH)):
        key = (path, size)
        if key not in self.thumbs:
            try:
                im = Image.open(path)
                im.draft("RGB", (size[0] * 2, size[1] * 2))
                im = im.convert("RGB")
                im.thumbnail(size)
                canvas = Image.new("RGB", size, (0, 0, 0))
                canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
                self.thumbs[key] = canvas
            except Exception:
                self.thumbs[key] = Image.new("RGB", size, (60, 20, 20))
            if len(self.thumbs) > 80:
                self.thumbs.pop(next(iter(self.thumbs)))
        return self.thumbs[key]

    # ---------------- actions
    def pick_label(self, lab):
        if self.moving:
            return self.move_to(lab)
        self.label, self.page, self.sel = lab, 0, set()
        self.reload()

    def set_filter(self, f):
        self.filter, self.page = f, 0
        self.reload()

    def page_files(self):
        n = COLS * ROWS
        return self.files[self.page * n:(self.page + 1) * n]

    def toggle(self, path):
        self.armed = False
        self.sel ^= {path}

    def select_page(self):
        pf = set(self.page_files())
        self.sel = self.sel - pf if pf <= self.sel else self.sel | pf

    def delete(self):
        if not self.sel:
            return self.ui.toast("先點縮圖勾選要刪的照片")
        if not self.armed:
            self.armed = True
            return self.ui.toast("再按一次刪除 %d 張" % len(self.sel))
        n = system.move_to_trash(list(self.sel))          # v3.2: recoverable from the web 回收桶
        self.sel.clear()
        self.viewing = None
        self.reload()
        self.ui.toast("已刪除 %d 張，記得重新訓練" % n, 2.5)

    def start_move(self):
        if not self.sel:
            return self.ui.toast("先勾選要移動的照片")
        self.moving = not self.moving
        if self.moving:
            self.ui.toast("點上方類別＝移到那一類")

    def move_to(self, lab):
        dst = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS[lab])
        system.makedirs(dst)
        n = 0
        for p in list(self.sel):
            try:
                target = system.free_path(os.path.join(dst, os.path.basename(p)))   # never overwrite
                shutil.move(p, target)
                system.own(target)
                n += 1
            except OSError:
                pass
        system.notify()
        self.sel.clear()
        self.moving = False
        self.reload()
        self.ui.toast("已移動 %d 張到「%s」" % (n, lab), 2.5)

    def view(self):
        if len(self.sel) == 1:
            self.viewing = next(iter(self.sel))
        elif self.page_files():
            self.viewing = self.page_files()[0]

    def tap(self, x, y):
        if self.viewing:
            return
        if GX <= x < GX + COLS * (TW + 3) and GY <= y < GY + ROWS * (TH + 3):
            c, r = (x - GX) // (TW + 3), (y - GY) // (TH + 3)
            pf = self.page_files()
            i = r * COLS + c
            if i < len(pf):
                self.toggle(pf[i])
                self.dirty = True

    # ---------------- drawing
    def render(self, img, d):
        th = self.ui.theme
        if self.viewing:
            return self.render_view(img, d, th)
        for i, lab in enumerate(LABELS):
            kind = "on" if lab == self.label else "normal"
            if self.moving and lab != self.label:
                kind = "primary"
            b = Button((2 + i * 68, 32, 67, 36), "%s %d" % (lab, self.counts.get(lab, 0)),
                       lambda l=lab: self.pick_label(l), kind)
            b.size = 12
            self.buttons.append(b)
        for i, (k, v) in enumerate(FILTERS):
            b = Button((2 + i * 64, 70, 63, 32), v, lambda k=k: self.set_filter(k), "on" if self.filter == k else "normal")
            b.size = 13
            self.buttons.append(b)
        pages = max(1, (len(self.files) + COLS * ROWS - 1) // (COLS * ROWS))
        s = "%d 張　已選 %d　%d/%d 頁" % (len(self.files), len(self.sel), self.page + 1, pages)
        d.text((262, 86), s, font=fit_text(d, self.ui, s, 13, 216), fill=th["fg"], anchor="lm")
        pf = self.page_files()
        if not pf:
            d.text((190, 210), "這一類沒有照片", font=self.ui.font(16), fill=th["dim"], anchor="mm")
        for i, path in enumerate(pf):
            x = GX + (i % COLS) * (TW + 3)
            y = GY + (i // COLS) * (TH + 3)
            img.paste(self.thumb(path), (x, y))
            src = model.source_of(os.path.basename(path))
            d.rectangle([x, y + TH - 14, x + 26, y + TH - 1], fill=(0, 0, 0))
            d.text((x + 13, y + TH - 7), {"web": "網", "photo": "照", "video": "影"}[src], font=self.ui.font(11),
                   fill=(255, 255, 255), anchor="mm")
            if path in self.sel:
                d.rectangle([x, y, x + TW - 1, y + TH - 1], outline=th["warn"] if self.armed else th["accent"], width=4)
                d.rectangle([x + TW - 22, y + 2, x + TW - 3, y + 21], fill=th["warn"] if self.armed else th["accent"])
                d.line([(x + TW - 18, y + 11), (x + TW - 13, y + 17), (x + TW - 6, y + 5)], fill=(255, 255, 255), width=3)
        bs = [Button((384, 104, 47, 44), "上頁", lambda: setattr(self, "page", (self.page - 1) % pages)),
              Button((432, 104, 47, 44), "下頁", lambda: setattr(self, "page", (self.page + 1) % pages)),
              Button((384, 150, 95, 40), "全選本頁", self.select_page),
              Button((384, 192, 95, 40), "放大檢視", self.view),
              Button((384, 234, 95, 40), "取消移動" if self.moving else "移到…", self.start_move,
                     "primary" if self.moving else "normal"),
              Button((384, 276, 95, 42), "刪除 %d" % len(self.sel) if self.sel else "刪除", self.delete, "danger")]
        for b in bs:
            b.size = 13
        self.buttons += bs

    def render_view(self, img, d, th):
        path = self.viewing
        img.paste(self.thumb(path, (320, 240)), (0, 30))
        d.rectangle([320, 30, 479, 319], fill=th["panel"])
        fn = os.path.basename(path)
        src = model.SOURCES[model.source_of(fn)]
        d.text((400, 56), self.label, font=self.ui.font(22), fill=th["fg"], anchor="mm")
        d.text((400, 84), "來源：" + src, font=self.ui.font(14), fill=th["dim"], anchor="mm")
        d.text((400, 106), fn, font=fit_text(d, self.ui, fn, 11, 150), fill=th["dim"], anchor="mm")
        d.text((8, 290), "放大檢視：可以刪除這張或回到縮圖", font=self.ui.font(13), fill=th["dim"], anchor="lm")
        i = self.files.index(path) if path in self.files else 0

        def go(k):
            if self.files:
                self.viewing = self.files[(i + k) % len(self.files)]
                self.armed = False

        def delete_one():
            self.sel = {path}
            self.delete()
            if self.viewing is None and self.files:
                self.viewing = self.files[min(i, len(self.files) - 1)]

        bs = [Button((324, 130, 76, 56), "上一張", lambda: go(-1)),
              Button((402, 130, 76, 56), "下一張", lambda: go(1)),
              Button((324, 192, 154, 56), "刪除這張", delete_one, "danger"),
              Button((324, 254, 154, 60), "回縮圖", lambda: setattr(self, "viewing", None), "primary")]
        for b in bs:
            b.size = 15
        self.buttons += bs
