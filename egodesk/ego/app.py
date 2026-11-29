# -*- coding: utf-8 -*-
"""Base class for EgoDesk apps. Copy apps/_template.py to start a new one."""


class App:
    NAME = ""                 # shown under the icon and in the title bar
    ICON = "generic"          # camera video folder training font info power touch photo generic
    COLOR = (70, 110, 160)    # icon tile colour
    ORDER = 50                # position on the desktop
    TITLE_BAR = True          # draw "◀ 桌面" bar on top (height 30)
    SHOW_ON_DESKTOP = True
    RAW_TOUCH = False         # True: the app reads ui.touch itself (calibration)

    def __init__(self, ui):
        self.ui = ui
        self.buttons = []
        self.dirty = True

    def open(self):
        """called when the app is shown"""

    def close(self):
        """called when leaving the app (stop camera etc.)"""

    def render(self, img, d):
        """draw the whole app (below the title bar) and append Buttons to self.buttons"""

    def tick(self, now):
        """called ~30x per second; may blit directly with self.ui.fb.blit()"""

    def tap(self, x, y):
        """tap that did not hit a button"""
