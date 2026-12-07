"""Unit tests for the EgoDesk v3 helpers (bbox, storage, MQTT message, RISC-V link)."""
import json, os, struct, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest
from ego import bbox, storage, mqtt_link, rv_link

def blob_image(x0=30, y0=40, x1=90, y1=100):
    img = np.full((128, 128, 3), 235, np.uint8)
    img[y0:y1 + 1, x0:x1 + 1] = (170, 80, 50)
    return img

def test_projection_matches_rule():
    rows, cols, n = bbox.projections_sw(blob_image())
    assert n == 61 * 61 and rows[40] == 61 and rows[39] == 0 and cols[90] == 61

def test_bbox_rectangle():
    rows, cols, n = bbox.projections_sw(blob_image())
    assert bbox.find_bbox(rows, cols, n) == (30, 40, 90, 100)

def test_bbox_ignores_stray_pixels():
    img = blob_image()
    img[5, 5] = img[120, 3] = img[2, 126] = (0, 0, 0)          # 3 dark specks
    rows, cols, n = bbox.projections_sw(img)
    assert bbox.find_bbox(rows, cols, n) == (30, 40, 90, 100)

def test_no_herb():
    img = np.full((128, 128, 3), 235, np.uint8)
    img[60:65, 60:65] = (0, 0, 0)                                  # 25 px only
    rows, cols, n = bbox.projections_sw(img)
    assert bbox.find_bbox(rows, cols, n) is None

def test_dark_herb_counts_as_foreground():
    img = blob_image(); img[40:101, 30:91] = (60, 60, 60)           # grey but dark
    rows, cols, n = bbox.projections_sw(img)
    assert bbox.find_bbox(rows, cols, n) == (30, 40, 90, 100)

def test_matches_rtl_testbench_model():
    tb = os.path.join(os.path.dirname(__file__), "..", "..", "tb")
    if not os.path.isfile(os.path.join(tb, "gen_images.py")):
        pytest.skip("needs tb/gen_images.py from the GitHub repo (not in the sd_step2 package)")
    sys.path.insert(0, tb)
    from gen_images import IMAGES, proj
    for name, px in IMAGES:
        a = np.array(px, np.uint32).reshape(128, 128)
        rgb = np.stack([(a >> 16) & 255, (a >> 8) & 255, a & 255], axis=2).astype(np.uint8)
        assert bbox.projections_sw(rgb) == proj(px), name

def test_to_screen_full_and_offset():
    assert bbox.to_screen((0, 0, 127, 127), (80, 0, 480, 480), (0, 0, 256, 256)) == (0, 0, 255, 255)
    assert bbox.to_screen((32, 32, 95, 95), (80, 0, 480, 480), (100, 20, 256, 256)) == (164, 84, 291, 211)
    assert bbox.to_screen(None, (0, 0, 1, 1), (0, 0, 1, 1)) is None

def test_style_levels():
    assert bbox.style(0.82)[0] == bbox.GREEN and bbox.style(0.82)[1] == ""
    assert bbox.style(0.5)[0] == bbox.YELLOW and bbox.style(0.2)[0] == bbox.GREY

def test_smoother():
    s = bbox.BoxSmoother(3)
    s.push((0, 0, 10, 10)); s.push((3, 3, 13, 13))
    assert s.push((6, 6, 16, 16)) == (3, 3, 13, 13)
    assert s.push(None) is None and s.push((1, 1, 2, 2)) == (1, 1, 2, 2)

def test_draw_runs():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (480, 320)); d = ImageDraw.Draw(im)
    bbox.draw(d, (10, 5, 100, 100), bbox.GREEN, "玫瑰花 82%")
    assert im.getpixel((10, 50)) == bbox.GREEN

def test_storage(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "a" / "x.bin").write_bytes(b"\0" * 5000)
    items = [("disk", str(tmp_path), "disk"), ("dir", str(tmp_path / "a"), "dir"),
             ("missing", str(tmp_path / "nope"), "disk")]
    info = storage.info(items)
    assert info[0]["total"] > 0 and 0 <= info[0]["pct"] <= 100
    assert info[1]["used"] == 5000 and info[2]["ok"] is False
    lines = storage.lines(items)
    assert "未掛載" in lines[2] and "4.9 KB" in lines[1]
    assert storage.human(1536) == "1.5 KB" and storage.human(10) == "10 B"

