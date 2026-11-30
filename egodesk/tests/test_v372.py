"""v3.7.2: /api/photobox - where the recognizer finds herbs in one saved photo, for the green boxes
in the photo viewer. Only training/dataset and results JPEGs; everything else is 404.

    EGO_FAKE=1 python3 -m pytest -q tests/test_v372.py
"""
import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import textwrap

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

SCRIPT = textwrap.dedent('''
import base64, io, json, os, socket, sys, urllib.parse, urllib.request, urllib.error
sys.path.insert(0, %r)
from PIL import Image, ImageDraw
from ego import db, model, system, webserver
system.init_folders()
# a photo like the board's: 640x480 paper, a brown herb at x 300-380, y 200-250
im = Image.new("RGB", (640, 480), (214, 219, 210)); d = ImageDraw.Draw(im)
d.ellipse((300, 200, 380, 250), fill=(120, 70, 40))
p = os.path.join(system.DIRS["dataset"], system.CLASS_DIRS["紅參"]); os.makedirs(p, exist_ok=True)
im.save(os.path.join(p, "cam_x_redginseng_aaaaaa.jpg"), quality=90)
im2 = Image.new("RGB", (640, 480), (214, 219, 210))
im2.save(os.path.join(p, "cam_y_redginseng_bbbbbb.jpg"), quality=90)
open(os.path.join(system.HOME, "config.json"), "w").write("{}")
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
w = webserver.WebApp(None, port, "ego", "pw", db.get()).start()
auth = "Basic " + base64.b64encode(b"ego:pw").decode()
def get(rel, raw=False):
    u = "http://127.0.0.1:%%d/api/photobox?path=%%s" %% (port, rel if raw else urllib.parse.quote(rel))
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers={"Authorization": auth}), timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None
out = {"ok": get("training/dataset/redginseng/cam_x_redginseng_aaaaaa.jpg"),
       "empty": get("training/dataset/redginseng/cam_y_redginseng_bbbbbb.jpg"),
       "bad": {}}
for rel in ("../config.json", "training/../config.json", "config.json", "training/dataset/../../config.json",
            "/etc/passwd", "training/dataset/redginseng/nope.jpg", "videos/x.jpg", "_trash/training/dataset/x.jpg",
            "training/models/model.json", "training/dataset/redginseng/", "training\\\\dataset\\\\x.jpg",
            "training/dataset/redginseng/cam_x_redginseng_aaaaaa.png", "%%2e%%2e/config.json"):
    out["bad"][rel] = get(rel, raw=rel.startswith("%%"))[0]
os.symlink("/etc/hostname", os.path.join(p, "link.jpg"))
out["bad"]["symlink out"] = get("training/dataset/redginseng/link.jpg")[0]
w.stop()
print(json.dumps(out))
''') % ROOT


def test_photobox():
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, EGO_HOME=home, EGO_FAKE="1")
        r = subprocess.run([sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr
        out = json.loads(r.stdout.strip().splitlines()[-1])
    code, b = out["ok"]
    assert code == 200 and b["w"] == 640 and b["h"] == 480 and b["found"] and len(b["boxes"]) == 1, out["ok"]
    x0, y0, x1, y1 = b["boxes"][0]
    assert abs(x0 - 300) <= 10 and abs(y0 - 200) <= 10 and abs(x1 - 380) <= 10 and abs(y1 - 250) <= 10, b["boxes"]
    l, t, w, h = b["area"]                                   # the red square: centre, 85 %% of the short side
    assert w == h and abs(w - 408) <= 4 and abs(l - 116) <= 3 and abs(t - 36) <= 3, b["area"]
    code, e = out["empty"]
    assert code == 200 and not e["found"] and e["boxes"] == []
    assert all(c == 404 for c in out["bad"].values()), out["bad"]
