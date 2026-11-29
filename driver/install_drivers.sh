#!/bin/sh
# install_drivers.sh - install the EGO-XZ7 v3 drivers (run on the board)
#   sudo sh /boot/sd/drivers/install_drivers.sh
# flower_feat.ko and egombox.ko load automatically at boot (device tree match);
# ledirq.ko (HW4) stays in /opt/ego/drivers and is loaded by hand (demo_driver.sh),
# because the RISC-V owns the button and LEDs in normal use.
D=$(dirname "$(readlink -f "$0")")
KV=$(uname -r)
[ "$(id -u)" = 0 ] || { echo "please run with sudo"; exit 1; }
mkdir -p /lib/modules/$KV/extra /opt/ego/drivers
rm -f /lib/modules/$KV/extra/ledirq.ko                 # old installs had it there
cp "$D/flower_feat.ko" "$D/egombox.ko" /lib/modules/$KV/extra/
depmod -a $KV
cp "$D"/*.ko "$D"/ledirqtest "$D"/fftest "$D"/mboxtest "$D"/demo_driver.sh /opt/ego/drivers/
chmod 755 /opt/ego/drivers/ledirqtest /opt/ego/drivers/fftest /opt/ego/drivers/mboxtest
for m in flower_feat egombox; do
  grep -q "^$m " /proc/modules && rmmod $m
  modprobe $m && echo "$m loaded" || echo "$m FAILED"
done
ls -l /dev/flower_feat /dev/egombox
dmesg | grep -E "flower_feat|mailbox ready" | tail -n 2
echo "test:  /opt/ego/drivers/fftest   /opt/ego/drivers/mboxtest status"
