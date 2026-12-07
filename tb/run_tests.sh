#!/bin/sh
# Run all hardware unit tests (Icarus Verilog + Python 3). Linux / WSL / Git Bash.
#   sh run_tests.sh
set -e
cd "$(dirname "$0")"
R=../rtl
echo "== led_irq_ctrl"
iverilog -g2005 -o led.vvp tb_led_irq_ctrl.v $R/led_irq_ctrl.v && vvp -n led.vvp | grep -E "ALL PASS|FAIL"
echo "== flower_feat v3 (vs v2, stream, projections)  ~1 min"
python3 gen_images.py .
iverilog -g2005 -o ff.vvp tb_flower_feat.v axil_bfm.v flower_feat_v2_ref.v $R/flower_feat.v 2>/dev/null
vvp -n ff.vvp | grep -E "clk/pixel|TB_ERRORS"
python3 check_flower_feat.py | tail -1
echo "== flower_feat memory accesses per image (docs/PPA.md)"
iverilog -g2005 -o mc.vvp tb_memcount.v axil_bfm.v $R/flower_feat.v
vvp -n mc.vvp | grep -vE "finish"
echo "== RISC-V + mailbox + led_irq_ctrl (firmware built with -DSIM)"
make -s -C ../riscv sim >/dev/null
iverilog -g2005 -o rv.vvp tb_rv_system.v axil_bfm.v $R/rv_subsys.v $R/picorv32.v ../riscv/sim/rv_fw_ram.v $R/mailbox.v $R/led_irq_ctrl.v
vvp -n rv.vvp | grep -E "FAIL|TB_ERRORS"
rm -f *.vvp
