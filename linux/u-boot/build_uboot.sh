#!/bin/sh
# Rebuild U-Boot 2026.01 for EGO-XZ7 (u-boot-xlnx tag xilinx-v2026.1 + zynq-ego-xz7.dts).
#   sh build_uboot.sh [u-boot-xlnx source dir]        (Linux / WSL; needs arm-linux-gnueabihf-gcc)
# Output: <src>/u-boot.elf  (goes into BOOT.BIN, see ../boot/make_boot.sh)
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=${1:-$HERE/u-boot-xlnx}
MK="make ARCH=arm CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}"
[ -d "$SRC" ] || git clone --depth 1 --branch xilinx-v2026.1 https://github.com/Xilinx/u-boot-xlnx.git "$SRC"
cp "$HERE/zynq-ego-xz7.dts" "$SRC/arch/arm/dts/"
grep -q zynq-ego-xz7.dtb "$SRC/arch/arm/dts/Makefile" || (cd "$SRC" && patch -p1 < "$HERE/dts-Makefile.patch")
cp "$HERE/ego_xz7_uboot.config" "$SRC/.config"
cd "$SRC"
$MK olddefconfig
$MK -j"$(nproc)" u-boot.elf
echo "u-boot.elf: $SRC/u-boot.elf"
