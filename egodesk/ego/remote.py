# -*- coding: utf-8 -*-
"""
v3 remote side of EgoDesk
  * MQTT (ego.mqtt_link): results, pictures and status go to the broker on the PC;
    commands from the PC (capture / video_start / video_stop) come back.
  * RISC-V (ego.rv_link, /dev/egombox): BTNC pressed -> capture; the result goes
    back so the RISC-V knows the ARM is done and turns LED0 off.
Commands arrive on background threads and are queued; poll() runs them in the GUI loop.
"""
import collections
import glob
import socket
import subprocess
import threading
import time

from . import mqtt_link, rv_link, storage, system


def _cpu_temp():
    for p in glob.glob("/sys/class/hwmon/hwmon*/temp1_input") + \
            glob.glob("/sys/bus/iio/devices/iio:device*/in_temp0_input"):
        try:
            v = int(open(p).read()) / 1000.0
            if 0 < v < 150:
                return round(v, 1)
        except (OSError, ValueError):
            pass
    return None


def _mem_pct():
    try:
        m = dict(l.split(":", 1) for l in open("/proc/meminfo"))
        tot, avail = int(m["MemTotal"].split()[0]), int(m["MemAvailable"].split()[0])
        return round(100.0 * (tot - avail) / tot)
    except Exception:
        return None


def _ip():
    try:
        out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=1).stdout.split()
        return out[0] if out else None
    except Exception:
        return None


class Remote:
    def __init__(self, ui):
        self.ui = ui
        self.q = collections.deque()
        cfg = ui.cfg.get("mqtt") or {}
        self.mqtt = mqtt_link.MqttLink(cfg.get("host", ""), int(cfg.get("port", 1883)),
                                       cfg.get("user") or None, cfg.get("password") or None,
                                       on_cmd=self.q.append, client_id="ego-xz7-" + socket.gethostname())
        if cfg.get("host"):
            self.mqtt.start()
        self.rv = rv_link.RvLink(on_capture=lambda press, hw_count: self.q.append("btnc"))
        if ui.cfg.get("riscv", True):
            self.rv.start()
        self._stop = False
        threading.Thread(target=self._status_loop, daemon=True).start()

    # ---------------- state for the screen
    def summary(self):
        m = "MQTT：" + ("已連線 " + self.mqtt.host if self.mqtt.connected else
                       ("未設定" if not self.mqtt.host else "未連線 " + self.mqtt.host))
        hb = self.rv.heartbeat()
        r = "RISC-V：" + ("心跳 %d" % hb if hb is not None else "未載入 egombox")
        return m, r

    def status(self):
        return {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "cpu_temp": _cpu_temp(), "mem_pct": _mem_pct(),
                "ip": _ip(), "storage": storage.info(), "riscv_heartbeat": self.rv.heartbeat()}

    def _status_loop(self):
        while not self._stop:
            if self.mqtt.connected:
                try:
                    self.mqtt.publish_status(self.status())
                except Exception:
                    pass
            time.sleep(10)

    # ---------------- from the apps
    def publish(self, res, jpeg=None, mode="photo", source=None):
        top = res.get("top") or [[res["label"], res["conf"]]]
        if not res.get("found", True):
            top = []
        self.mqtt.publish_result(top, res.get("bbox"), mode,
                                 None if res.get("feat_us") is None else res["feat_us"] / 1000.0,
                                 res.get("hw"), force=(mode == "photo"),
                                 pieces=res.get("pieces") if res.get("found", True) else None,
                                 objects=res.get("objects") if res.get("found", True) else None)
        if jpeg:
            self.mqtt.publish_image(jpeg)

    def rv_result(self, res):
        if res is None or not res.get("found", True):
            self.rv.result(None, 0)
            return
        cls = self.ui.recognizer.classes()
        idx = cls.index(res["label"]) if res["label"] in cls else None
        self.rv.result(idx, res["conf"])

    # ---------------- in the GUI loop
    def poll(self):
        while self.q:
            cmd = self.q.popleft()
            if callable(cmd):                                 # v3.2: jobs from the web page
                cmd()
                self.ui.redraw()
                continue
            if cmd in ("btnc", "capture", "web_capture"):
                self.ui.open("拍照辨識")
                app = self.ui.current
                app.view.start()
                for _ in range(30):                       # wait for a live frame (<= 1 s)
                    if app.view.poll() or app.view.img is not None:
                        break
                    time.sleep(0.03)
                app.remote_capture({"btnc": "BTNC", "web_capture": "WEB"}.get(cmd, "MQTT"))
                self.ui.redraw()
            elif cmd == "video_start":
                self.ui.open("影片辨識")
                self.ui.current.running = True
            elif cmd == "video_stop" and self.ui.current and self.ui.current.NAME == "影片辨識":
                self.ui.current.running = False
                self.ui.redraw()
            elif cmd == "record_start":                    # v3.4: record = video recognition + save
                self.ui.open("影片辨識")
                app = self.ui.current
                app.running = True
                if not app.rec:
                    app.toggle_rec()
                self.ui.redraw()
            elif cmd == "record_stop" and self.ui.current and self.ui.current.NAME == "影片辨識":
                self.ui.current.stop_rec()
                self.ui.redraw()

    def attach_rpc(self, webapp):
        """v3.4: everything the web page can do also over MQTT (ego-xz7/req -> ego-xz7/res/<reply>)"""
        from . import mqtt_rpc
        self.rpc = mqtt_rpc.MqttRpc(webapp, self.mqtt)
        self.mqtt.on_req = self.rpc.submit
        return self.rpc

    def stop(self):
        self._stop = True
        if getattr(self, "rpc", None):
            self.rpc.stop()
        self.mqtt.stop()
