# EGO-XZ7 中藥材辨識系統

在 EGO-XZ7（Xilinx Zynq-7020）上，用 **FPGA 硬體加速器** 計算影像特徵，辨識 7 類中藥材：紅參、黨參、西洋參、丹參、玫瑰花、月季花、其他（空白或非藥材）。

- **硬體（PL）**：自己寫的 Verilog IP
  - `flower_feat`：AXI4-Lite slave＋AXI-Stream，236 個特徵計數器＋找框投影，由 AXI DMA 從 DDR 餵資料。
  - `mailbox`：ARM 與 RISC-V 互傳訊息。
  - `led_irq_ctrl`：按鈕中斷與 LED。
  - `rv_subsys`：PicoRV32 RISC-V，經 AXI4-Lite master 控制 LED 與 mailbox。
- **Linux**：自己編的 U-Boot 2026.01、kernel 6.18.0-ego（linux-xlnx `xilinx-v2026.1`），根目錄是 Ubuntu 26.04 armhf（離線安裝到 USB 隨身碟）。
- **驅動**：`flower_feat.ko`（字元裝置、ISR、DMA）、`egombox.ko`、`ledirq.ko`，以及對應的使用者程式。
- **EgoDesk**：觸控螢幕桌面、網頁（`http://<板子>:8080`）與 MQTT 遠端操作（筆電 dashboard），功能包括拍照辨識、訓練資料、模型訓練、資料管理、回收桶。

| 項目 | 數值 |
|---|---|
| 每張特徵計算 | numpy 64.1 ms → CPU 逐點寫入 PL 4.571 ms → **DMA 2.593 ms** |
| 面積 | LUT 35,559（66.8%）、FF 11,165（10.5%）、BRAM 3、DSP 0 |
| 功耗（Vivado 估算） | 晶片 1.779 W，其中 PL 約 0.1 W（flower_feat 0.087 W），細節見 [docs/PPA.md](docs/PPA.md) |
| 時序 | 50 MHz，WNS +3.640 ns |
| 辨識（650 張真實照片，前 80% 訓練、後 20% 測試） | 原本光線與 5 種光線變化：**98.5～100%**（細節與限制見 [docs/辨識準確度.md](docs/辨識準確度.md)） |

這個專題結合了三門課：中醫保健課程（中藥藥性）、非破壞檢測與實習（AI＋Python 影像辨識）、感測元件原理與應用（感測器與 Node-RED、MQTT），說明見 [docs/課程背景.md](docs/課程背景.md)。

---

## 快速開始：用 Release 的現成檔案（不用編譯）

到 [Releases](../../releases) 下載最新版本的所有 zip。

**需要的東西**
- EGO-XZ7 板子
- microSD 卡（FAT32）
- USB 隨身碟 ≥ 8 GB（會被清空，用來裝 Ubuntu）
- Logitech C310 USB 攝影機
- Waveshare 3.5" RPi LCD (A)（480×320，SPI＋ADS7846 觸控）
- 網路線（板子直接接筆電）
- 筆電：Windows、Python 3.8+（Vitis 內附的也可以）、PuTTY

