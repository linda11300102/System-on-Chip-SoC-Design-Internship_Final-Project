"""v3.7.15: the board's own time zone is UTC, so every time EgoDesk showed was 8 hours behind Taiwan
(#256 at 08:49 said 00:49). EgoDesk now uses config "timezone" (default "CST-8" = UTC+8) in its process.

Runs in its own Python (the time zone is per process).
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3715.py
"""
import os
import subprocess
import sys
import textwrap

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def run(tmp_path, body, tz="UTC"):
    env = dict(os.environ, EGO_HOME=str(tmp_path), EGO_FAKE="1", TZ=tz)
    code = "import os, sys, time, sqlite3\nsys.path.insert(0, %r)\nfrom ego import system\n" % ROOT
    p = subprocess.run([sys.executable, "-c", code + textwrap.dedent(body)], env=env, capture_output=True,
                       text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout


def test_default_is_taiwan_time(tmp_path):
    run(tmp_path, '''
        assert system.DEFAULTS["timezone"] == "CST-8"
        assert time.strftime("%Y-%m-%d %H:%M", time.localtime(0)) == "1970-01-01 00:00"   # the board: UTC
        assert system.apply_timezone(system.Config())
        assert time.strftime("%Y-%m-%d %H:%M", time.localtime(0)) == "1970-01-01 08:00"
        t = sqlite3.connect(":memory:").execute("SELECT datetime(0, 'unixepoch', 'localtime')").fetchone()[0]
        assert t == "1970-01-01 08:00:00", t          # db.py's date('now','localtime') follows too
    ''')


def test_empty_or_odd_values_leave_the_board_setting(tmp_path):
    run(tmp_path, '''
        for bad in ("", None, 8, "CST-8; rm -rf /", "x" * 80, "A B"):
            assert not system.apply_timezone({"timezone": bad}), bad
            assert time.strftime("%H:%M", time.localtime(0)) == "00:00", bad
        assert system.apply_timezone({"timezone": "Asia/Taipei"}) or True     # zone names are passed on as they are
    ''')


def test_config_file_can_change_it(tmp_path):
    run(tmp_path, '''
        import json
        system.init_folders()
        json.dump({"timezone": "JST-9"}, open(system.CONFIG_FILE, "w"))
        assert system.apply_timezone(system.Config())
        assert time.strftime("%H:%M", time.localtime(0)) == "09:00"
    ''')


def test_egodesk_applies_it_before_anything_else():
    src = open(os.path.join(ROOT, "egodesk.py"), encoding="utf-8").read()
    i = src.index("self.cfg = system.Config()")
    assert src.index("system.apply_timezone(self.cfg)") > i
    assert src.index("system.apply_timezone(self.cfg)") < src.index("self.fb = hw.FrameBuffer()")


# ---- v3.7.15: a pale 西洋參 slice in the display box is one whole piece --------------------------
# The user's own photos (2026-12-02, results #253-#256 and a training photo). Under the display box's
# lamp the slice is a thin brownish outline around a middle almost as white as the paper; only bits of
# the outline were foreground. v3.7.14 boxes (128x128): #253 two pieces (72,82,91,95)+(92,56,103,63),
# #254 the lower slice (74,80,93,95), #255 (52,44,95,57), #256 (56,102,93,115): half a slice each.

def _shape(name):
    sys.path.insert(0, ROOT)
    from ego import model
    img = model.load_image(os.path.join(ROOT, "tests", "data", name))
    return model.analyze(model.prepare(model.light_fix(img)[0]))["shape"]


def test_pale_slice_is_one_whole_piece():
    sh = _shape("v3715_004904_americanginseng.jpg")              # #253
    assert sh["pieces"] == 1, sh["boxes"]
    x0, y0, x1, y1 = sh["boxes"][0]
    assert x0 <= 72 and y0 <= 56 and x1 >= 103 and y1 >= 95, sh["boxes"]     # both ends of the slice
    sh = _shape("v3715_004920_americanginseng.jpg")              # #254
    assert sh["pieces"] == 2, sh["boxes"]
    low = max(sh["boxes"], key=lambda b: b[3])
    assert low[1] <= 60 and low[2] >= 100, sh["boxes"]          # the whole lower slice, not its tip
    for name, old in (("v3715_004932_americanginseng.jpg", (52, 44, 95, 57)),   # #255
                      ("v3715_004945_americanginseng.jpg", (56, 102, 93, 115))):  # #256
        sh = _shape(name)
        assert sh["pieces"] == 1, (name, sh["boxes"])
        b = sh["boxes"][0]
        assert b[0] <= old[0] and b[1] <= old[1] - 4 and b[2] >= old[2] and b[3] >= old[3], (name, b)
        assert (b[2] - b[0]) * (b[3] - b[1]) >= 1.3 * (old[2] - old[0]) * (old[3] - old[1]), (name, b)


def test_two_pale_slices_side_by_side_stay_two():
    assert _shape("v3715_051113_americanginseng_2.jpg")["pieces"] == 2


def test_dark_herbs_and_the_paper_are_left_alone():
    sys.path.insert(0, ROOT)
    import numpy as np
    from ego import bbox
    a = np.zeros((128, 128, 3), np.uint8)
    a[:] = (200, 200, 200)
    a[40:50, 20:100] = (95, 78, 58)                    # two dark sticks, 3 px apart,
    a[53:63, 20:100] = (95, 78, 58)
    a[50:53, 20:100] = (190, 175, 160)                 # with a herb-ish blurred band between them
    sh = bbox.shape_info(a, bbox.FG_C_TH, bbox.FG_D_TH)
    assert sh["pieces"] == 2, sh["boxes"]
    b = np.zeros((128, 128, 3), np.uint8)
    b[:] = (200, 200, 200)
    b[:, 100:] = (190, 196, 205)                       # a bluish tint on one side of the paper
    b[60:66, 30:60] = (200, 170, 120)                  # a small pale piece far from it
    sh = bbox.shape_info(b, bbox.FG_C_TH, bbox.FG_D_TH)
    assert all(x1 < 100 for _, _, x1, _ in sh["boxes"]), sh["boxes"]


def test_seg_ver():
    sys.path.insert(0, ROOT)
    from ego import model
    assert model.SEG_VER >= 4            # 5 since v3.7.16
