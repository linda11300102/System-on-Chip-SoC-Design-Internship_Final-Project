#!/bin/sh
# demo_driver.sh - the whiteboard sequence for one driver, for the demo video:
#   insmod -> lsmod -> ls /dev -> ./app (works) -> rmmod -> lsmod -> ./app (fails)
#
#   sudo sh demo_driver.sh ledirq        (HW4: button / LED, ISR)
#   sudo sh demo_driver.sh flower_feat   (feature IP + DMA)
#   sudo sh demo_driver.sh egombox       (ARM <-> RISC-V mailbox)
D=$(dirname "$(readlink -f "$0")")
M=${1:-ledirq}
case $M in
  ledirq)      APP="$D/ledirqtest info";;
  flower_feat) APP="$D/fftest";;
  egombox)     APP="$D/mboxtest status";;
  *) echo "usage: sudo sh $0 ledirq|flower_feat|egombox"; exit 1;;
esac
[ "$(id -u)" = 0 ] || { echo "please run with sudo"; exit 1; }
step() { echo; echo "================ $*"; sleep 1; }

# the RISC-V normally owns led_irq_ctrl: hand it to the ARM for ledirq.ko
if [ "$M" = ledirq ] && [ -e /dev/egombox ]; then
  step "0. RISC-V: release led_irq_ctrl to the ARM   ./mboxtest release"
  "$D/mboxtest" release; "$D/mboxtest" status | head -n 1
fi
# EgoDesk keeps /dev/flower_feat and /dev/egombox open: stop it during the demo
RESTART=
if [ "$M" != ledirq ] && systemctl is-active -q egodesk 2>/dev/null; then
  systemctl stop egodesk; RESTART=1
fi
grep -q "^$M " /proc/modules && rmmod "$M"

step "1. insmod $M.ko"
insmod "$D/$M.ko" || exit 1
step "2. lsmod | grep $M"
lsmod | grep -E "^Module|^$M"
dmesg | grep -iE "$M|led_irq|flower|mailbox" | tail -n 2
step "3. ls -l /dev/$M   (c = character device, major, minor)"
ls -l /dev/$M; grep -w "$M" /proc/devices
step "4. $APP   -> works"
$APP
step "5. rmmod $M"
rmmod "$M"
step "6. lsmod | grep $M   (gone)"
lsmod | grep -E "^$M" || echo "(no $M in lsmod)"
ls -l /dev/$M 2>&1
step "7. $APP   -> fails: no driver, no /dev/$M"
$APP; echo "exit code $?"

if [ "$M" = ledirq ] && [ -e /dev/egombox ]; then
  step "8. RISC-V: take led_irq_ctrl back   ./mboxtest take"
  "$D/mboxtest" take; "$D/mboxtest" status | head -n 1
fi

if [ -n "$RESTART" ]; then
  insmod "$D/$M.ko" 2>/dev/null || modprobe "$M"
  systemctl start egodesk
fi
