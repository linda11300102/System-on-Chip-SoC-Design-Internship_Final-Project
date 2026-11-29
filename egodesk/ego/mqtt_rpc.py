# -*- coding: utf-8 -*-
"""
mqtt_rpc.py - everything the web page can do, over MQTT (EgoDesk v3.4)

The request goes through exactly the same code as the web page (webserver.RpcHandler ->
Handler.route / dispatch_post), so MQTT, the web page and the touch screen can never disagree.

  request   ego-xz7/req            {"id": "7", "reply": "pc-3f9a", "method": "GET",  "path": "/api/state"}
                                   {"id": "8", "reply": "pc-3f9a", "method": "POST", "path": "/api/act",
                                    "body": {"kind": "photo", "op": "disable", "keys": ["....jpg"]}}
  answer    ego-xz7/res/<reply>    {"id": "8", "status": 200, "type": "application/json", "data": {...}}
                                   pictures: "b64": "...";  csv: "text": "..."; errors: status >= 400 + data.error
  live      ego-xz7/event          (retained) {"rev", "counts", "active_model", "job", "train", "time"}
                                   sent whenever something changes - files, database, training, diagnosis

Safety (tests/attack_mqtt.py):
  * only clients that logged in to the broker (allow_anonymous false) can talk to the board
  * "reply" may only be letters, digits, - and _ (no '/', '#', '+'): an answer can never be
    pushed onto another topic; requests without a valid reply are dropped
  * request <= 64 KB (one picture to /api/upload: <= 2.3 MB, at most 4 of those waiting),
    answer <= 4 MB, only /api/... and /files/... paths
  * at most 50 waiting requests (then 503) and 100 per second per reply topic (then 429; the
    dashboard waits and retries);
    3 worker threads, so a flood cannot freeze the touch screen
  * the web page's checks apply unchanged: file white list, read-only SQL, power needs confirm, ...
"""
import base64
import json
import queue
import re
import threading
import time

from . import webserver

MAX_REQ = 64 * 1024                   # every request ...
MAX_UPLOAD_REQ = 2300 * 1024          # ... except one picture to /api/upload (v3.5)
BIG_WAITING = 4                       # at most 4 such big requests waiting (board memory)
MAX_ANSWER = 4 * 1024 * 1024
QUEUE_MAX = 50
WORKERS = 3
RATE, BURST = 100.0, 200.0
REPLY_RE = re.compile(r"[A-Za-z0-9_-]{1,40}")                # used with fullmatch (no trailing \n)
PATH_RE = re.compile(r"/(api|files)/[^\s\x00]{1,2000}")


