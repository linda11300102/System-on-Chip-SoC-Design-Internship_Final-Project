"""mqtt_link.py - publish recognition results to an MQTT broker on the PC.

Topics (base 'ego-xz7'):
  ego-xz7/result   JSON  {time, mode, top3:[[name, prob]...], bbox, feat_ms, fpga}
  ego-xz7/image    JPEG  320x240 picture with the box drawn
  ego-xz7/status   JSON  {time, cpu_temp, mem, storage[...], ip}  retained
  ego-xz7/online   'online' / 'offline' (last will)               retained
  ego-xz7/cmd      <- 'capture' | 'video_start' | 'video_stop' | 'record_start' | 'record_stop'
  ego-xz7/req      <- JSON request: everything the web page can do (mqtt_rpc.py)
  ego-xz7/res/<x>  -> JSON answer to a request
  ego-xz7/event    -> JSON live state (retained), sent when anything changes
Never raises into the GUI: without paho-mqtt or a broker it just stays off.
"""
import json
import threading
import time

BASE = "ego-xz7"


class MqttLink:
    def __init__(self, host, port=1883, user=None, password=None, base=BASE,
                 on_cmd=None, client_id="ego-xz7", min_interval=0.5):
        self.host, self.port, self.base = host, port, base
        self.on_cmd = on_cmd
        self.on_req = None                   # set by mqtt_rpc
        self.min_interval = min_interval     # video: at most 2 results / s
        self._last_result = 0.0
        self.connected = False
        self.error = None
        self.client = None
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            self.error = "paho-mqtt not installed"
            return
        try:      # paho-mqtt 2.x
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        except AttributeError:   # paho-mqtt 1.x
            self.client = mqtt.Client(client_id=client_id)
        if user:
            self.client.username_pw_set(user, password)
        self.client.will_set(self.t("online"), "offline", qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(1, 30)

    def t(self, name):
        return f"{self.base}/{name}"

    # ---- connection
    def start(self):
        if not self.client or not self.host:
            return False
        try:
            self.client.connect_async(self.host, self.port, keepalive=30)
            self.client.loop_start()
            return True
        except Exception as e:  # noqa: BLE001 - never crash the GUI
            self.error = str(e)
            return False

    def stop(self):
        if self.client:
            try:
                self.client.publish(self.t("online"), "offline", qos=1, retain=True)
                self.client.loop_stop()
                self.client.disconnect()
            except Exception:  # noqa: BLE001
                pass

    def _on_connect(self, client, userdata, flags, rc, *args):
        ok = (rc == 0) if isinstance(rc, int) else not getattr(rc, "is_failure", False)
        self.connected = ok
        self.error = None if ok else f"connect failed: {rc}"
        if ok:
            client.publish(self.t("online"), "online", qos=1, retain=True)
            client.subscribe([(self.t("cmd"), 1), (self.t("req"), 1)])

    def _on_disconnect(self, client, userdata, *args):
        self.connected = False

    CMDS = ("capture", "video_start", "video_stop", "record_start", "record_stop")

    def _on_message(self, client, userdata, msg):
        if msg.topic == self.t("req"):
            if self.on_req:
                self.on_req(msg.payload)
            return
        if len(msg.payload) > 64:
            return
        cmd = msg.payload.decode("utf-8", "replace").strip()
        if self.on_cmd and cmd in self.CMDS:
            threading.Thread(target=self.on_cmd, args=(cmd,), daemon=True).start()

    # ---- publishing
    def _pub(self, name, payload, retain=False, qos=0):
        if not (self.client and self.connected):
            return False
        try:
            self.client.publish(self.t(name), payload, qos=qos, retain=retain)
            return True
        except Exception:  # noqa: BLE001
            return False

    def publish_raw(self, name, payload, retain=False, qos=0):
        return self._pub(name, payload, retain=retain, qos=qos)

    def publish_result(self, top3, bbox=None, mode="photo", feat_ms=None, fpga=None, force=False, pieces=None,
                       objects=None):
        now = time.time()
        if not force and mode == "video" and now - self._last_result < self.min_interval:
            return False
        self._last_result = now
        msg = make_result(top3, bbox, mode, feat_ms, fpga, now, pieces, objects)
        return self._pub("result", json.dumps(msg, ensure_ascii=False), qos=1)

    def publish_image(self, jpeg_bytes):
        return self._pub("image", jpeg_bytes)

    def publish_status(self, status):
        return self._pub("status", json.dumps(status, ensure_ascii=False), retain=True)


def make_result(top3, bbox=None, mode="photo", feat_ms=None, fpga=None, now=None, pieces=None, objects=None):
    now = time.time() if now is None else now
    return {
        "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "ts": round(now, 3),
        "mode": mode,
        "top3": [[str(n), round(float(p), 4)] for n, p in top3[:3]],
        "bbox": list(bbox) if bbox else None,
        "feat_ms": None if feat_ms is None else round(float(feat_ms), 2),
        "fpga": fpga,
        "pieces": pieces,
        "objects": [{"label": str(o["label"]), "conf": round(float(o["conf"]), 4), "box": list(o["box"])}
                    for o in (objects or [])],
    }
