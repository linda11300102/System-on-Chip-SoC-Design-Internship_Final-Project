# -*- coding: utf-8 -*-
"""Hardware layer: framebuffer, console, touch screen, USB camera."""
import glob
import json
import os
import select
import struct
import subprocess
import threading
import time
from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw

FAKE = bool(os.environ.get("EGO_FAKE"))      # off-board test mode
W, H = 480, 320


# ------------------------------------------------------------------ framebuffer
class FrameBuffer:
    def __init__(self):
        if FAKE:
            self.w, self.h, self.bpp, self.stride = W, H, 16, W * 2
            self.mem = np.zeros((H, self.stride), np.uint8)
            return
        import mmap
        g = "/sys/class/graphics/fb0/"
        self.w, self.h = map(int, open(g + "virtual_size").read().split(","))
        self.bpp = int(open(g + "bits_per_pixel").read())
        self.stride = int(open(g + "stride").read())
        if (self.w, self.h) != (W, H):
            raise SystemExit("LCD is %dx%d; EgoDesk needs 480x320 landscape "
                             "(rotation 0 or 180 in system.dtb for the ili9486 driver)" % (self.w, self.h))
        self.fd = os.open("/dev/fb0", os.O_RDWR)
        self.mm = mmap.mmap(self.fd, self.h * self.stride, mmap.MAP_SHARED,
                            mmap.PROT_READ | mmap.PROT_WRITE)
        self.mem = np.ndarray((self.h, self.stride), np.uint8, buffer=self.mm)

    def blit(self, img, x=0, y=0):
        a = np.asarray(img.convert("RGB"), dtype=np.uint16)
        h, w = a.shape[:2]
        w = min(w, self.w - x)
        h = min(h, self.h - y)
        a = a[:h, :w]
        if self.bpp == 16:
            px = ((a[..., 0] >> 3) << 11) | ((a[..., 1] >> 2) << 5) | (a[..., 2] >> 3)
            self.mem[y:y + h, x * 2:(x + w) * 2] = px.astype("<u2").view(np.uint8).reshape(h, w * 2)
        else:
            b = np.dstack([a[..., 2], a[..., 1], a[..., 0], np.full_like(a[..., 0], 255)]).astype(np.uint8)
            self.mem[y:y + h, x * 4:(x + w) * 4] = b.reshape(h, w * 4)

    def snapshot(self):
        px = self.mem[:, :self.w * 2].view("<u2").astype(np.uint32)
        rgb = np.dstack([(px >> 11) << 3, ((px >> 5) & 63) << 2, (px & 31) << 3]).astype(np.uint8)
        return Image.fromarray(rgb)


# ------------------------------------------------------------------ console
class Console:
    """Put tty1 in graphics mode so the text console does not draw over the GUI."""
    KDSETMODE, KD_TEXT, KD_GRAPHICS = 0x4B3A, 0, 1

    def __init__(self):
        self.fd = None
        if FAKE:
            return
        try:
            import fcntl
            self.fd = os.open("/dev/tty1", os.O_RDWR)
            fcntl.ioctl(self.fd, self.KDSETMODE, self.KD_GRAPHICS)
        except OSError as e:
            print("note: tty1 graphics mode failed (%s); run as root" % e)
            self.fd = None

    def restore(self):
        if self.fd is not None:
            import fcntl
            try:
                fcntl.ioctl(self.fd, self.KDSETMODE, self.KD_TEXT)
            finally:
                os.close(self.fd)
                self.fd = None


# ------------------------------------------------------------------ touch (ADS7846 resistive)
EV_KEY, EV_ABS = 1, 3
ABS_X, ABS_Y, BTN_TOUCH = 0, 1, 330
EV_FMT = "llHHi"
EV_SIZE = struct.calcsize(EV_FMT)


def find_touch():
    for p in sorted(glob.glob("/sys/class/input/event*/device/name")):
        try:
            if "ADS7846" in open(p).read():
                return "/dev/input/" + p.split("/")[4]
        except OSError:
            pass
    return None


