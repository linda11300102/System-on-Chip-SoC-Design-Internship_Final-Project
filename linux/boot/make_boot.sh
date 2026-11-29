#!/bin/sh
# Make the SD card boot files from the build outputs:
#   BOOT.BIN   = fsbl.elf (Vitis, from the XSA) + design_1_wrapper.bit (Vivado) + u-boot.elf
#   boot.scr   = boot.cmd           system.dtb = system_v3.dts
#   sh make_boot.sh <dir with fsbl.elf, design_1_wrapper.bit, u-boot.elf>
# boot.scr carries a time stamp: set SOURCE_DATE_EPOCH for a byte-identical file
# Needs: bootgen (Vitis, or github.com/Xilinx/bootgen), mkimage (u-boot-tools), dtc
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
IN=$(cd "${1:-.}" && pwd)
OUT=${OUT:-$HERE/out}
mkdir -p "$OUT"
cp "$HERE/boot.bif" "$IN/boot.bif"
(cd "$IN" && bootgen -image boot.bif -arch zynq -o "$OUT/BOOT.BIN" -w on)
mkimage -A arm -T script -C none -n "EGO-XZ7 v3 boot" -d "$HERE/boot.cmd" "$OUT/boot.scr"
dtc -I dts -O dtb -o "$OUT/system.dtb" "$HERE/system_v3.dts"
ls -l "$OUT"