def test_storage_matches_df():
    import shutil
    d = storage.info([("root", "/", "disk")])[0]
    assert d["total"] == shutil.disk_usage("/").total

def test_mqtt_result_json():
    m = mqtt_link.make_result([("玫瑰花", 0.8234), ("月季花", 0.1), ("黨參", 0.05)],
                              (30, 40, 90, 100), "photo", 5.512, True, now=0)
    s = json.dumps(m, ensure_ascii=False)
    back = json.loads(s)
    assert back["top3"][0] == ["玫瑰花", 0.8234] and back["bbox"] == [30, 40, 90, 100]
    assert back["feat_ms"] == 5.51 and back["fpga"] is True and back["mode"] == "photo"

def test_mqtt_without_broker_does_not_raise():
    link = mqtt_link.MqttLink(host="127.0.0.1", port=1)       # nothing listens there
    assert link.publish_result([("a", 1.0)]) is False          # not connected -> False
    link.stop()

def test_mqtt_video_rate_limit():
    link = mqtt_link.MqttLink(host=None)
    link.connected = True
    sent = []
    link._pub = lambda name, payload, retain=False, qos=0: sent.append(name) or True
    assert link.publish_result([("a", 1)], mode="video") is True
    assert link.publish_result([("a", 1)], mode="video") is False   # within 0.5 s
    assert link.publish_result([("a", 1)], mode="photo") is True    # photos always go

def test_rv_pack():
    d = rv_link.pack(rv_link.RESULT, 2, 88)
    assert len(d) == 32 and struct.unpack("<8I", d)[:3] == (2, 2, 88)
    assert rv_link.unpack(d)[0] == 2

def test_rv_link_without_device():
    r = rv_link.RvLink(dev="/nonexistent/egombox")
    assert r.start() is False and r.result(2, 0.88) is False


# ---------------- EgoDesk integration (no board needed)
from PIL import Image, ImageDraw
from ego import model, fpga

def _scene(herb=True):
    img = Image.new("RGB", (320, 240), (232, 230, 224))
    if herb:
        ImageDraw.Draw(img).ellipse((120, 70, 230, 175), fill=(160, 72, 48))
    return img

def test_predict_returns_box_and_crop():
    model.USE_HW = False
    r = model.Recognizer({"model": "demo"}).predict(_scene())
    assert r["found"] and r["crop"] == (58, 18, 204)
    x0, y0, x1, y1 = r["bbox"]
    # ellipse 120..230 x 70..175 in the 320x240 preview -> inside the 128 crop
    l, t, s = r["crop"]
    sx0, sy0 = l + x0 * s / 128, t + y0 * s / 128
    sx1, sy1 = l + (x1 + 1) * s / 128, t + (y1 + 1) * s / 128
    assert abs(sx0 - 120) < 4 and abs(sx1 - 230) < 4 and abs(sy0 - 70) < 4 and abs(sy1 - 175) < 4
    json.dumps(r)

def test_predict_no_herb():
    model.USE_HW = False
    r = model.Recognizer({"model": "demo"}).predict(_scene(False))
    assert r["found"] is False and r["bbox"] is None

def test_fpga_analyze_parses_v3_result(monkeypatch):
    words = list(range(236)) + [3721] + [7] * 128 + [9] * 128 + [1, 2300, 2600]
    raw = struct.pack("<496I", *words)
    ff = fpga.FlowerFeat.__new__(fpga.FlowerFeat)
    import threading
    ff.lock, ff.fd, ff.error = threading.Lock(), 99, None
    monkeypatch.setattr(fpga.os, "write", lambda fd, b: len(b))
    monkeypatch.setattr(fpga.os, "read", lambda fd, n: raw[:n])
    out = ff.analyze(np.zeros((128, 128, 3), np.uint8))
    assert out["counts"][235] == 235 and out["fg_count"] == 3721
    assert out["rows"][0] == 7 and out["cols"][127] == 9
    assert out["mode"] == "dma" and out["xfer_us"] == 2300 and out["total_us"] == 2600