class Touch:
    def __init__(self, cal_file):
        self.cal_file = cal_file
        self.fd = None
        self.rx = self.ry = 0
        self.down = False
        self.cal = None
        self.fake_taps = []                  # used by tests: list of screen (x, y)
        if not FAKE:
            dev = find_touch()
            if dev:
                self.fd = os.open(dev, os.O_RDONLY | os.O_NONBLOCK)
        if os.path.exists(cal_file):
            try:
                self.cal = TouchMap(json.load(open(cal_file)))
            except (ValueError, KeyError, np.linalg.LinAlgError):
                self.cal = None

    @property
    def present(self):
        return self.fd is not None

    def raw_taps(self, timeout):
        if self.fd is None:
            time.sleep(timeout)
            return []
        r, _, _ = select.select([self.fd], [], [], timeout)
        taps = []
        if not r:
            return taps
        try:
            data = os.read(self.fd, EV_SIZE * 64)
        except BlockingIOError:
            return taps
        for i in range(0, len(data) - EV_SIZE + 1, EV_SIZE):
            _, _, typ, code, val = struct.unpack(EV_FMT, data[i:i + EV_SIZE])
            if typ == EV_ABS and code == ABS_X:
                self.rx = val
            elif typ == EV_ABS and code == ABS_Y:
                self.ry = val
            elif typ == EV_KEY and code == BTN_TOUCH:
                if val:
                    self.down = True
                elif self.down:
                    self.down = False
                    taps.append((self.rx, self.ry))
        return taps

    def taps(self, timeout):
        """screen-coordinate taps"""
        if FAKE:
            time.sleep(timeout)
            out, self.fake_taps = self.fake_taps, []
            return out
        out = []
        for rx, ry in self.raw_taps(timeout):
            if self.cal is not None:
                x, y = self.to_screen(rx, ry)
                out.append((int(x), int(y)))
        return out

    def to_screen(self, rx, ry):
        return self.cal.map(rx, ry)

    def save_cal(self, raws, targets):
        """Build the touch map from the calibration taps. Returns 0 if it was saved,
        or a positive number (a mis-tap was detected) if the old calibration is kept."""
        ok, why = TouchMap.check(raws, targets)
        try:                                                 # keep every attempt for diagnosis
            with open(self.cal_file.replace(".json", "_last.json"), "a") as f:
                f.write(json.dumps({"raw": raws, "targets": targets, "ok": ok, "why": why}) + "\n")
        except OSError:
            pass
        if not ok:
            return 99
        json.dump({"model": "mesh", "raw": raws, "targets": targets}, open(self.cal_file, "w"))
        self.cal = TouchMap({"model": "mesh", "raw": raws, "targets": targets})
        return 0


class TouchMap:
    """Raw ADS7846 values -> screen pixels.

    "mesh" (current): the calibration targets form a 3x3 grid; every grid cell is split
    into two triangles and a tap is mapped by linear interpolation inside its triangle
    (extrapolated from the nearest triangle near the screen edge). This follows a worn
    resistive panel whose raw values are bent, which one global formula cannot do.
    Old files with a 2x3 "matrix" (affine) still load."""

    def __init__(self, data):
        if data.get("model") == "mesh":
            R = np.array(data["raw"], float)
            S = np.array(data["targets"], float)
            self.tris = []
            for i, j, k in self.triangles(len(R)):
                A = np.array([[R[i][0], R[j][0], R[k][0]],
                              [R[i][1], R[j][1], R[k][1]],
                              [1.0, 1.0, 1.0]])
                self.tris.append((np.linalg.inv(A), S[[i, j, k]].T))
            self.matrix = None
        else:
            self.matrix = np.array(data["matrix"], float)

    @staticmethod
    def triangles(n):
        side = int(round(n ** 0.5))                          # 3 for a 3x3 grid
        out = []
        for r in range(side - 1):
            for c in range(side - 1):
                a, b = r * side + c, r * side + c + 1
                d, e = a + side, b + side
                out += [(a, b, e), (a, e, d)]
        return out

    @classmethod
    def check(cls, raws, targets):
        """a mis-tap shows up as a folded or squashed triangle in raw space"""
        R = np.array(raws, float)
        S = np.array(targets, float)
        cross = lambda a, b: a[0] * b[1] - a[1] * b[0]       # 2-D cross product = 2 x signed area
        signs = []
        for i, j, k in cls.triangles(len(R)):
            ar = cross(R[j] - R[i], R[k] - R[i])          # raw-space area (signed)
            asc = cross(S[j] - S[i], S[k] - S[i])         # screen-space area (signed)
            signs.append(np.sign(ar * asc))
            if abs(ar) < 0.15 * abs(asc) * (4096.0 / 480) * (4096.0 / 320) * 0.25:
                return False, "triangle %d-%d-%d too small" % (i, j, k)
        if len(set(signs)) != 1:
            return False, "grid folded (a tap far from its cross)"
        return True, "ok"

    def map(self, rx, ry):
        if self.matrix is not None:
            return self.matrix @ np.array([rx, ry, 1.0])
        p = np.array([rx, ry, 1.0])
        best = None
        for inv, S in self.tris:
            w = inv @ p                                      # barycentric weights
            if best is None or w.min() > best[0].min():
                best = (w, S)
        w, S = best
        return S @ w


