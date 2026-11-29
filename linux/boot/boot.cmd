# EGO-XZ7 boot script (SD card FAT32 partition 1)
echo "=== EGO-XZ7 v3 boot.scr ==="
setenv kaddr 0x2000000
setenv faddr 0x1f00000
setenv raddr 0x8000000
load mmc 0:1 ${kaddr} zImage || exit
load mmc 0:1 ${faddr} system.dtb || exit
if test -e mmc 0:1 INSTALL.TXT; then
  echo ">>> INSTALL.TXT found: starting the Ubuntu installer"
  load mmc 0:1 ${raddr} installer.cpio.gz || exit
  setenv bootargs "console=tty1 console=ttyPS0,115200 earlycon rdinit=/init"
  bootz ${kaddr} ${raddr}:${filesize} ${faddr}
else
  echo ">>> booting Ubuntu from the USB flash drive"
  setenv bootargs "console=tty1 console=ttyPS0,115200 earlycon root=PARTUUID=ec0d2026-01 rootfstype=ext4 rootwait rw"
  bootz ${kaddr} - ${faddr}
fi
