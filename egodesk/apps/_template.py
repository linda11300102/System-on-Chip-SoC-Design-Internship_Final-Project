# -*- coding: utf-8 -*-
"""
新增功能的範本：複製成 apps/myapp.py（檔名不要底線開頭），改 NAME / ICON / COLOR / ORDER，
重新啟動桌面後就會出現在桌面上。

ICON 可用：camera video folder training font info power touch photo generic
"""
from ego.app import App
from ego.ui import Button


class MyApp(App):
    NAME = "我的功能"
    ICON = "generic"
    COLOR = (80, 120, 200)
    ORDER = 55

    def __init__(self, ui):
        super().__init__(ui)
        self.n = 0

    def add(self):
        self.n += 1

    def render(self, img, d):
        th = self.ui.theme
        d.text((240, 120), "按了 %d 次" % self.n, font=self.ui.font(24), fill=th["fg"], anchor="mm")
        self.buttons.append(Button((170, 200, 140, 70), "按我", self.add, "primary"))