# ------------------------------------------------------------------ camera (MJPEG via v4l2-ctl)
def camera_controls(power_line, exposure, gain=64):
    """the v4l2 controls for the settings camera_power_line (0 off, 1 50 Hz, 2 60 Hz),
    camera_exposure (0.1 ms; 0 = automatic) and camera_gain (v3.5.4; 0-255, None = leave it).
    Bad values fall back to 60 Hz / 8.3 ms / 64."""
    try:
        pl = max(0, min(2, int(power_line)))
    except (TypeError, ValueError):
        pl = 2
    try:
        ex = int(exposure)
        ex = 0 if ex <= 0 else min(ex, 10000)
    except (TypeError, ValueError):
        ex = 83
    c = {"power_line_frequency": pl}
    if ex:
        c.update(auto_exposure=1, exposure_time_absolute=ex)      # 1 = manual
    else:
        c.update(auto_exposure=3)                                  # 3 = the camera decides
    if gain is not None:
        try:
            c["gain"] = max(0, min(255, int(gain)))
        except (TypeError, ValueError):
            c["gain"] = 64
    return c


class Camera:
    """Shared camera. start() when an app needs it, stop() when it leaves."""

    def __init__(self, dev="/dev/video0", width=640, height=480):
        self.dev, self.width, self.height = dev, width, height
        self.jpeg = None
        self.count = 0
        self.lock = threading.Lock()
        self.proc = None
        self.thread = None
        self.running = False
        self.error = None
        self.users = 0
        # v3.5.3: set before every start, in this order (auto_exposure before the exposure time);
        # egodesk.py fills them from the settings (camera_controls())
        self.controls = camera_controls(2, 83, 64)
        self.control_result = {}                          # what the camera said, for 系統 / the web page
        self.control_actual = {}                          # what the camera really uses (read back)
        self._gen = 0                                     # one number per camera start
        self.applied_streaming = 0                        # times set again while the picture runs

    @property
    def present(self):
        return FAKE or os.path.exists(self.dev)

    def start(self):
        self.users += 1
        if self.running:
            return
        self.running, self.error, self.jpeg = True, None, None
        self.thread = threading.Thread(target=self._fake if FAKE else self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.users = max(0, self.users - 1)
        if self.users:
            return
        self.running = False
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None

    def _set(self, k, v):
        """one control -> "ok" or what v4l2-ctl said"""
        try:
            r = subprocess.run(["v4l2-ctl", "-d", self.dev, "-c", "%s=%d" % (k, int(v))],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=3)
            return "ok" if r.returncode == 0 else \
                (r.stderr.decode("utf-8", "replace").strip().splitlines() or ["失敗"])[-1][:120]
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            return type(e).__name__

    def _get(self, k):
        """what the camera really uses now (int), or None"""
        try:
            r = subprocess.run(["v4l2-ctl", "-d", self.dev, "-C", k],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=3)
            for line in r.stdout.decode("utf-8", "replace").splitlines():
                name, _, val = line.partition(":")
                if name.strip() == k:
                    return int(val.split()[0])
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            pass
        return None

    def apply_controls(self):
        """Set the camera's controls (each on its own, so one the camera lacks does not stop the
        others; a camera without the control just keeps its own setting), then read back what the
        camera really uses (control_actual).

        v3.5.3: this camera adds 5 to the first exposure set right after switching to manual
        (83 -> 88, i.e. 8.8 ms instead of 1/120 s), but takes the same value correctly when it is
        set again. So the exposure is checked and set again, then corrected by the difference
        (e.g. 78 -> 83), at most 4 tries, keeping the try that came closest."""
        self.control_actual = {}
        for k, v in self.controls.items():
            self.control_result[k] = self._set(k, v)
            if self.control_result[k] != "ok":
                continue
            got = self._get(k)
            if k == "exposure_time_absolute" and got is not None and got != int(v):
                want = int(v)
                best, best_set, ask = got, want, want
                for attempt in range(4):
                    # 1st: the same value again (the quirk), then correct by how far off it lands
                    ask = want if attempt == 0 else max(1, min(10000, ask - (got - want)))
                    if self._set(k, ask) != "ok":
                        break
                    got = self._get(k)
                    if got is None:
                        break
                    if abs(got - want) < abs(best - want):
                        best, best_set = got, ask
                    if got == want:
                        break
                if got != best:                          # end on the closest one we found
                    self._set(k, best_set)
                    got = self._get(k)
            self.control_actual[k] = got

    def _after_start(self, gen):
        """v3.5.4: the Logitech C310 on the board puts its own exposure back when the picture
        starts (it still reports ours), so the stripes came back after every camera start.
        Set everything again once frames arrive, and once more 2 s later."""
        for delay in (0.5, 2.0):
            time.sleep(delay)
            if gen != self._gen or not self.running:
                return
            self.apply_controls()
            self.applied_streaming += 1

    def _run(self):
        self._gen += 1
        gen = self._gen
        self.apply_controls()
        self.applied_streaming = 0
        started = False
        cmd = ["v4l2-ctl", "-d", self.dev,
               "--set-fmt-video=width=%d,height=%d,pixelformat=MJPG" % (self.width, self.height),
               "--stream-mmap", "--stream-count=0", "--stream-to=-"]
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        except OSError as e:
            self.error = str(e)
            self.running = False
            return
        buf = b""
        while self.running:
            chunk = self.proc.stdout.read(65536)
            if not chunk:
                self.error = "camera stream ended"
                break
            buf += chunk
            while True:
                s = buf.find(b"\xff\xd8")
                if s < 0:
                    buf = b""
                    break
                e = buf.find(b"\xff\xd9", s + 2)
                if e < 0:
                    buf = buf[s:]
                    break
                with self.lock:
                    self.jpeg = buf[s:e + 2]
                    self.count += 1
                buf = buf[e + 2:]
                if not started:
                    started = True
                    threading.Thread(target=self._after_start, args=(gen,), daemon=True,
                                     name="camera-controls").start()
        self.running = False

    def _fake(self):
        t = 0
        while self.running:
            im = Image.new("RGB", (640, 480), (70 + (t * 3) % 60, 60, 80))
            d = ImageDraw.Draw(im)
            r = 90 + (t % 20)
            d.ellipse([320 - r, 240 - r, 320 + r, 240 + r], fill=(205, 40, 70))
            b = BytesIO()
            im.save(b, "JPEG", quality=80)
            with self.lock:
                self.jpeg = b.getvalue()
                self.count += 1
            t += 1
            time.sleep(0.1)

    def latest(self):
        with self.lock:
            return self.jpeg, self.count


def decode_jpeg(jpeg, size=(320, 240)):
    im = Image.open(BytesIO(jpeg))
    im.draft("RGB", size)
    im = im.convert("RGB")
    if im.size != size:
        im = im.resize(size)
    return im


def split_mjpeg(data):
    """split concatenated JPEG frames (our .mjpeg clip format)"""
    frames, pos = [], 0
    while True:
        s = data.find(b"\xff\xd8", pos)
        if s < 0:
            break
        e = data.find(b"\xff\xd9", s + 2)
        if e < 0:
            break
        frames.append((s, e + 2))
        pos = e + 2
    return frames
