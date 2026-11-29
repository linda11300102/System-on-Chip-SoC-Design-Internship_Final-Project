"""storage.py - storage space for the System Info app and MQTT status."""
import os
import shutil

DEFAULT_ITEMS = [
    ("USB 系統碟", "/", "disk"),
    ("SD 卡", "/boot/sd", "disk"),
    ("辨識結果", "/home/ego/herb/results", "dir"),
    ("訓練資料", "/home/ego/herb/training", "dir"),
]
WARN_PCT = 90


def dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path, onerror=lambda e: None):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


def info(items=DEFAULT_ITEMS):
    """List of dicts: name, path, kind, used, total (disk only), pct, warn, ok."""
    out = []
    for name, path, kind in items:
        d = {"name": name, "path": path, "kind": kind, "ok": os.path.exists(path)}
        if not d["ok"]:
            out.append(d)
            continue
        if kind == "disk":
            u = shutil.disk_usage(path)
            d.update(used=u.used, total=u.total, free=u.free,
                     pct=round(100.0 * u.used / u.total, 1) if u.total else 0.0)
            d["warn"] = d["pct"] >= WARN_PCT
        else:
            d.update(used=dir_size(path))
        out.append(d)
    return out


def lines(items=DEFAULT_ITEMS):
    """Text lines for the screen, e.g. 'USB 系統碟  12.3 GB / 28.6 GB  43%'."""
    res = []
    for d in info(items):
        if not d["ok"]:
            res.append(f"{d['name']}  (未掛載)")
        elif d["kind"] == "disk":
            res.append(f"{d['name']}  {human(d['used'])} / {human(d['total'])}  {d['pct']:.0f}%")
        else:
            res.append(f"{d['name']}  {human(d['used'])}")
    return res


def draw_bars(draw_ctx, x, y, w, font, items=DEFAULT_ITEMS, row_h=34, bar_h=8):
    """Draw name, numbers and a usage bar per disk; red bar when >= 90 %."""
    for d in info(items):
        if not d["ok"]:
            draw_ctx.text((x, y), f"{d['name']}：未掛載", fill=(160, 160, 160), font=font)
        elif d["kind"] == "disk":
            draw_ctx.text((x, y), f"{d['name']}  {human(d['used'])} / {human(d['total'])}  {d['pct']:.0f}%",
                          fill=(255, 255, 255), font=font)
            by = y + row_h - bar_h - 4
            draw_ctx.rectangle((x, by, x + w, by + bar_h), outline=(120, 120, 120))
            fw = int(w * min(d["pct"], 100) / 100)
            col = (220, 60, 60) if d["warn"] else (60, 160, 240)
            if fw > 0:
                draw_ctx.rectangle((x, by, x + fw, by + bar_h), fill=col)
        else:
            draw_ctx.text((x, y), f"{d['name']}  {human(d['used'])}", fill=(200, 200, 200), font=font)
        y += row_h
    return y
