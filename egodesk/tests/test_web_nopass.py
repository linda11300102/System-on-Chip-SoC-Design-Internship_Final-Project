"""v3.6.1: a fresh install has no password in config.json -> the web server must not be
reachable from the network (it can delete files, reboot, set the clock).

    EGO_FAKE=1 python3 -m pytest -q tests/test_web_nopass.py
"""
import os
import socket
import subprocess
import sys
import tempfile
import textwrap

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

SCRIPT = textwrap.dedent('''
import json, socket, sys, urllib.request
sys.path.insert(0, %r)
from ego import db, system, webserver
system.init_folders()
d = db.get()
out = {}
for name, pw in (("none", None), ("empty", ""), ("set", "s3cret")):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    w = webserver.WebApp(None, port, "ego", pw, d).start()        # default host = 0.0.0.0
    bound = w.httpd.socket.getsockname()[0]
    code = None
    try:
        rq = urllib.request.Request("http://127.0.0.1:%%d/api/state" %% port)
        code = urllib.request.urlopen(rq, timeout=5).status
    except urllib.error.HTTPError as e:
        code = e.code
    ext = None
    ip = sys.argv[1]
    if ip:
        c = socket.socket(); c.settimeout(2)
        try:
            c.connect((ip, port)); ext = "open"
        except OSError:
            ext = "refused"
        c.close()
    out[name] = {"bound": bound, "local_only": getattr(w, "local_only", None), "local_code": code, "ext": ext}
    w.stop()
print(json.dumps(out))
''') % ROOT


def _ext_ip():
    """an address of this machine that is not loopback (None if there is none)"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))                     # no packet is sent (UDP, TEST-NET)
        ip = s.getsockname()[0]
        s.close()
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


def test_no_password_means_localhost_only():
    import json
    ip = _ext_ip() or ""
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, EGO_HOME=home, EGO_FAKE="1")
        r = subprocess.run([sys.executable, "-c", SCRIPT, ip], env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr
        out = json.loads(r.stdout.strip().splitlines()[-1])
    for name in ("none", "empty"):
        assert out[name]["local_only"] is True
        assert out[name]["bound"] == "127.0.0.1"
        assert out[name]["local_code"] == 200            # still usable on the board itself
        if ip:
            assert out[name]["ext"] == "refused"
    assert out["set"]["local_only"] is False
    assert out["set"]["bound"] == "0.0.0.0"
    assert out["set"]["local_code"] == 401               # password set -> login needed
    if ip:
        assert out["set"]["ext"] == "open"
