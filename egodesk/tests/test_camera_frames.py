"""Broken camera frames and the 60 Hz anti-flicker setting (EgoDesk v3.5.3).

A USB camera now and then sends a frame that does not decode (cut short, bad bytes). The web page /
MQTT showed 伺服器錯誤：OSError for it and could save it as a training photo. Now:
  * the preview / shot / burst / video skip broken frames and use the next one,
  * a broken frame is never saved,
  * if nothing decodes the answer is a clear 400 message, not a 500,
  * the camera's power_line_frequency is set (one control at a time) before streaming starts.

Each test runs in its own Python with its own EGO_HOME (system.HOME is fixed at import).
    EGO_FAKE=1 python3 -m pytest -q tests/test_camera_frames.py
"""
import os
import subprocess
import sys
import tempfile
import textwrap

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

PRELUDE = '''
import io, os, sys, threading, time, glob
sys.path.insert(0, %r)
from PIL import Image
from ego import system, collect, hw
system.init_folders()

def good(i=0):
    b = io.BytesIO()
    Image.new("RGB", (640, 480), (100 + i %% 100, 120, 140)).save(b, "JPEG", quality=85)
    return b.getvalue()
G = good()
BROKEN = [G[:len(G) // 2],                                 # cut short (USB lost the rest)
          b"\\xff\\xd8\\xff\\xe0" + os.urandom(3000) + b"\\xff\\xd9",  # garbage between the markers
          b"\\xff\\xd8\\xff\\xd9"]                            # empty frame

class Cam:
    """plays a list of frames; every latest() after the list ends repeats the last one"""
    present, error = True, None
    def __init__(self, frames):
        self.frames, self.i, self.count = list(frames), 0, 0
        self.lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()
    def _run(self):
        while self.i < len(self.frames):
            time.sleep(0.04)
            with self.lock:
                self.cur = self.frames[self.i]; self.i += 1; self.count += 1
    def latest(self):
        with self.lock:
            return (getattr(self, "cur", None), self.count)
    def start(self): pass
    def stop(self): pass

class Q(list):
    def append(self, f): pass                              # camera on/off: nothing to do here

class UI:
    def __init__(self, cam):
        self.cam, self.cfg = cam, {"live_learning": False}
        self.remote = type("R", (), {"q": Q()})()
        self.recognizer = self.trainer = None

def collector(frames):
    return collect.Collector(UI(Cam(frames)), lambda f, t: f(), lambda *a: None)

def saved():
    out = []
    for p in glob.glob(os.path.join(system.DIRS["dataset"], "*", "*.jpg")):
        try:
            Image.open(p).convert("RGB")
            out.append((p, True))
        except Exception:
            out.append((p, False))
    return out
''' % ROOT


