#!/bin/sh
# Make installer.cpio.gz (the offline Ubuntu installer the SD card boots when INSTALL.TXT exists).
#   sh make_installer.sh <busybox> <mke2fs> [gen_init_cpio]
#   busybox : static ARM (armhf) BusyBox        (prebuilt one in the GitHub Release: v1.37.0)
#   mke2fs  : static ARM (armhf) mke2fs         (prebuilt one in the GitHub Release: e2fsprogs 1.47.4)
#   gen_init_cpio : from a built kernel tree, <linux>/usr/gen_init_cpio (no root rights needed)
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
BB=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
MK=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
GEN=${3:-$HERE/../../kernel/linux-xlnx/usr/gen_init_cpio}
L=$(mktemp)
{
  for d in /bin /dev /etc /mnt /proc /sbin /sd /sys /tmp /usr /usr/bin /usr/sbin; do echo "dir $d 755 0 0"; done
  echo "nod /dev/console 600 0 0 c 5 1"
  echo "nod /dev/null 666 0 0 c 1 3"
  echo "file /init $HERE/init 755 0 0"
  echo "file /bin/busybox $BB 755 0 0"
  echo "file /sbin/mke2fs $MK 755 0 0"
} > "$L"
"$GEN" "$L" | gzip -9 > "$HERE/installer.cpio.gz"
rm -f "$L"
ls -l "$HERE/installer.cpio.gz"
