#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""突變測試（mutation testing）：故意把電路改錯，看 testbench 抓不抓得到。

    python3 tb/mutation_test.py        （需要 iverilog、make、riscv64-unknown-elf-gcc；約 1～3 分鐘）

先跑一次沒改過的電路（必須全過），再逐一植入 12 種錯誤，每次只改一處。
只在暫存資料夾裡修改，不會動到 rtl/。全部抓到時結束碼是 0。
"""
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIMIT = 300                     # 秒；改錯後卡住不結束，也算抓到

# (檔案, 原本, 改成, 這個錯誤是什麼)
MUTANTS = [
    ("led_irq_ctrl.v", "assign irq     = pending_reg & mask_reg;", "assign irq     = pending_reg;", "中斷遮罩失效"),
    ("led_irq_ctrl.v", "db_cnt >= DEBOUNCE_CYCLES - 1", "db_cnt >= 0", "按鈕沒有去彈跳"),
    ("led_irq_ctrl.v", "pending_reg <= 1'b0;                   // write-1-to-clear", "pending_reg <= 1'b1;", "中斷清不掉"),
    ("mailbox.v", "else if (a_ack)        pend_a <= 1'b0;", "else if (a_ack)        pend_a <= 1'b1;", "信箱的中斷清不掉"),
    ("mailbox.v", "seq_a <= seq_a + 32'd1;", "seq_a <= seq_a + 32'd2;", "訊息次數算錯"),
    ("mailbox.v", "(a_ri[9:3] == 7'h04) ? r2a[a_ri[2:0]]", "(a_ri[9:3] == 7'h04) ? a2r[a_ri[2:0]]", "讀到自己送出的訊息"),
    ("flower_feat.v", "(dd >= c_th) || (mx < d_th)", "(dd >= c_th) && (mx < d_th)", "藥材的判斷規則寫錯"),
    ("flower_feat.v", "hsv_hist[hidx_r] + 16'd1", "hsv_hist[hidx_r] + 16'd2", "顏色多加一次"),
    ("flower_feat.v", "(X >= 2 && Y >= 2)", "(X >= 1 && Y >= 2)", "3x3 視窗還沒湊齊就開始算"),
    # 拿掉的是 !pix_go：上一個像素還沒取走就收下一個，會漏像素。只拿掉 (st == S_IDLE) 不算錯誤：像素在 S_A
    # 就用完了，提早收下一個只是先放著，結果相同（等價突變，2026-12-31 試過，6 張影像全部相同）。
    ("flower_feat.v", "(st == S_IDLE) && !pix_go &&\n", "(st == S_IDLE) &&\n", "上一個像素還沒取走就收下一個"),
    ("flower_feat.v", "pix_cnt == NPIX - 1", "pix_cnt == NPIX - 2", "少算最後一個像素"),
    ("flower_feat.v", "if (clr_idx < 9)", "if (clr_idx < 8)", "上一張的方向計數沒有清乾淨"),
]


def sh(cmd, cwd):
    try:
        p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=LIMIT)
        return p.returncode, p.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return -1, "TIMEOUT"


def bench(top, d):
    """在 d 裡跑一個 testbench -> True = 全部通過"""
    tb, rtl = os.path.join(d, "tb"), "../rtl/"
    if top == "led_irq_ctrl.v":
        src, good = ["tb_led_irq_ctrl.v", rtl + "led_irq_ctrl.v"], "ALL PASS"
    elif top == "mailbox.v":
        src, good = ["tb_rv_system.v", "axil_bfm.v", rtl + "rv_subsys.v", rtl + "picorv32.v", "../riscv/sim/rv_fw_ram.v",
                     rtl + "mailbox.v", rtl + "led_irq_ctrl.v"], "TB_ERRORS 0"
    else:
        src, good = ["tb_flower_feat.v", "axil_bfm.v", "flower_feat_v2_ref.v", rtl + "flower_feat.v"], "TB_ERRORS 0"
    rc, out = sh(["iverilog", "-g2005", "-o", "t.vvp"] + src, tb)
    if rc:
        raise RuntimeError("編譯失敗：\n" + out)          # 改錯後編譯不過不算數
    rc, out = sh(["vvp", "-n", "t.vvp"], tb)
    ok = rc == 0 and good in out and "FAIL" not in out
    if ok and top == "flower_feat.v":
        ok = sh([sys.executable, "check_flower_feat.py"], tb)[0] == 0
    return ok


def one(base, i, m):
    d = os.path.join(base, "m%02d" % i)
    for sub in ("rtl", "tb", "riscv"):
        shutil.copytree(os.path.join(base, "src", sub), os.path.join(d, sub))
    top = m[0]
    if m[1] is not None:
        p = os.path.join(d, "rtl", top)
        s = open(p, encoding="utf-8").read()
        if s.count(m[1]) != 1:
            raise RuntimeError("%s 找不到（或不只一處）：%s" % (top, m[1]))
        open(p, "w", encoding="utf-8").write(s.replace(m[1], m[2]))
    return bench(top, d)


def main():
    base = tempfile.mkdtemp(prefix="mutation_")
    try:
        for sub in ("rtl", "tb", "riscv"):
            shutil.copytree(os.path.join(ROOT, sub), os.path.join(base, "src", sub))
        rc, out = sh(["make", "-s", "-C", "riscv", "sim"], os.path.join(base, "src"))
        if rc:
            raise RuntimeError("韌體編譯失敗：\n" + out)
        sh([sys.executable, "gen_images.py", "."], os.path.join(base, "src", "tb"))
        jobs = [(t, None, None, "沒有修改") for t in ("led_irq_ctrl.v", "mailbox.v", "flower_feat.v")] + MUTANTS
        with ThreadPoolExecutor(os.cpu_count() or 2) as ex:
            res = list(ex.map(lambda a: one(base, *a), enumerate(jobs)))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    bad = 0
    for (top, old, _, what), ok in zip(jobs, res):
        if old is None:
            good, s = ok, "全部通過" if ok else "沒過！"
        else:
            good, s = not ok, "沒抓到！" if ok else "抓到"
        bad += not good
        print("%-4s  %-15s  %s：%s" % ("PASS" if good else "FAIL", top, what, s))
    caught = sum(not ok for j, ok in zip(jobs, res) if j[1] is not None)
    print("植入 %d 種錯誤，抓到 %d 種" % (len(MUTANTS), caught))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