### 第 0 步：準備 Ubuntu 套件（筆電，要能上網）
1. 把 `sd_step0.zip` 解壓縮到 SD 卡根目錄。
2. 在 SD 卡根目錄執行：
   ```
   chcp 65001
   $env:PYTHONUTF8="1"
   python get_ubuntu.py
   ```
   它會下載 Ubuntu 26.04 armhf 基本系統和所有需要的 .deb 到 `ubuntu\`。中途斷線就再跑一次，已下載的會跳過。

### 第 1 步：開機檔＋安裝 Ubuntu（會清空 USB 隨身碟）
1. 把 `sd_step1.zip` 解壓縮到 SD 卡根目錄，和第 0 步的檔案放在一起。
2. SD 卡插板子 J15，**SW8 第 3、4 位撥 1、其他 0**（SD 開機），插上 USB 隨身碟。
3. PuTTY（Serial、115200）連好後上電。看到 `>>> INSTALL.TXT found: starting the Ubuntu installer` 就會自動安裝。
4. 完成後重新上電，就會開進 Ubuntu，帳號 `ego`／`ego`（root／root）。**第一次登入請用 `passwd` 和 `sudo passwd root` 改掉兩個密碼。**

### 第 2 步：驅動＋EgoDesk
1. 把 `sd_step2.zip` 解壓縮到 SD 卡根目錄（會有 `drivers\` 和 `egodesk\`）。
2. 板子登入後執行：
   ```
   sudo sh /boot/sd/egodesk/install.sh
   ```
   它會安裝中文字型、MQTT 等套件，以及驅動和 EgoDesk，並設定開機自動啟動。
3. **設定密碼**：編輯 `/home/ego/herb/config.json` 的 `"mqtt"`（和 `"web"`）帳號密碼，再 `sudo systemctl restart egodesk`。沒設密碼時網頁只開在板子自己（127.0.0.1），網路上連不到。
4. 檢查：
   ```
   sudo /opt/ego/drivers/fftest              # CPU vs DMA 時間、逐位元比對（裝置檔只有 root 能開）
   sudo /opt/ego/drivers/mboxtest status     # RISC-V 心跳；owns LEDs 平常是 RISC-V
   sudo sh /opt/ego/drivers/demo_driver.sh ledirq   # insmod → lsmod → ./abc → rmmod → ./abc 失敗
   ```

### 第 3 步：訓練照片與模型（可選）
兩個 zip 都在板子的 `/home/ego/herb/training/` 裡解壓縮：
- **`herb_dataset_650.zip`**（7 類共 650 張，解開是 `dataset/<類別>/`）：解壓縮後到網頁「模型 → 訓練新模型」。
- **`model_v3.7.zip`**（解開是 `models/model_….npz/.json`）：用這 650 張訓練好的第 7 版特徵模型。解壓縮後到網頁「模型」點它，按「辨識改用這一代」，就能直接辨識。這個模型是在電腦上用和 PL 逐位元相同的 numpy 版特徵訓練的，所以模型詳細頁的「特徵」會寫 ARM（辨識時仍用 FPGA）。
- 例如：
  ```
  scp herb_dataset_650.zip model_v3.7.zip ego@192.168.10.2:~/
  ssh ego@192.168.10.2 "cd ~/herb/training && unzip -o ~/herb_dataset_650.zip && unzip -o ~/model_v3.7.zip"
  ```

### 第 4 步：網路、網頁、MQTT
- **網路**：板子固定 IP `192.168.10.2/24`，筆電設成 `192.168.10.1`（直連）。
- **網頁**：`http://192.168.10.2:8080`，帳號密碼和 MQTT 帳號相同，設定在板子的 `/home/ego/herb/config.json`（沒設密碼時網路上連不到）。
- **MQTT 遠端操作**：筆電裝 Mosquitto，照 [egodesk/pc/broker/README_電腦端MQTT.md](egodesk/pc/broker/README_電腦端MQTT.md) 設定，再雙擊 `egodesk/pc/dashboard.html`。完整指令見 [egodesk/pc/README_MQTT遠端操作.md](egodesk/pc/README_MQTT遠端操作.md)。
- **辨識範圍**：辨識只看畫面中央的正方形，觸控螢幕和網頁的即時畫面上畫成紅框，藥材要整個放在紅框裡。
- **板子時間**：板子沒有電池時鐘，網頁發現時間不對時，上方會出現「用這台電腦的時間校正」。

---

## 從原始碼建置

| 步驟 | 指令或位置 | 需要的工具 |
|---|---|---|
| 硬體單元測試 | `sh tb/run_tests.sh` | Icarus Verilog、Python 3、riscv64-unknown-elf-gcc |
| RISC-V 韌體 | `make -C riscv`（產生 `rtl/rv_fw_ram.v`） | riscv64-unknown-elf-gcc |
| Vivado 專案、bitstream、XSA | 見 [vivado/README.md](vivado/README.md) | Vivado 2026.1 |
| FSBL | Vitis：用 XSA 建 platform → Build → `zynq_fsbl/build/fsbl.elf` | Vitis 2026.1 |
| U-Boot | `sh linux/u-boot/build_uboot.sh` | arm-linux-gnueabihf-gcc、git |
| Kernel＋模組 | `sh linux/kernel/build_kernel.sh` | arm-linux-gnueabihf-gcc、git |
| BOOT.BIN、boot.scr、system.dtb | `sh linux/boot/make_boot.sh <fsbl/bit/u-boot 所在資料夾>` | bootgen、mkimage、dtc |
| Ubuntu 安裝程式 | `sh linux/rootfs/installer/make_installer.sh <busybox> <mke2fs>` | 編過的 kernel（`gen_init_cpio`） |
| 驅動 | `make -C driver/flower_feat KDIR=<編過的 kernel> ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf-`（`egombox`、`ledirq` 相同） | arm-linux-gnueabihf-gcc |
| 使用者程式 | `make -C driver/apps CC=arm-linux-gnueabihf-gcc LDFLAGS=-static` | arm-linux-gnueabihf-gcc |

