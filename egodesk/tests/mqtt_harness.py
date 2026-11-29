# -*- coding: utf-8 -*-
"""Test helpers: a private Mosquitto broker (password + WebSocket, like the PC's), a fake
board (real WebApp + real MqttLink + real MqttRpc, fake screen) and a small request client.
Set EGO_HOME before importing anything from ego."""
import atexit
import collections
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import uuid

USER, PASSWORD = "ego", "pw-test-123"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Broker:
    def __init__(self, port=None, ws_port=None):
        self.port, self.ws_port = port or free_port(), ws_port or free_port()
        self.dir = tempfile.mkdtemp(prefix="egobroker_")
        pw = os.path.join(self.dir, "passwd")
        open(pw, "w").close()
        subprocess.run(["mosquitto_passwd", "-b", pw, USER, PASSWORD], check=True, capture_output=True)
        os.chmod(pw, 0o600)
        os.chmod(self.dir, 0o755)
        try:                                           # mosquitto started as root runs as user "mosquitto"
            import pwd
            u = pwd.getpwnam("mosquitto")
            os.chown(pw, u.pw_uid, u.pw_gid)
        except (KeyError, PermissionError, ImportError):
            pass
        conf = os.path.join(self.dir, "m.conf")
        with open(conf, "w") as f:                    # same settings as pc/mosquitto_ego.conf
            f.write("per_listener_settings false\nallow_anonymous false\npassword_file %s\n"
                    "listener %d 127.0.0.1\nprotocol mqtt\nlistener %d 127.0.0.1\nprotocol websockets\n"
                    "persistence false\n" % (pw, self.port, self.ws_port))
        self.p = subprocess.Popen(["mosquitto", "-c", conf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        atexit.register(self.stop)                    # never leave a broker behind, even after a crash
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                break
            except OSError:
                time.sleep(0.05)

    def stop(self):
        if self.p.poll() is not None:
            return
        self.p.terminate()
        try:
            self.p.wait(3)
        except subprocess.TimeoutExpired:
            self.p.kill()


class Cfg(dict):
    def save(self):
        pass


class FakeUI:
    """what webserver / mqtt_rpc need from the touch desktop"""

    def __init__(self, link=None):
        from ego import model
        self.cfg = Cfg({"model": "", "epochs": 100})
        self.recognizer = model.Recognizer(self.cfg)
        self.trainer = model.Trainer(self.recognizer, self.cfg)
        from ego import hw
        self.cam = hw.Camera()                        # EGO_FAKE: a moving test picture, 10 per second
        self.remote = type("R", (), {})()
        self.remote.q = collections.deque()
        self.remote.rv = type("RV", (), {"heartbeat": lambda s: 1})()
        self.remote.mqtt = link or type("M", (), {"connected": False})()
        self.cmds = []                                # string commands (capture, record_start, ...)
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def toast(self, *a):
        pass

    def shutdown(self):
        pass

    def _loop(self):
        while True:
            while self.remote.q:
                c = self.remote.q.popleft()
                if callable(c):
                    try:
                        c()
                    except Exception:
                        pass
                else:
                    self.cmds.append(c)
            time.sleep(0.01)


class Board:
    """real web server + real MQTT link + real RPC on a fake screen"""

    def __init__(self, broker, web_port=None, http=True):
        from ego import db as dbm, mqtt_link, mqtt_rpc, webserver
        self.link = mqtt_link.MqttLink("127.0.0.1", broker.port, USER, PASSWORD,
                                       client_id="ego-xz7-test-" + uuid.uuid4().hex[:6])
        self.ui = FakeUI(self.link)
        self.db = dbm.get()
        self.db.start()
        self.power = []
        self.web = webserver.WebApp(self.ui, web_port or free_port(), USER, PASSWORD, self.db, host="127.0.0.1")
        self.web.power_hook = self.power.append
        self.clock_set = []                                   # v3.5.4: /api/time -> no real `date -s` in tests
        self.web.time_hook = lambda t: (self.clock_set.append(t), setattr(self.web, "clock_offset", t - time.time()))
        if http:
            self.web.start()
        self.rpc = mqtt_rpc.MqttRpc(self.web, self.link)
        self.link.on_req = self.rpc.submit
        self.link.on_cmd = self.ui.cmds.append
        self.link.start()
        for _ in range(100):
            if self.link.connected:
                break
            time.sleep(0.05)
        assert self.link.connected, "board could not reach the test broker"

    def stop(self):
        self.rpc.stop()
        self.link.stop()
        if self.web.httpd:
            self.web.stop()


class Client:
    """a PC-side MQTT client that sends requests the way dashboard.html does"""

    def __init__(self, broker, user=USER, password=PASSWORD, reply=None):
        import paho.mqtt.client as mqtt
        self.reply = reply or "t-" + uuid.uuid4().hex[:8]
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="pc-" + uuid.uuid4().hex[:8])
        self.c.username_pw_set(user, password)
        self.answers, self.events, self.raw = {}, [], []
        self.cv = threading.Condition()
        self.rc = None
        self.c.on_connect = self._conn
        self.c.on_message = self._msg
        self.c.connect("127.0.0.1", broker.port, 30)
        self.c.loop_start()
        t = time.time() + 5
        while self.rc is None and time.time() < t:
            time.sleep(0.02)
        self.ok = self.rc == 0

    def _conn(self, c, u, f, rc, *a):
        self.rc = rc.value if hasattr(rc, "value") else rc
        if self.rc == 0:
            c.subscribe([("ego-xz7/res/" + self.reply, 1), ("ego-xz7/event", 1)])

    def _msg(self, c, u, m):
        with self.cv:
            self.raw.append((m.topic, m.payload))
            if m.topic == "ego-xz7/event":
                self.events.append(json.loads(m.payload))
            else:
                try:
                    d = json.loads(m.payload)
                except ValueError:
                    d = None
                if isinstance(d, dict) and m.topic.startswith("ego-xz7/res/"):
                    self.answers[str(d.get("id"))] = d
            self.cv.notify_all()

    def send(self, payload, topic="ego-xz7/req"):
        self.c.publish(topic, payload, qos=1)

    def request(self, method, path, body=None, timeout=15):
        rid = uuid.uuid4().hex[:10]
        req = {"id": rid, "reply": self.reply, "method": method, "path": path}
        if body is not None:
            req["body"] = body
        self.send(json.dumps(req, ensure_ascii=False))
        return self.wait(rid, timeout)

    def wait(self, rid, timeout=15):
        t = time.time() + timeout
        with self.cv:
            while str(rid) not in self.answers:
                left = t - time.time()
                if left <= 0:
                    return None
                self.cv.wait(left)
            return self.answers.pop(str(rid))

    def get(self, path):
        r = self.request("GET", path)
        assert r is not None, "no MQTT answer for " + path
        return r

    def stop(self):
        self.c.loop_stop()
        self.c.disconnect()
