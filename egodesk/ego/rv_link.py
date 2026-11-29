"""rv_link.py - talk to the RISC-V co-processor through /dev/egombox.

RISC-V -> ARM : [0]=1 CAPTURE  [1]=press number  [2]=hardware COUNT
ARM -> RISC-V : [0]=1 BUSY | 2 RESULT [1]=class (0xFF none) [2]=confidence %
                | 3 LEDS [1]=value
"""
import os
import struct
import threading

DEV = "/dev/egombox"
CAPTURE, BUSY, RESULT, LEDS = 1, 1, 2, 3
NONE_CLASS = 0xFF


def pack(cmd, a=0, b=0):
    return struct.pack("<8I", cmd, a & 0xFFFFFFFF, b & 0xFFFFFFFF, 0, 0, 0, 0, 0)


def unpack(data):
    return struct.unpack("<8I", data[:32])


class RvLink:
    def __init__(self, on_capture=None, dev=DEV):
        self.dev = dev
        self.on_capture = on_capture
        self.ok = os.path.exists(dev)
        self._stop = False
        self.last = None

    def start(self):
        if not self.ok:
            return False
        threading.Thread(target=self._loop, daemon=True).start()
        return True

    def _loop(self):
        try:
            fd = os.open(self.dev, os.O_RDWR)
        except OSError:
            self.ok = False
            return
        while not self._stop:
            try:
                w = unpack(os.read(fd, 32))
            except OSError:
                continue
            self.last = w
            if w[0] == CAPTURE and self.on_capture:
                self.on_capture(press=w[1], hw_count=w[2])

    def _send(self, data):
        if not self.ok:
            return False
        try:
            fd = os.open(self.dev, os.O_WRONLY)
            try:
                os.write(fd, data)
            finally:
                os.close(fd)
            return True
        except OSError:
            return False

    def busy(self):
        return self._send(pack(BUSY))

    def result(self, cls_index, conf):
        c = NONE_CLASS if cls_index is None else int(cls_index)
        return self._send(pack(RESULT, c, int(round(conf * 100))))

    def leds(self, value):
        return self._send(pack(LEDS, value & 3))

    def heartbeat(self):
        for p in ("/sys/class/egombox/egombox/heartbeat", "/sys/class/misc/egombox/heartbeat"):
            try:
                with open(p) as f:
                    return int(f.read())
            except (OSError, ValueError):
                pass
        return None
