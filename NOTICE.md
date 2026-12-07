# 第三方元件與授權

這個 repo AI寫的部分用 MIT 授權（見 [LICENSE](LICENSE)）。以下是例外，以及 Release 檔案裡包含的第三方程式。

## repo 裡的第三方檔案

| 檔案 | 來源 | 授權 |
|---|---|---|
| `rtl/picorv32.v` | PicoRV32，Claire Xenia Wolf，<https://github.com/YosysHQ/picorv32> | ISC（[rtl/PICORV32_LICENSE.txt](rtl/PICORV32_LICENSE.txt)） |
| `egodesk/web/mqtt.min.js` | MQTT.js 5.10.1 瀏覽器版，<https://github.com/mqttjs/MQTT.js> | MIT |

## 自己寫、但不是 MIT 的檔案

| 檔案 | 授權 | 原因 |
|---|---|---|
| `driver/*/*.c` | GPL-2.0 | Linux 核心模組使用 GPL 才能呼叫 GPL-only 的核心函式 |
| `driver/include/ego_ioctl.h` | (GPL-2.0 WITH Linux-syscall-note) OR MIT | 驅動和使用者程式共用的 ioctl 定義 |

## Release 檔案裡的第三方程式（GPL）

下面這些是編譯好的檔案，原始碼都可以從上游取得；這個 repo 裡有編譯它們用的設定檔和腳本。

| Release 檔案 | 程式 | 版本 | 原始碼 | 建置方式 |
|---|---|---|---|---|
| `sd_step1.zip`：`zImage`、`modules.tar.gz` | Linux kernel（linux-xlnx） | tag `xilinx-v2026.1`（commit 3128e0f），6.18.0-ego | <https://github.com/Xilinx/linux-xlnx> | `linux/kernel/ego_xz7.config`、`linux/kernel/build_kernel.sh` |
| `sd_step1.zip`：`BOOT.BIN` 裡的 U-Boot | U-Boot（u-boot-xlnx） | tag `xilinx-v2026.1`，2026.01 | <https://github.com/Xilinx/u-boot-xlnx> | `linux/u-boot/` 的 config、裝置樹、patch、`build_uboot.sh` |
| `sd_step1.zip`：`BOOT.BIN` 裡的 FSBL | Xilinx Zynq FSBL（Vitis 2026.1 產生） | 2026.1 | <https://github.com/Xilinx/embeddedsw> | Vitis 用 XSA 建 platform |
| `sd_step0.zip`：`installer.cpio.gz` 裡的 `busybox` | BusyBox，靜態連結 armhf | v1.37.0（git） | <https://git.busybox.net/busybox> | GPL-2.0 |
| `sd_step0.zip`：`installer.cpio.gz` 裡的 `mke2fs` | e2fsprogs，靜態連結 armhf | 1.47.4 | <https://git.kernel.org/pub/scm/fs/ext2/e2fsprogs.git> | GPL-2.0 |

`installer.cpio.gz` 本身由 `linux/rootfs/installer/make_installer.sh` 產生（`init` 是自己寫的 shell 腳本）。

## 不在 Release 裡、由使用者自己下載的

- **Ubuntu 26.04 armhf 套件**：`get_ubuntu.py` 直接從 Ubuntu 官方網站（cdimage.ubuntu.com 的 ubuntu-base、ports.ubuntu.com 的套件）下載到使用者自己的 SD 卡，這個 repo 和 Release 不重新散布任何 .deb。各套件的授權見 Ubuntu。
- **Vivado／Vitis**：AMD 的工具，需要自行安裝。Block Design 用到的 Xilinx IP（Processing System 7、AXI DMA、SmartConnect、Processor System Reset）由 Vivado 產生，不在這個 repo 裡。