def run(body, extra_env=None):
    home = tempfile.mkdtemp(prefix="egocam_")
    env = dict(os.environ, EGO_HOME=home, EGO_FAKE="1")
    env.update(extra_env or {})
    r = subprocess.run([sys.executable, "-c", PRELUDE + textwrap.dedent(body)], env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    assert r.returncode == 0, r.stdout.decode("utf-8", "replace")
    return r.stdout.decode()


def test_preview_skips_broken_frames():
    print(run('''
        c = collector(BROKEN + [G])
        jpeg = c.frame()
        im = Image.open(io.BytesIO(jpeg)); im.load()
        assert im.size == (320, 240), im.size
        assert c.bad_frames >= 1 and c.good_frames == 1, (c.bad_frames, c.good_frames)
        st = c.status()
        assert st["frames"]["bad"] == c.bad_frames and st["frames"]["last_bad"], st["frames"]
    '''))


def test_only_broken_frames_gives_a_clear_message():
    print(run('''
        c = collector(BROKEN * 3)
        t0 = time.time()
        try:
            c.frame()
            raise SystemExit("should have failed")
        except ValueError as e:                            # ValueError -> HTTP 400 with this text, not 500
            assert "壞的" in str(e) and "USB" in str(e), e
        assert time.time() - t0 < 6
    '''))


def test_shot_never_saves_a_broken_frame():
    print(run('''
        c = collector(BROKEN + [G])
        msg = c.act({"action": "shot", "label": "紅參"})
        s = saved()
        assert len(s) == 1 and s[0][1], s
        assert "紅參" in msg
    '''))


def test_burst_and_video_skip_broken_frames():
    print(run('''
        frames = []
        for i in range(40):
            frames += [BROKEN[i % 3], good(i)]                  # every other frame broken
        c = collector(frames)
        collect.BURST_GAP = 0.05
        c.act({"action": "burst", "label": "黨參"})
        t0 = time.time()
        while c.busy and time.time() - t0 < 20:
            time.sleep(0.05)
        s = saved()
        assert len(s) == collect.BURST_N and all(ok for _, ok in s), (len(s), [p for p, ok in s if not ok])
        assert c.bad_frames >= 5, c.bad_frames
        # video
        c2 = collector([x for i in range(60) for x in (BROKEN[1], good(i))])
        collect.VIDEO_SECS = 2
        c2.act({"action": "video", "label": "丹參"})
        while c2.busy and time.time() - t0 < 40:
            time.sleep(0.05)
        s = [x for x in saved() if "danshen" in x[0]]
        assert s and all(ok for _, ok in s), s
    '''))


def test_controls_are_set_before_streaming_in_order():
    """60 Hz, manual exposure, 8.3 ms - one v4l2-ctl call each, all before the stream starts"""
    d = tempfile.mkdtemp(prefix="egov4l_")
    log = os.path.join(d, "calls.log")
    with open(os.path.join(d, "v4l2-ctl"), "w") as f:
        f.write("#!/bin/sh\necho \"$@\" >> %s\n"
                "case \"$*\" in *power_line_frequency=9*) echo 'VIDIOC_S_EXT_CTRLS: failed: Invalid argument' >&2; exit 1;; esac\n"
                "case \"$*\" in *--stream-mmap*) exit 0;; esac\nexit 0\n" % log)
    os.chmod(os.path.join(d, "v4l2-ctl"), 0o755)
    env = {"PATH": d + os.pathsep + os.environ["PATH"]}
    out = run('''
        hw.FAKE = False
        cam = hw.Camera(dev="/dev/null")
        cam.start()
        time.sleep(1.0)
        calls = open(%r).read().splitlines()
        sets = [c for c in calls if " -c " in c]
        assert sets[:3] == ["-d /dev/null -c power_line_frequency=2", "-d /dev/null -c auto_exposure=1",
                            "-d /dev/null -c exposure_time_absolute=83"], calls
        stream = [i for i, c in enumerate(calls) if "--stream-mmap" in c]
        assert stream and all(i < stream[0] for i, c in enumerate(calls) if " -c " in c or " -C " in c), calls
        assert cam.control_result == {"power_line_frequency": "ok", "auto_exposure": "ok", "exposure_time_absolute": "ok",
                                      "gain": "ok"}, cam.control_result
        assert sets[3] == "-d /dev/null -c gain=64", calls
        cam.controls["power_line_frequency"] = 9                 # the camera refuses one -> reported, the others still set
        cam.apply_controls()
        assert "Invalid argument" in cam.control_result["power_line_frequency"], cam.control_result
        assert cam.control_result["exposure_time_absolute"] == "ok", cam.control_result
        os.environ["PATH"] = "/nonexistent"                      # no v4l2-ctl at all -> no crash
        cam.apply_controls()
        assert cam.control_result["power_line_frequency"] in ("FileNotFoundError", "OSError"), cam.control_result
        print("ok", calls)
    ''' % log, env)
    print(out)


def test_settings_to_controls():
    print(run('''
        assert system.DEFAULTS["camera_power_line"] == 2 and system.DEFAULTS["camera_exposure"] == 83
        assert system.DEFAULTS["camera_gain"] == 64
        src = open(os.path.join(%r, "egodesk.py"), encoding="utf-8").read()
        assert 'hw.camera_controls(self.cfg.get("camera_power_line", 2)' in src and 'self.cfg.get("camera_gain", 64)' in src
        C = hw.camera_controls
        assert list(C(2, 83).items()) == [("power_line_frequency", 2), ("auto_exposure", 1), ("exposure_time_absolute", 83),
                                          ("gain", 64)]
        assert C(2, 167)["exposure_time_absolute"] == 167
        assert C(2, 0) == {"power_line_frequency": 2, "auto_exposure": 3, "gain": 64}          # 0 = automatic
        assert C(1, -5) == {"power_line_frequency": 1, "auto_exposure": 3, "gain": 64}
        assert C(7, 99999)["power_line_frequency"] == 2 and C(7, 99999)["exposure_time_absolute"] == 10000
        assert C(-3, 83)["power_line_frequency"] == 0
        assert C("abc", "xyz") == C(2, 83) and C(None, None) == C(2, 83) and C([1], {}) == C(2, 83)
        assert C(2, 83, 300)["gain"] == 255 and C(2, 83, -1)["gain"] == 0 and C(2, 83, "x")["gain"] == 64
        assert "gain" not in C(2, 83, None)
        assert hw.Camera().controls == C(2, 83)
    ''' % ROOT))


FAKE_CTL = r'''#!/usr/bin/env python3
# a fake v4l2-ctl: MODE decides how the "camera" stores an exposure time
import json, os, sys
MODE, ST, LOG = %r, %r, %r
a = sys.argv[1:]
open(LOG, "a").write(" ".join(a) + "\n")
st = json.load(open(ST)) if os.path.exists(ST) else {"just_manual": False}
if "--stream-mmap" in a:
    sys.exit(0)
if "-c" in a:
    k, v = a[a.index("-c") + 1].split("=")
    v = int(v)
    if k == "exposure_time_absolute":
        if MODE == "board":                      # +5 only on the first set right after manual
            v = v + 5 if st["just_manual"] else v
        elif MODE == "plus5":
            v = v + 5
        elif MODE == "tens":
            v = int(round(v / 10.0) * 10)
        st["just_manual"] = False
    if k == "auto_exposure":
        st["just_manual"] = v == 1
    st[k] = v
    json.dump(st, open(ST, "w"))
    sys.exit(0)
if "-C" in a:
    k = a[a.index("-C") + 1]
    if MODE != "noread" and k in st:
        print("%%s: %%d" %% (k, st[k]))
    sys.exit(0)
'''


def _fake_camera(mode):
    d = tempfile.mkdtemp(prefix="egov4l_")
    log = os.path.join(d, "calls.log")
    with open(os.path.join(d, "v4l2-ctl"), "w") as f:
        f.write(FAKE_CTL % (mode, os.path.join(d, "state.json"), log))
    os.chmod(os.path.join(d, "v4l2-ctl"), 0o755)
    return {"PATH": d + os.pathsep + os.environ["PATH"]}, log


def _exposure_run(mode):
    env, log = _fake_camera(mode)
    return run('''
        hw.FAKE = False
        cam = hw.Camera(dev="/dev/null")
        t0 = time.time()
        cam.apply_controls()
        sets = [l for l in open(%r).read().splitlines() if "-c exposure_time_absolute" in l]
        print("RESULT", cam.control_actual.get("exposure_time_absolute"), cam.control_result["exposure_time_absolute"],
              len(sets), round(time.time() - t0, 2), sets)
        print("ACTUAL", cam.control_actual)
    ''' % log, env)


def _result(out):
    line = [l for l in out.splitlines() if l.startswith("RESULT")][0].split()
    return (None if line[1] == "None" else int(line[1])), line[2], int(line[3])


def test_exposure_quirk_of_this_board_ends_at_83():
    """the board on 11/26: 83 right after manual -> 88; 83 again -> 83"""
    out = _exposure_run("board")
    actual, res, n = _result(out)
    assert (actual, res) == (83, "ok") and n == 2, out
    assert "'power_line_frequency': 2" in out and "'auto_exposure': 1" in out, out


def test_exposure_always_plus5_is_corrected():
    out = _exposure_run("plus5")
    actual, res, n = _result(out)
    assert actual == 83 and "exposure_time_absolute=78" in out, out     # asked for 78 to get 83


def test_exposure_camera_with_coarse_steps_stops_at_the_closest():
    out = _exposure_run("tens")
    actual, res, n = _result(out)
    assert actual == 80 and n <= 6, out                                    # no endless loop, closest kept


def test_exposure_without_read_back_does_not_loop():
    out = _exposure_run("noread")
    actual, res, n = _result(out)
    assert actual is None and res == "ok" and n == 1, out


C310_CTL = r'''#!/usr/bin/env python3
# a fake Logitech C310 as seen on the board (11/26):
#  * an exposure set lands 5 higher than asked
#  * when the picture starts, the camera goes back to its OWN exposure (30) but still REPORTS ours
import json, os, sys, time
ST = %r
a = sys.argv[1:]
st = json.load(open(ST)) if os.path.exists(ST) else {"exposure_time_absolute": 88, "real": 88, "auto_exposure": 1,
                                                    "gain": 192, "power_line_frequency": 2, "sets_while_streaming": 0}
def save(): json.dump(st, open(ST + ".tmp", "w")); os.replace(ST + ".tmp", ST)
if "--stream-mmap" in a:
    st["real"] = 30; st["streaming"] = True; save()
    jpg = open(%r, "rb").read()
    try:
        while True:
            sys.stdout.buffer.write(jpg); sys.stdout.flush(); time.sleep(0.05)
    except BrokenPipeError:
        sys.exit(0)
if "-c" in a:
    k, v = a[a.index("-c") + 1].split("="); v = int(v)
    if k == "exposure_time_absolute":
        v += 5; st["real"] = v
        if st.get("streaming"): st["sets_while_streaming"] += 1
    st[k] = v; save(); sys.exit(0)
if "-C" in a:
    k = a[a.index("-C") + 1]
    if k in st: print("%%s: %%d" %% (k, st[k]))
    sys.exit(0)
'''


def test_c310_controls_set_again_after_the_picture_starts():
    """the board: stripes came back after every EgoDesk restart although the camera said 83"""
    import json
    from PIL import Image
    d = tempfile.mkdtemp(prefix="egoc310_")
    st, jpg = os.path.join(d, "state.json"), os.path.join(d, "f.jpg")
    Image.new("RGB", (64, 48), (200, 200, 200)).save(jpg)
    with open(os.path.join(d, "v4l2-ctl"), "w") as f:
        f.write(C310_CTL % (st, jpg))
    os.chmod(os.path.join(d, "v4l2-ctl"), 0o755)
    env = {"PATH": d + os.pathsep + os.environ["PATH"]}
    out = run('''
        import json
        hw.FAKE = False
        cam = hw.Camera(dev="/dev/null")
        cam.start()
        t0 = time.time()
        while time.time() - t0 < 6 and getattr(cam, "applied_streaming", 0) < 2:
            time.sleep(0.1)
        s = json.load(open(%r))
        print("STATE", s, cam.control_actual)
        assert cam.count > 0, "no frames"
        assert s["real"] == 83, s                         # what the camera really uses while streaming
        assert cam.applied_streaming == 2, cam.applied_streaming
        assert s["sets_while_streaming"] >= 1 and s["gain"] == 64, s
        assert cam.control_actual["exposure_time_absolute"] == 83, cam.control_actual
        cam.stop()
        # a new start sets again too (one more generation, the old helper thread stops)
        g = cam._gen
        cam.start()
        t0 = time.time()
        while time.time() - t0 < 6 and (cam._gen == g or cam.applied_streaming < 1):
            time.sleep(0.1)
        assert json.load(open(%r))["real"] == 83
        cam.stop()
    ''' % (st, st), env)
    print(out)
