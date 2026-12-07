"""v3.7.6: the 系統 page shows the web page's version and the board's; both come from one place each
and must be the same in a release.

    EGO_FAKE=1 python3 -m pytest -q tests/test_v376.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from ego import webserver  # noqa: E402


def test_web_page_and_board_have_the_same_version():
    js = open(os.path.join(HERE, "..", "web", "app.js"), encoding="utf-8").read()
    m = re.search(r'^const VERSION = "([0-9.]+)";', js, re.M)
    assert m and m.group(1) == webserver.VERSION, (m and m.group(1), webserver.VERSION)


def test_system_info_carries_the_version():
    assert webserver.system_info()["version"] == webserver.VERSION