Linux 部分在 Linux 或 WSL 上執行（測過的環境：Ubuntu 24.04，套件 `gcc-arm-linux-gnueabihf` 13.3.0、`gcc-riscv64-unknown-elf` 13.2.0、`iverilog` 12.0）。**驗證**：在這個環境下，用這個 repo 的設定與腳本重新產生的 BOOT.BIN、system.dtb、boot.scr，以及三個驅動 `.ko` 和三個使用者程式，都和 Release 裡的檔案逐位元組相同；安裝程式的內容也相同；`make -C riscv` 產生的 `rtl/rv_fw_ram.v` 和 repo 裡的相同。Vivado 2026.1 用 `vivado/create_project.tcl` 從空專案建出的 bitstream，和 Release 裡 BOOT.BIN 用的那一個，除了檔頭的建立時間（4 個位元組）以外完全相同。

---

## 資料夾

| 資料夾 | 內容 |
|---|---|
| `rtl/` | Verilog：`flower_feat.v`、`mailbox.v`、`led_irq_ctrl.v`、`rv_subsys.v`、`rv_fw_ram.v`（內含 RISC-V 韌體）、`picorv32.v`（第三方，ISC） |
| `tb/` | testbench、`run_tests.sh`、與 numpy 版逐位元比對的腳本 |
| `riscv/` | RISC-V 韌體 `main.c`、`start.S`、`link.ld`、`Makefile`、`bin2v.py` |
| `vivado/` | Block Design Tcl、建專案腳本、XDC、檢查腳本 |
| `driver/` | 三個 Linux 驅動（GPL-2.0）、使用者程式、`install_drivers.sh`、`demo_driver.sh` |
| `linux/` | kernel config、U-Boot 裝置樹與 config、開機腳本、裝置樹、Ubuntu 離線安裝程式 |
| `egodesk/` | 板子上的應用程式（Python）、網頁、筆電 dashboard、測試 |
| `docs/` | PPA、辨識準確度、課程背景 |

## 測試

```
sh tb/run_tests.sh                                   # 硬體：led_irq_ctrl、flower_feat（逐位元）、RISC-V 系統
cd egodesk && EGO_FAKE=1 python3 -m pytest -q tests  # 軟體單元測試
EGO_FAKE=1 python3 tests/attack_web.py               # 網頁攻擊測試
EGO_FAKE=1 python3 tests/attack_mqtt.py              # MQTT 攻擊測試（需要 mosquitto）
EGO_FAKE=1 python3 tests/sim_web.py 400 1            # 隨機模擬 400 步
EGO_FAKE=1 python3 tests/ui_check.py <截圖資料夾>      # 瀏覽器畫面測試（需要 playwright）
EGO_FAKE=1 python3 tests/release_check.py herb_dataset_650.zip model_v3.7.zip   # 照 README 安裝 Release 的照片和模型再辨識
```

每一版的測試結果和抓到的問題，記在 [egodesk/tests/TEST_REPORT.md](egodesk/tests/TEST_REPORT.md)。

## 授權

- 自己寫的程式（RTL、韌體、EgoDesk、腳本、文件）：MIT，見 [LICENSE](LICENSE)。
- Linux 驅動 `driver/*/*.c`：GPL-2.0（Linux 模組的要求）。
- 第三方：見 [NOTICE.md](NOTICE.md)。PicoRV32（ISC）、MQTT.js（MIT）；Release 的 zImage、U-Boot、BusyBox、e2fsprogs 都是 GPL，原始碼取得方式列在 NOTICE。