class MqttRpc:
    def __init__(self, webapp, link):
        self.web, self.link = webapp, link
        self.q = queue.Queue(QUEUE_MAX)
        self.buckets = {}
        self.blk = threading.Lock()
        self.dropped = 0
        self.big = 0
        self.served = 0
        self._last_event = None
        self._stop = False
        for i in range(WORKERS):
            threading.Thread(target=self._worker, daemon=True, name="mqtt-rpc-%d" % i).start()
        threading.Thread(target=self._event_loop, daemon=True, name="mqtt-event").start()

    # ------------------------------------------------------------ from the MQTT thread (must be quick)
    def submit(self, payload):
        try:
            if len(payload) > MAX_UPLOAD_REQ:
                raise ValueError("too big")
            req = json.loads(payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else payload)
            if not isinstance(req, dict):
                raise ValueError
        except (ValueError, UnicodeDecodeError):
            self.dropped += 1                      # nowhere to answer: no valid reply topic
            return
        reply = req.get("reply")
        if not isinstance(reply, str) or not REPLY_RE.fullmatch(reply):
            self.dropped += 1
            return
        rid = req.get("id")
        if not isinstance(rid, (str, int)) or isinstance(rid, bool) or len(str(rid)) > 64:
            return self._answer(reply, None, 400, {"error": "id 要是 64 字以內的文字或數字"})
        big = len(payload) > MAX_REQ
        if big and req.get("path") != "/api/upload":
            return self._answer(reply, rid, 413, {"error": "請求太大（最多 64 KB；上傳照片才可以到 2 MB）"})
        if not self._allow(reply):
            return self._answer(reply, rid, 429, {"error": "指令太多太快，請稍候"})
        with self.blk:
            if big and self.big >= BIG_WAITING:
                return self._answer(reply, rid, 503, {"error": "板子正在處理其他上傳，請稍後再試"})
            self.big += big
        try:
            self.q.put_nowait((reply, rid, req, big))
        except queue.Full:
            with self.blk:
                self.big -= big
            self._answer(reply, rid, 503, {"error": "板子忙碌中，請稍後再試"})

    def _allow(self, reply):
        now = time.time()
        with self.blk:
            if len(self.buckets) > 500:                 # forget old reply topics
                self.buckets = {k: v for k, v in self.buckets.items() if now - v[1] < 60}
            tokens, t = self.buckets.get(reply, (BURST, now))
            tokens = min(BURST, tokens + (now - t) * RATE)
            if tokens < 1:
                self.buckets[reply] = (tokens, now)
                return False
            self.buckets[reply] = (tokens - 1, now)
            return True

    # ------------------------------------------------------------ workers
    def _worker(self):
        while not self._stop:
            reply, rid, req, big = self.q.get()
            try:
                code, ctype, body, name = self.handle(req)
            except Exception as e:                      # never let a worker die
                code, ctype, body, name = 500, "application/json", json.dumps(
                    {"error": "伺服器錯誤：%s" % type(e).__name__}).encode(), None
            self.served += 1
            if big:
                with self.blk:
                    self.big -= 1
            self._answer_raw(reply, rid, code, ctype, body, name)

    def handle(self, req):
        """-> (status, content type, body bytes, download name). Usable without MQTT (tests)."""
        method = req.get("method", "GET")
        path = req.get("path")
        if method not in ("GET", "POST"):
            return self._e(405, "只支援 GET 和 POST")
        if not isinstance(path, str) or not PATH_RE.fullmatch(path):
            return self._e(404, "只能存取 /api/… 和 /files/…")
        h = webserver.RpcHandler(self.web, method)
        if method == "GET":
            h.dispatch_get(path)
        else:
            body = req.get("body", {})
            if not isinstance(body, dict):
                return self._e(400, "body 要是 JSON 物件")
            h.dispatch_post(path, body)
        if h.out is None:
            return self._e(500, "沒有回應")
        return h.out

    @staticmethod
    def _e(code, msg):
        return code, "application/json; charset=utf-8", json.dumps({"error": msg}, ensure_ascii=False).encode(), None

    # ------------------------------------------------------------ answers
    def _answer(self, reply, rid, code, data):
        self._publish(reply, {"id": rid, "status": code, "type": "application/json", "data": data})

    def _answer_raw(self, reply, rid, code, ctype, body, name):
        msg = {"id": rid, "status": code, "type": ctype.split(";")[0]}
        if len(body) > MAX_ANSWER:
            msg.update(status=413, type="application/json",
                       data={"error": "檔案太大（%.1f MB），MQTT 一次最多 4 MB；影片請一格一格看" % (len(body) / 1e6)})
        elif ctype.startswith("application/json"):
            try:
                msg["data"] = json.loads(body.decode("utf-8"))
            except ValueError:
                msg["text"] = body.decode("utf-8", "replace")
        elif ctype.startswith("text/"):
            msg["text"] = body.decode("utf-8", "replace")
        else:
            msg["b64"] = base64.b64encode(body).decode("ascii")
        if name:
            msg["name"] = name
        self._publish(reply, msg)

    def _publish(self, reply, msg):
        self.link.publish_raw("res/" + reply, json.dumps(msg, ensure_ascii=False, default=str), qos=1)

    # ------------------------------------------------------------ live state for every dashboard
    def event(self):
        db = self.web.db
        db.ensure_fresh()
        h = webserver.RpcHandler(self.web)
        return {"rev": db.rev, "status_rev": db.status_rev, "counts": db.counts(), "active_model": h._active(),
                "job": db.job, "train": h._train_brief(), "model_problem": h._model_problem()}

    def _event_loop(self):
        while not self._stop:
            time.sleep(1.0)
            if not self.link.connected:
                self._last_event = None
                continue
            try:
                ev = self.event()
                key = json.dumps(ev, sort_keys=True, default=str)
                if key != self._last_event:
                    ev["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    if self.link.publish_raw("event", json.dumps(ev, ensure_ascii=False, default=str), retain=True, qos=1):
                        self._last_event = key
            except Exception:
                pass

    def stop(self):
        self._stop = True