def test_fpga_analyze_v2_driver(monkeypatch):
    raw = struct.pack("<236I", *range(236))                    # old driver: only 944 bytes
    ff = fpga.FlowerFeat.__new__(fpga.FlowerFeat)
    import threading
    ff.lock, ff.fd, ff.error = threading.Lock(), 99, None
    monkeypatch.setattr(fpga.os, "write", lambda fd, b: len(b))
    monkeypatch.setattr(fpga.os, "read", lambda fd, n: raw)
    out = ff.analyze(np.zeros((128, 128, 3), np.uint8))
    assert out["rows"] is None and len(out["counts"]) == 236


# ---------------- v3.1: pieces + shape features (FEAT_VER 4)
def _scene2(shapes):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (640, 480), (150, 155, 160))
    d = ImageDraw.Draw(im)
    for kind, args in shapes:
        if kind == "ell":
            d.ellipse(args, fill=(200, 170, 120))
        else:
            d.line(args, fill=(180, 140, 80), width=22)
    return im


def test_pieces_and_shape():
    from ego import model
    one = model.analyze(model.prepare(_scene2([("ell", (280, 220, 380, 290))])))["shape"]
    two = model.analyze(model.prepare(_scene2([("ell", (220, 220, 300, 280)), ("ell", (340, 230, 420, 290))])))["shape"]
    stick = model.analyze(model.prepare(_scene2([("stick", (260, 300, 380, 180))])))["shape"]
    empty = model.analyze(model.prepare(_scene2([])))["shape"]
    assert (one["pieces"], two["pieces"], stick["pieces"], empty["pieces"]) == (1, 2, 1, 0)
    assert stick["elong"] > 3 * one["elong"]          # a stick is long, a slice is not
    assert stick["fill"] < 0.5 < one["fill"]          # a diagonal stick fills little of its box


def test_feature_vector_has_shape():
    from ego import model
    f = model.features(_scene2([("stick", (260, 300, 380, 180))]))
    assert f.shape == (model.N_FEAT,) and model.FEAT_VER >= 4
    assert f[-2] > 1.0                                # log(elongation) of a stick


def test_multi_object_recognition():
    """train on single-herb photos, then one photo with two different herbs -> two boxes, two names"""
    from PIL import Image, ImageDraw
    from ego import model
    model.USE_HW = False
    rng = np.random.default_rng(0)

    def photo(items):
        im = Image.new("RGB", (640, 480), (150, 155, 160))
        d = ImageDraw.Draw(im)
        for kind, x, y in items:
            if kind == "slice":
                d.ellipse((x, y, x + 90, y + 60), fill=(205, 185, 140))
            else:
                d.line((x, y + 70, x + 110, y), fill=(70, 40, 25), width=20)
        return im

    X, y = [], []
    for k, kind in enumerate(("slice", "stick")):
        for _ in range(6):
            v, vf = model.image_vectors(photo([(kind, int(rng.integers(200, 330)), int(rng.integers(150, 260)))]))
            X += v + vf
            y += [k] * (len(v) + len(vf))
    X = np.array(X)
    mu, sd = X.mean(0), X.std(0) + 1e-6
    W, b = model.train_softmax((X - mu) / sd, np.array(y), 2, iters=200)
    rec = model.Recognizer({"model": "demo"})
    rec.reload = lambda: None
    rec.model = {"W": W, "b": b, "mu": mu, "sd": sd, "classes": ["西洋參", "丹參"]}
    rec.info = {"label": "test"}
    r = rec.predict(photo([("slice", 180, 200), ("stick", 380, 190)]))
    assert r["pieces"] == 2 and len(r["objects"]) == 2
    names = sorted(o["label"] for o in r["objects"])
    assert names == ["丹參", "西洋參"] and r["summary"] == {"西洋參": 1, "丹參": 1}
    left = min(r["objects"], key=lambda o: o["box"][0])
    assert left["label"] == "西洋參"                      # the slice is on the left
