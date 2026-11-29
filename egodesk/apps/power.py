# -*- coding: utf-8 -*-
"""電源：重新開機、關機、回到文字主控台、重新啟動桌面。重要動作要按兩次確認。"""
import subprocess
import time

from ego.app import App
from ego.ui import Button


class Power(App):
    NAME = "電源"
    ICON = "power"
    COLOR = (190, 60, 60)
    ORDER = 90

    def __init__(self, ui):
        super().__init__(ui)
        self.armed = None
        self.armed_at = 0

    def open(self):
        self.armed = None

    def confirm(self, name, fn):
        if self.armed == name and time.time() - self.armed_at < 4:
            fn()
        else:
            self.armed, self.armed_at = name, time.time()
            self.ui.toast("再按一次「%s」確認" % name)

    def run(self, *cmd):
        self.ui.toast("執行中…")
        self.ui.shutdown()
        subprocess.Popen(list(cmd))
        self.ui.running = False

    def reload_fonts(self):
        self.ui.fonts.reload()
        self.ui.toast("找到 %d 種字型" % len(self.ui.fonts.available))

    def to_console(self):
        # stop the service (if any) and give tty1 back to the text login
        self.ui.quit()
        subprocess.Popen(["sh", "-c", "sleep 1; systemctl stop egodesk; systemctl start getty@tty1"])

    def render(self, img, d):
        th = self.ui.theme
        d.text((240, 46), "選擇要執行的動作", font=self.ui.font(15), fill=th["dim"], anchor="mm")
        items = [
            ("重新開機", lambda: self.confirm("重新開機", lambda: self.run("systemctl", "reboot")), "normal"),
            ("關機", lambda: self.confirm("關機", lambda: self.run("systemctl", "poweroff")), "danger"),
            ("文字主控台", lambda: self.confirm("文字主控台", self.to_console), "normal"),
            ("重新啟動桌面", lambda: self.confirm("重新啟動桌面",
                                             lambda: self.run("systemctl", "restart", "egodesk")), "normal"),
            ("觸控校正", lambda: self.ui.open("觸控校正"), "normal"),
            ("重新載入字型", self.reload_fonts, "normal"),
        ]
        for i, (lab, fn, kind) in enumerate(items):
            x = 20 + (i % 2) * 225
            y = 60 + (i // 2) * 72
            b = Button((x, y, 215, 66), lab, fn, "danger" if self.armed == lab else kind)
            b.size = 19
            self.buttons.append(b)
        d.text((240, 300), "關機後等 10 秒再拔電源", font=self.ui.font(13), fill=th["dim"], anchor="mm")
