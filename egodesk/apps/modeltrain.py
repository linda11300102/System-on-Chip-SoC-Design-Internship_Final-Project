# -*- coding: utf-8 -*-
"""
模型訓練（三個分頁）
  資料集  選要用哪些訓練來源（網路／照片／影片）和哪些類別；匯入 SD 卡照片
  訓練    設定迭代次數 → 開始訓練（產生新模型）／繼續訓練（目前模型再多迭代）／停止
          即時畫出每 10 次迭代的 loss、訓練準確率、驗證準確率
  模型    所有訓練過的模型清單；點選後「使用此模型」就拿它來辨識，也可刪除
"""
import time

from ego import model, system
from ego.app import App
from ego.ui import Button, fit_text

TABS = [("data", "資料集"), ("train", "訓練"), ("models", "模型")]
ROWS = 4


def pct(v):
    return "--" if v is None else "%d%%" % round(v * 100)


class ModelTrain(App):
    NAME = "模型訓練"
    ICON = "model"
    COLOR = (40, 140, 120)
    ORDER = 45

    def __init__(self, ui):
        super().__init__(ui)
        self.tab = "data"
        self.counts = {}
        self.sel = None
        self.page = 0
        self.armed = None
        self.was_busy = False
        self.next_draw = 0

    def open(self):
        self.refresh()
        self.sel = self.ui.recognizer.active_slot()

    def refresh(self):
        self.counts = model.dataset_counts()

    @property
    def tr(self):
        return self.ui.trainer

    # ---------------- dataset actions
    def toggle_source(self, src):
        cur = self.tr.sources()
        cur = [s for s in cur if s != src] if src in cur else cur + [src]
        if not cur:
            return self.ui.toast("至少要選一種來源")
        self.ui.cfg["train_sources"] = [s for s in model.SOURCES if s in cur]
        self.ui.cfg.save()

    def toggle_class(self, lab):
        cur = self.tr.classes()
        cur = [c for c in cur if c != lab] if lab in cur else cur + [lab]
        self.ui.cfg["train_classes"] = [c for c in system.CLASS_DIRS if c in cur]
        self.ui.cfg.save()

    def selected_total(self):
        srcs, cls = self.tr.sources(), self.tr.classes()
        return sum(n for lab in cls for s, n in self.counts.get(lab, {}).items() if s in srcs)

    # ---------------- training actions
    def cycle_epochs(self):
        ch = model.EPOCH_CHOICES
        cur = self.tr.epochs()
        self.ui.cfg["epochs"] = ch[(ch.index(cur) + 1) % len(ch)] if cur in ch else ch[1]
        self.ui.cfg.save()

    def start_new(self):
        self.tr.msg = ""
        self.tr.train()

    def continue_train(self):
        slot = self.ui.recognizer.active_slot()
        if not slot:
            return self.ui.toast("先訓練或選一個模型")
        self.tr.msg = ""
        self.tr.train(resume=slot)

    # ---------------- model actions
    def use_selected(self):
        if self.sel:
            self.ui.recognizer.use(self.sel)
            self.ui.toast("辨識改用這個模型")

    def use_demo(self):
        self.ui.recognizer.use(None)
        self.ui.toast("辨識改用示範（顏色）")

    def delete_selected(self):
        if not self.sel:
            return
        if self.armed != self.sel:
            self.armed = self.sel
            return self.ui.toast("再按一次「刪除」確認")
        if self.sel == self.ui.recognizer.active_slot():
            self.ui.recognizer.use(None)
        model.delete_model(self.sel)
        self.sel, self.armed = None, None
        self.ui.recognizer.reload()
        self.ui.toast("已刪除")

    # ---------------- loop
    def tick(self, now):
        busy = self.tr.busy
        if busy and now >= self.next_draw:
            self.next_draw = now + (0.7 if self.tab == "train" else 1.5)
            self.dirty = True
        if self.was_busy and not busy:
            self.refresh()
            self.sel = self.ui.recognizer.active_slot()
            self.dirty = True
            if self.tr.msg:
                self.ui.toast(self.tr.msg, 3)
        self.was_busy = bool(busy)

    # ---------------- drawing
    def render(self, img, d):
        th = self.ui.theme
        for i, (k, lab) in enumerate(TABS):
            b = Button((2 + i * 159, 32, 158, 36), lab, lambda k=k: setattr(self, "tab", k),
                       "on" if self.tab == k else "normal")
            b.size = 16
            self.buttons.append(b)
        getattr(self, "render_" + self.tab)(img, d, th)

    def _busy_line(self, d, th, y):
        if not self.tr.busy:
            return False
        stage, i, n = self.tr.progress
        txt = "%s中… %s %d/%d" % ({"import": "匯入", "train": "訓練"}.get(self.tr.busy, ""), stage or "", i, n)
        d.text((8, y), txt, font=self.ui.font(13), fill=th["fg"], anchor="lm")
        d.rectangle([8, y + 9, 300, y + 15], outline=th["line"])
        if n:
            d.rectangle([9, y + 10, 9 + int(290 * i / n), y + 14], fill=th["accent"])
        return True

    # ---- tab 1: dataset
    def render_data(self, img, d, th):
        srcs, cls = self.tr.sources(), self.tr.classes()
        heads = [("網路", 150), ("照片", 196), ("影片", 242), ("合計", 290)]
        d.text((8, 82), "類別（點選要訓練的）", font=self.ui.font(12), fill=th["dim"], anchor="lm")
        for t, x in heads:
            key = [k for k, v in model.SOURCES.items() if v == t]
            on = (not key) or key[0] in srcs
            d.text((x, 82), t, font=self.ui.font(12), fill=th["accent"] if on and key else th["dim"], anchor="mm")
        for r, lab in enumerate(system.CLASS_DIRS):
            y = 94 + r * 27                         # 7 classes fit above the status line
            c = self.counts.get(lab, {})
            b = Button((4, y, 112, 27), lab, lambda l=lab: self.toggle_class(l), "on" if lab in cls else "normal")
            b.size = 15
            self.buttons.append(b)
            tot = 0
            for k, x in (("web", 150), ("photo", 196), ("video", 242)):
                n = c.get(k, 0)
                use = k in srcs and lab in cls
                tot += n if use else 0
                d.text((x, y + 13), str(n), font=self.ui.font(14), fill=th["fg"] if use else th["dim"], anchor="mm")
            d.text((290, y + 13), str(tot), font=self.ui.font(14), fill=th["accent"] if tot >= 5 else th["warn"],
                   anchor="mm")
        if not self._busy_line(d, th, 292):
            s = "已選 %d 類、%d 張　來源：%s" % (len(cls), self.selected_total(), model.slot_label(srcs))
            d.text((8, 290), s, font=fit_text(d, self.ui, s, 13, 300), fill=th["fg"], anchor="lm")
            d.text((8, 310), "每類至少 5 張（建議 30 張以上）", font=self.ui.font(11), fill=th["dim"], anchor="lm")
        tot_src = {k: sum(self.counts.get(l, {}).get(k, 0) for l in system.CLASS_DIRS) for k in model.SOURCES}
        for i, (k, v) in enumerate(model.SOURCES.items()):
            b = Button((308, 74 + i * 46, 170, 44), "%s　%d 張" % (v, tot_src[k]), lambda k=k: self.toggle_source(k),
                       "on" if k in srcs else "normal")
            b.size = 15
            self.buttons.append(b)
        busy = self.tr.busy is not None
        for b in (Button((308, 214, 170, 50), "匯入 SD 照片", self.tr.import_sd, enabled=not busy),
                  Button((308, 268, 84, 50), "拍攝", lambda: self.ui.open("訓練資料")),
                  Button((394, 268, 84, 50), "管理照片", lambda: self.ui.open("照片管理"))):
            b.size = 15
            self.buttons.append(b)

    # ---- tab 2: training with live curves
    def render_train(self, img, d, th):
        job = self.tr.job
        hist = job.hist if job else (self.tr.last or self.ui.recognizer.info or {}).get("history", [])
        x0, y0, x1, y1 = 34, 76, 300, 228
        d.rectangle([x0, y0, x1, y1], outline=th["line"])
        for f in (0.25, 0.5, 0.75):
            yy = y1 - int((y1 - y0) * f)
            d.line([x0, yy, x1, yy], fill=th["panel"])
            d.text((x0 - 4, yy), "%d" % (f * 100), font=self.ui.font(10), fill=th["dim"], anchor="rm")
        d.text((x0 - 4, y0 + 6), "100", font=self.ui.font(10), fill=th["dim"], anchor="rm")
        if len(hist) >= 1:
            its = [h[0] for h in hist]
            lo, hi = min(its), max(its)
            span = max(1, hi - lo)
            lmax = max([h[1] for h in hist if h[1] is not None] + [1e-6])

            def pts(idx, scale=1.0):
                out = []
                for h in hist:
                    if h[idx] is None:
                        continue
                    x = x0 + int((h[0] - lo) / span * (x1 - x0)) if span else x0
                    y = y1 - int(min(1.0, h[idx] / scale) * (y1 - y0))
                    out.append((x, y))
                return out
            for idx, col, sc in ((1, (240, 150, 50), lmax), (2, (90, 150, 240), 1.0), (3, th["accent"], 1.0)):
                p = pts(idx, sc)
                if len(p) >= 2:
                    d.line(p, fill=col, width=2)
                elif p:
                    d.ellipse([p[0][0] - 2, p[0][1] - 2, p[0][0] + 2, p[0][1] + 2], fill=col)
            d.text((x1, y1 + 10), str(hi), font=self.ui.font(10), fill=th["dim"], anchor="rm")
            d.text((x0, y1 + 10), str(lo), font=self.ui.font(10), fill=th["dim"], anchor="lm")
        else:
            d.text(((x0 + x1) // 2, (y0 + y1) // 2), "按「開始訓練」", font=self.ui.font(15), fill=th["dim"], anchor="mm")
        for i, (t, col) in enumerate((("loss", (240, 150, 50)), ("訓練", (90, 150, 240)), ("驗證", th["accent"]))):
            d.rectangle([x0 + 70 + i * 66, y1 + 6, x0 + 80 + i * 66, y1 + 14], fill=col)
            d.text((x0 + 84 + i * 66, y1 + 10), t, font=self.ui.font(11), fill=th["dim"], anchor="lm")
        last = hist[-1] if hist else None
        if job:
            s1 = "迭代 %d / %d" % (job.i, job.n) if job.stage == "迭代" else "%s %d / %d" % (job.stage, job.i, job.n)
        else:
            s1 = "迭代 %d" % last[0] if last else "還沒有訓練紀錄"
        if last:
            s1 += "　loss %.3f" % last[1]
        d.text((8, 262), s1, font=fit_text(d, self.ui, s1, 15, 300), fill=th["fg"], anchor="lm")
        if last:
            s2 = "訓練準確率 %s　驗證準確率 %s" % (pct(last[2]), pct(last[3]))
            d.text((8, 284), s2, font=self.ui.font(14), fill=th["accent"], anchor="lm")
        msg = self.tr.msg or "資料集：%s" % model.slot_label(self.tr.sources())
        d.text((8, 306), msg, font=fit_text(d, self.ui, msg, 12, 300), fill=th["dim"], anchor="lm")
        busy = self.tr.busy is not None
        bs = [Button((308, 74, 170, 44), "迭代次數 %d" % self.tr.epochs(), self.cycle_epochs, enabled=not busy),
              Button((308, 122, 170, 56), "開始訓練（新模型）", self.start_new, "primary", enabled=not busy),
              Button((308, 182, 170, 46), "繼續訓練 +%d" % self.tr.epochs(), self.continue_train, enabled=not busy),
              Button((308, 232, 170, 44), "停止", self.tr.stop, "danger" if busy else "normal", enabled=busy)]
        for b in bs:
            b.size = 14
        self.buttons += bs
        cur = self.ui.recognizer.name
        d.text((393, 296), "使用中：", font=self.ui.font(11), fill=th["dim"], anchor="mm")
        d.text((393, 311), cur, font=fit_text(d, self.ui, cur, 11, 168), fill=th["fg"], anchor="mm")

    # ---- tab 3: model list
    def render_models(self, img, d, th):
        ms = model.list_models()
        active = self.ui.recognizer.active_slot()
        pages = max(1, (len(ms) + ROWS - 1) // ROWS)
        self.page %= pages
        if not ms:
            d.text((150, 170), "還沒有模型", font=self.ui.font(18), fill=th["dim"], anchor="mm")
        for r in range(ROWS):
            i = self.page * ROWS + r
            if i >= len(ms):
                break
            slot, info = ms[i]
            y = 74 + r * 56
            on = slot == active
            sel = slot == self.sel
            d.rounded_rectangle([4, y, 302, y + 52], radius=8, fill=th["accent"] if on else th["panel"],
                                outline=(255, 255, 255) if sel else th["line"], width=3 if sel else 1)
            col = (255, 255, 255) if on else th["fg"]
            name = ("★ " if on else "") + ("即時學習　" if slot == "model_live" else "") + \
                model.slot_label(info.get("sources", [])) + "　%d 類" % len(info.get("classes", [])) + \
                ("" if info.get("feat_ver") == model.FEAT_VER else "（舊版特徵，請重訓）")
            d.text((12, y + 15), name, font=fit_text(d, self.ui, name, 15, 284), fill=col, anchor="lm")
            s2 = "%s　迭代 %s　驗證 %s" % (info.get("time", "")[5:16], info.get("epochs", "-"), pct(info.get("val_acc")))
            d.text((12, y + 38), s2, font=fit_text(d, self.ui, s2, 12, 284), fill=col if on else th["dim"], anchor="lm")
            b = Button((4, y, 298, 52), "", lambda s=slot: setattr(self, "sel", s))
            b.invisible = True
            self.buttons.append(b)
        d.text((150, 304), "★ = 辨識使用中　第 %d/%d 頁" % (self.page + 1, pages), font=self.ui.font(12),
               fill=th["dim"], anchor="mm")
        bs = [Button((308, 74, 84, 40), "上頁", lambda: setattr(self, "page", (self.page - 1) % pages)),
              Button((394, 74, 84, 40), "下頁", lambda: setattr(self, "page", (self.page + 1) % pages)),
              Button((308, 120, 170, 60), "使用此模型", self.use_selected, "primary", enabled=bool(self.sel)),
              Button((308, 186, 170, 44), "刪除", self.delete_selected, "danger" if self.armed else "normal",
                     enabled=bool(self.sel) and not self.tr.busy),
              Button((308, 236, 170, 44), "改用示範", self.use_demo)]
        for b in bs:
            b.size = 15
        self.buttons += bs
        if self.sel:
            info = model.load_info(self.sel) or {}
            per = info.get("per_class") or {}
            s = "　".join("%s%s" % (k, pct(v)) for k, v in per.items())
            if s:
                d.text((393, 296), "各類驗證", font=self.ui.font(11), fill=th["dim"], anchor="mm")
                d.text((393, 311), s, font=fit_text(d, self.ui, s, 11, 168), fill=th["fg"], anchor="mm")
