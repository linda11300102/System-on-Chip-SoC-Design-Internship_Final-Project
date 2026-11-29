#!/bin/sh
# Rebuild the board's kernel: zImage + modules (6.18.0-ego, linux-xlnx tag xilinx-v2026.1).
#   sh build_kernel.sh [linux-xlnx source dir]        (Linux / WSL; needs arm-linux-gnueabihf-gcc)
# Output: <src>/arch/arm/boot/zImage, ./modules.tar.gz  (unpack on the board root: usr/lib/modules/...)
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=${1:-$HERE/linux-xlnx}
MK="make ARCH=arm CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}"
[ -d "$SRC" ] || git clone --depth 1 --branch xilinx-v2026.1 https://github.com/Xilinx/linux-xlnx.git "$SRC"
cp "$HERE/ego_xz7.config" "$SRC/.config"
cd "$SRC"
$MK olddefconfig
$MK -j"$(nproc)" zImage modules
rm -rf "$HERE/stage"
$MK INSTALL_MOD_PATH="$HERE/stage/usr" modules_install
tar -C "$HERE/stage" -czf "$HERE/modules.tar.gz" usr
echo "zImage: $SRC/arch/arm/boot/zImage   modules: $HERE/modules.tar.gz   ($($MK -s kernelrelease))"
