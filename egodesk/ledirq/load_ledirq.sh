#!/bin/sh
# load_ledirq.sh (v3) - HW4: hand led_irq_ctrl from the RISC-V to the ARM and load ledirq.ko
#   the node led-irq-ctrl@40000000 is already in system.dtb (no overlay any more)
D=/opt/ego/drivers
[ -e /dev/egombox ] && "$D/mboxtest" release
grep -q "^ledirq " /proc/modules || insmod "$D/ledirq.ko" || exit 1
dmesg | grep led_irq | tail -n 1
ls -l /dev/ledirq && grep ledirq /proc/interrupts
