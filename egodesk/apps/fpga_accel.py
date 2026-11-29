# -*- coding: utf-8 -*-
"""
FPGA 加速：
  加速分頁   flower_feat IP 狀態、加速開關、效能測試（ARM vs FPGA）、一致性驗證
  作業3分頁  led_irq_ctrl 驅動（字元裝置 + ISR + 裝置樹 overlay）：按 BTNC 計數、控制 LED0/LED1
"""
import glob
import os
import subprocess
import threading
import time

import numpy as np
from PIL import Image

from ego import fpga, model, system
from ego.app import App
from ego.ui import Button, fit_text

LEDIRQ_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ledirq")
MODE_FILE = "/sys/class/flower_feat/flower_feat/mode"     # v3 driver: cpu | dma


def set_mode(m):
    try:
        with open(MODE_FILE, "w") as f:
            f.write(m)
        return True
    except OSError:
        return False


def proc_irq(name):
    try:
        for line in open("/proc/interrupts"):
            if name in line:
                p = line.split()
                return sum(int(x) for x in p[1:3] if x.isdigit()), p[0].rstrip(":")
    except OSError:
        pass
    return None, None


class FpgaAccel(App):
    NAME = "FPGA 加速"
    ICON = "chip"
    COLOR = (230, 120, 30)
    ORDER = 75

    def __init__(self, ui):
        super().__init__(ui)
        self.tab = "accel"
        self.bench = None          # result dict
        self.busy = False
        self.msg = ""
        # assignment 3
        self.led_fd = None
        self.leds = 0
        self.presses = 0
        self.last_press = ""
        self.next_poll = 0

    def open(self):
        self.msg = ""
        if self.tab == "hw3":
            self.open_led()

    def close(self):
        self.close_led()

    # ================================================================ accel tab
    def toggle_hw(self):
        model.USE_HW = not model.USE_HW
        self.ui.cfg["fpga"] = model.USE_HW
        self.ui.cfg.save()
        self.ui.toast("FPGA 加速 " + ("開" if model.USE_HW else "關"))

    def test_images(self, n):
        allf = [p for _, p in model.dataset_files()]
        files = allf[::max(1, len(allf) // n)][:n] if allf else []
        imgs = []
        for p in files:
            try:
                imgs.append(model.prepare(model.load_image(p)))
            except Exception:
                pass
        rng = np.random.default_rng(0)
        while len(imgs) < n:
            imgs.append(Image.fromarray(rng.integers(0, 256, (128, 128, 3), dtype=np.uint8)))
        return imgs

    def run_bench(self):
        if self.busy:
            return
        if not model.hw().available:
            self.ui.toast("找不到 /dev/flower_feat（需要新的 BOOT.BIN）")
            return
        self.busy, self.msg = True, "測試中…"

        def work():
            try:
                imgs = self.test_images(20)
                arrs = [np.asarray(im, np.uint8) for im in imgs]
                ok = sum(int(np.array_equal(model.hw().counts(a), model._feat.counts(a))) for a in arrs)
                t = time.perf_counter()
                for a in arrs[:10]:
                    model._feat.counts(a)
                sw = (time.perf_counter() - t) / 10 * 1000
                def timed():
                    t = time.perf_counter()
                    for a in arrs[:10]:
                        model.hw().counts(a)
                    return (time.perf_counter() - t) / 10 * 1000
                dma = None
                if set_mode("cpu"):                       # v3: ARM copies the pixels ...
                    hw = timed()
                    set_mode("dma")                       # ... vs the AXI DMA
                    dma = timed()
                    ok += sum(int(np.array_equal(model.hw().counts(a), model._feat.counts(a))) for a in arrs)
                else:
                    hw = timed()
                st = model.hw().stats()
                self.bench = {"sw": sw, "hw": hw, "dma": dma, "ok": ok,
                              "n": len(arrs) * (2 if dma is not None else 1),
                              "drv_us": int(st.get("last_us", "0") or 0)}
                self.msg = "完成：結果一致 %d/%d" % (ok, len(arrs))
            except Exception as e:
                self.msg = "錯誤：%s" % e
            self.busy = False
            self.dirty = True
        threading.Thread(target=work, daemon=True).start()

    def render_accel(self, img, d, th):
        hw = model.hw()
        avail = hw.available
        st = hw.stats() if avail else {}
        irqs, irqno = proc_irq("flower_feat")
        rows = [
            ("驅動", "/dev/flower_feat " + ("OK" if avail else "沒有") +
             ("（%s）" % open(MODE_FILE).read().strip().upper() if os.path.exists(MODE_FILE) else "")),
            ("IP 版本", st.get("version", "--")),
            ("中斷", "GIC %s，%s 次" % (irqno or "--", irqs if irqs is not None else "--")),
            ("已執行", "%s 張" % st.get("runs", "0")),
            ("特徵計算", "FPGA（PL）" if model.hw_ready() else "ARM（numpy）"),
        ]
        if not avail:
            rows.append(("說明", "要更新 BOOT.BIN（含 flower_feat）"))
        for i, (k, v) in enumerate(rows):
            y = 84 + i * 24
            d.text((10, y), k, font=self.ui.font(14), fill=th["dim"], anchor="lm")
            d.text((92, y), v, font=fit_text(d, self.ui, v, 14, 210), fill=th["fg"], anchor="lm")
        b = self.bench
        if b:
            y0 = 214
            bars = [("ARM", b["sw"], th["warn"]), ("CPU 搬", b["hw"], th["accent"])]
            if b.get("dma") is not None:
                bars.append(("DMA", b["dma"], (60, 200, 120)))
            mx = max(v for _, v, _ in bars) or 1e-3
            for i, (lab, v, col) in enumerate(bars):
                y = y0 + i * 22
                d.text((10, y), lab, font=self.ui.font(13), fill=th["fg"], anchor="lm")
                d.rectangle([62, y - 7, 62 + int(164 * v / mx), y + 7], fill=col)
                d.text((232, y), "%.2f ms" % v, font=self.ui.font(13), fill=th["fg"], anchor="lm")
            sp = b["sw"] / max(min(v for _, v, _ in bars[1:]), 1e-6)
            s = "加速 %.1f 倍　一致 %d/%d　PL+驅動 %d us" % (sp, b["ok"], b["n"], b["drv_us"])
            d.text((10, y0 + 68), s, font=fit_text(d, self.ui, s, 13, 296), fill=th["accent"], anchor="lm")
        else:
            d.text((10, 250), self.msg or "按「效能測試」比較 ARM 與 FPGA", font=self.ui.font(13),
                   fill=th["dim"], anchor="lm")
        if self.msg and b:
            d.text((10, 308), self.msg, font=fit_text(d, self.ui, self.msg, 12, 296), fill=th["dim"], anchor="lm")
        bs = [Button((308, 74, 170, 60), "FPGA 加速 " + ("開" if model.USE_HW else "關"), self.toggle_hw,
                     "on" if model.USE_HW else "normal"),
              Button((308, 140, 170, 60), "測試中…" if self.busy else "效能測試＋驗證", self.run_bench, "primary",
                     enabled=not self.busy),
              Button((308, 206, 170, 50), "重新開啟驅動", self.reopen)]
        for x in bs:
            x.size = 15
        self.buttons += bs
        d.text((393, 288), "特徵：HSV 直方圖、RGB 統計", font=self.ui.font(11), fill=th["dim"], anchor="mm")
        d.text((393, 304), "LBP 紋理、梯度方向（236 維）", font=self.ui.font(11), fill=th["dim"], anchor="mm")

    def reopen(self):
        hw = model.hw()
        hw.fd = None
        hw.open()
        self.ui.toast("驅動：" + ("已開啟" if hw.available else (hw.error or "找不到")))

    # ================================================================ assignment 3 tab
    def run_script(self, name):
        path = os.path.join(LEDIRQ_DIR, name)
        try:
            out = subprocess.run(["sh", path], capture_output=True, text=True, timeout=15)
            txt = (out.stdout + out.stderr).strip().splitlines()
            self.msg = txt[-1] if txt else "ok"
        except Exception as e:
            self.msg = "錯誤：%s" % e

    def load_led(self):
        self.run_script("load_ledirq.sh")
        self.open_led()

    def unload_led(self):
        self.close_led()
        self.run_script("unload_ledirq.sh")

    def open_led(self):
        if self.led_fd is None and os.path.exists("/dev/ledirq"):
            try:
                self.led_fd = os.open("/dev/ledirq", os.O_RDWR | os.O_NONBLOCK)
            except OSError as e:
                self.msg = str(e)

    def close_led(self):
        if self.led_fd is not None:
            try:
                os.close(self.led_fd)
            except OSError:
                pass
            self.led_fd = None

    def set_led(self, bit):
        self.leds ^= bit
        if self.led_fd is not None:
            try:
                os.write(self.led_fd, b"%d" % self.leds)
            except OSError as e:
                self.msg = str(e)

    def tick(self, now):
        if self.tab != "hw3" or now < self.next_poll:
            return
        self.next_poll = now + 0.1
        if self.led_fd is None:
            return
        try:
            data = os.read(self.led_fd, 64)
        except BlockingIOError:
            return
        except OSError:
            return
        if data:
            self.presses += data.count(b"\n")
            self.last_press = data.decode(errors="replace").strip().splitlines()[-1]
            self.dirty = True

    def render_hw3(self, img, d, th):
        exists = os.path.exists("/dev/ledirq")
        irqs, irqno = proc_irq("ledirq")
        rows = [("驅動", "/dev/ledirq " + ("OK" if exists else "未載入")),
                ("中斷", "GIC %s，%s 次" % (irqno or "--", irqs if irqs is not None else "--")),
                ("裝置樹", "led-irq-ctrl@40000000" if os.path.isdir(
                    "/proc/device-tree/axi/led-irq-ctrl@40000000") else "沒有節點")]
        for i, (k, v) in enumerate(rows):
            y = 84 + i * 24
            d.text((10, y), k, font=self.ui.font(14), fill=th["dim"], anchor="lm")
            d.text((80, y), v, font=fit_text(d, self.ui, v, 14, 222), fill=th["fg"], anchor="lm")
        d.text((150, 178), "BTNC 按了", font=self.ui.font(15), fill=th["dim"], anchor="mm")
        d.text((150, 218), str(self.presses), font=self.ui.font(40), fill=th["accent"], anchor="mm")
        d.text((150, 256), self.last_press or "按板子上的 BTNC 試試", font=self.ui.font(12), fill=th["dim"], anchor="mm")
        if self.msg:
            d.text((10, 306), self.msg, font=fit_text(d, self.ui, self.msg, 12, 296), fill=th["dim"], anchor="lm")
        bs = [Button((308, 74, 170, 50), "載入驅動", self.load_led, "primary" if not exists else "normal"),
              Button((308, 128, 84, 56), "LED0 " + ("亮" if self.leds & 1 else "暗"), lambda: self.set_led(1),
                     "on" if self.leds & 1 else "normal", enabled=exists),
              Button((394, 128, 84, 56), "LED1 " + ("亮" if self.leds & 2 else "暗"), lambda: self.set_led(2),
                     "on" if self.leds & 2 else "normal", enabled=exists),
              Button((308, 188, 170, 44), "計數歸零", lambda: setattr(self, "presses", 0)),
              Button((308, 236, 170, 44), "卸載驅動", self.unload_led, enabled=exists)]
        for x in bs:
            x.size = 14
        self.buttons += bs

    # ================================================================ common
    def set_tab(self, t):
        self.tab, self.msg = t, ""
        if t == "hw3":
            self.open_led()
        else:
            self.close_led()

    def render(self, img, d):
        th = self.ui.theme
        for i, (k, lab) in enumerate((("accel", "特徵加速 flower_feat"), ("hw3", "作業3 按鈕中斷"))):
            b = Button((2 + i * 238, 32, 237, 36), lab, lambda k=k: self.set_tab(k), "on" if self.tab == k else "normal")
            b.size = 15
            self.buttons.append(b)
        (self.render_accel if self.tab == "accel" else self.render_hw3)(img, d, th)
