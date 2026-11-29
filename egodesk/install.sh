#!/bin/sh
# install.sh - install EgoDesk (run on the board):  sudo sh /boot/sd/egodesk/install.sh
SRC=$(dirname "$(readlink -f "$0")")
[ "$(id -u)" = 0 ] || { echo "please run with sudo"; exit 1; }
echo "[1/4] fonts / extra packages from the SD card ..."
if [ -f /boot/sd/extra.txt ]; then
  PKGS=$(tr -d '\r' < /boot/sd/extra.txt | sed 's/#.*//')
  [ -n "$(echo $PKGS)" ] && sh "$SRC/ego-pkg-install.sh" $PKGS
fi
echo "[2/4] copying EgoDesk to /opt/egodesk ..."
rm -rf /opt/egodesk && mkdir -p /opt/egodesk
cp -r "$SRC/egodesk.py" "$SRC/ego" "$SRC/apps" "$SRC/ledirq" "$SRC/web" /opt/egodesk/
cp "$SRC/ego-pkg-install.sh" /usr/local/sbin/ego-pkg-install && chmod 755 /usr/local/sbin/ego-pkg-install
echo "      drivers (flower_feat, egombox; ledirq stays manual) ..."
if [ -f /boot/sd/drivers/install_drivers.sh ]; then
  sh /boot/sd/drivers/install_drivers.sh
fi
[ -e /dev/flower_feat ] && echo "      FPGA accelerator: /dev/flower_feat OK" || echo "      FPGA accelerator: not present (run drivers/install_drivers.sh)"
[ -e /dev/egombox ] && echo "      RISC-V mailbox: /dev/egombox OK" || echo "      RISC-V mailbox: not present"
python3 -c "import paho.mqtt.client" 2>/dev/null && echo "      MQTT: paho-mqtt OK" || echo "      MQTT: python3-paho-mqtt missing (extra.txt)"
echo "[3/4] data folders in /home/ego/herb ..."
python3 -c "import sys; sys.path.insert(0, '/opt/egodesk'); from ego import system; system.init_folders()"
ls /home/ego/herb /home/ego/herb/training
echo "[4/4] start EgoDesk now and at every boot ..."
cp "$SRC/egodesk.service" /etc/systemd/system/egodesk.service
systemctl daemon-reload
systemctl enable egodesk
systemctl restart egodesk
sleep 3
systemctl --no-pager status egodesk | head -n 5
echo "done. The desktop is on the LCD. Logs: journalctl -u egodesk -f"
echo "MQTT: put the PC broker into /home/ego/herb/config.json  \"mqtt\": {\"host\": \"<PC IP>\", ...}"
