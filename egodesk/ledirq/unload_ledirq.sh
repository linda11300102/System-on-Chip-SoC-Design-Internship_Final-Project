#!/bin/sh
# unload_ledirq.sh (v3) - remove ledirq.ko and give led_irq_ctrl back to the RISC-V
D=/opt/ego/drivers
grep -q "^ledirq " /proc/modules && rmmod ledirq
[ -e /dev/egombox ] && "$D/mboxtest" take
echo "ledirq unloaded, RISC-V owns BTNC/LEDs again"
