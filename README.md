# EGO-XZ7 中藥材辨識系統

在 EGO-XZ7（Xilinx Zynq-7020）上，用**AI寫的 FPGA 硬體加速器**計算影像特徵，辨識白紙上的 7 類中藥材(其中一類為空的)：紅參、黨參、西洋參、丹參、玫瑰花、月季花、其他（空白）。結果顯示在板子的觸控螢幕，也可以從筆電遠端操作：用瀏覽器直接連板子的網頁，或開 MQTT dashboard 經 MQTT 連線，兩者畫面相同。

**組員**：我、Claude（AI）、我家那隻(分工見 [分工.md](分工.md))。

<img width="3200" height="2568" alt="電腦怎麼認出紅參_白話版" src="https://github.com/user-attachments/assets/a70cc288-bf3b-438f-8024-500dd6707e32" />
<img width="3200" height="2260" alt="手工影像特徵與多類邏輯斯迴歸" src="https://github.com/user-attachments/assets/368f2f07-c3a1-4af4-acaa-5a3e412050d2" />
<img width="737" height="326" alt="螢幕擷取畫面 2026-12-10 151226" src="https://github.com/user-attachments/assets/0bc0ce4d-0083-4fb6-9525-461a22b289ff" />
<img width="3600" height="2302" alt="專案需求與架構流程圖" src="https://github.com/user-attachments/assets/ecdd5e20-4f5b-42a7-9ebd-bb737507682d" />
<img width="3600" height="2498" alt="EGO-XZ7_期末系統架構圖" src="https://github.com/user-attachments/assets/61776f90-5621-4304-a7cf-24a3bfac6cae" />
<img width="3600" height="5228" alt="觸控螢幕介面導覽" src="https://github.com/user-attachments/assets/91c19111-7e1a-4217-9de0-131a2c4cbbaf" />
<img width="2700" height="5902" alt="MQTT_dashboard介面導覽" src="https://github.com/user-attachments/assets/ac9fdfb9-885b-405b-9f6f-02cff7e5d491" />

## 展示影片/照片

<!-- 精華版：在 GitHub 網頁編輯這個檔案時，把 成果/精華.mp4 拖到這一行，換成 GitHub 產生的影片連結 -->
完整影片/照片，放在 [成果/](成果/)：

| 段 | 內容 | 白板項目 |
|---|---|---|
| [01](成果/01_板子與接線.jpg) <img width="420" alt="5DBB5761-0CA3-4123-B034-0A6074B13AE1" src="https://github.com/user-attachments/assets/bee044b6-024a-48d9-8809-6dbb1e217fac" />| 照片：板子、攝影機、螢幕、接線 | 題目 |
| 02 點連結| **Linux 開機與驅動（上板）**<br>截圖：[開機](成果/02a_開機.png)（U-Boot 2026.01 → kernel 6.18 → Ubuntu 登入）、[網路](成果/02b_網路.png)（ifconfig、ping）、[驅動載入與卸載](成果/02c_驅動載入卸載.png)（insmod → lsmod → /dev → 執行 → rmmod → 執行失敗） | ③ Driver |
| [03a](成果/03a_BlockDesign.png) <img width="420" alt="03a_BlockDesign" src="成果/03a_BlockDesign.png" /> | Vivado Block Design：PS、AXI SmartConnect、flower_feat、AXI DMA、mailbox、led_irq_ctrl、RISC-V | ①②⑤ 架構 |
| [03b](成果/03b_AddressEditor.png) <img width="420" alt="03b_AddressEditor" src="成果/03b_AddressEditor.png" /> | 位址表：ARM 與 RISC-V 兩邊看到的位址；DMA 經 HP0 讀 DDR | ① ⑤ 介面 |
| [03c](成果/03c_Utilization.png) <img width="420" alt="03c_Utilization" src="成果/03c_Utilization.png" /> | 資源用量：LUT 35,559（66.84%）、FF 11,165、BRAM 3、DSP 0 | ④ Area |
| [03d](成果/03d_Timing.png) <img width="420" alt="03d_Timing" src="成果/03d_Timing.png" /> | 時序：WNS 3.640 ns、WHS 0.027 ns，全部通過（50 MHz） | ④ Performance |
| [03e](成果/03e_Power.png) <img width="420" alt="03e_Power" src="成果/03e_Power.png" /> | 功耗：1.779 W，PS7 1.525 W、PL 約 0.107 W | ④ Power |
| [03e3](成果/03e3_Power_各模組.png) <img width="420" alt="03e3_Power_各模組" src="成果/03e3_Power_各模組.png" /> | 各模組功耗：flower_feat 0.087 W、rv_subsys 0.004 W、axi_dma 0.004 W | ④ Power |
| [03f](成果/03f_testbench全過.png) <img width="420" alt="03f_testbench全過" src="成果/03f_testbench全過.png" /> | `sh tb/run_tests.sh` 全部通過：led_irq_ctrl、flower_feat 26/26、記憶體存取次數、RISC-V | ⑤ Verification |
| [03g](成果/03g_DesignRuns.png) <img width="420" alt="03g_DesignRuns" src="成果/03g_DesignRuns.png" /> | impl_1 總覽：WNS 3.640、功耗 1.779 W、LUT、FF、BRAM、Failed Routes 0 | ④ PPA |
| 04 點連結| **AXI 與驅動實測（上板）**<br>截圖：[fftest](成果/04a_fftest.png)（CPU vs DMA）、[mboxtest](成果/04b_mboxtest.png)（RISC-V 心跳）、[ledirqtest](成果/04c_ledirqtest.png)（按鈕中斷計數） | ①③ |
| 05 影片太大了，請下載| **板子觸控螢幕**<br>拍照辨識：[影片 1](成果/05a_觸控螢幕拍照辨識_1.mp4)（2 分 05 秒）、[影片 2](成果/05b_觸控螢幕拍照辨識_2.mp4)（1 分 52 秒）、[影片 3](成果/05c_觸控螢幕拍照辨識_3.mp4)（42 秒）<br>影片辨識：[影片](成果/05d_觸控螢幕影片辨識.mp4)（1 分 16 秒） | 功能 |
| 06 自行下載 | **筆電遠端（MQTT dashboard，與網頁畫面相同）**<br>拍照辨識：[影片](成果/06a_遠端拍照辨識.mp4)<br>影片辨識：[影片](成果/06b_遠端影片辨識.mp4)（結果自動存進辨識紀錄） | 功能、介面 |
| [07a](成果/07a_驗收SQL.png) <img width="420" alt="07a_驗收SQL" src="成果/07a_驗收SQL.png" /> | **驗收 SQL**（網頁「資料管理 → SQL 查詢」）：7 類「信心≥95%的比例」全部 ≥ 95%（最低黨參 96.0%、西洋參 96.5%）；信心來自重新診斷（5 折交叉驗證） | ⑤ 驗證 |
| [07b](成果/07b_模型.png) <img width="420" alt="07b_模型" src="成果/07b_模型.png" /> | **模型**：辨識使用第 36 代 `model_20261207_014427`（訓練 100.0%、驗證 99.3%、1,597 張照片） | ⑤ 驗證 |
| 08 點連結| 文件：[docs/PPA.md](docs/PPA.md)（效能、面積、功耗、時序、記憶體存取次數）、[docs/VERIFICATION.md](docs/VERIFICATION.md)（期待 vs 量測） | ④⑤ |


## 問題拆解（Breakdown）

把「拍一張照片，說出每一塊是哪種藥材」拆成 10 個方塊，再依每個方塊的特性決定放 FPGA 還是 ARM：

![Breakdown](docs/images/breakdown.png)

最花時間、規則又固定的 B4「逐像素計數」做成 FPGA 電路；常常要改規則的方塊留在 ARM 軟體。每個方塊的輸入、輸出、程式位置與選擇理由見 [docs/ANALYSIS.md](docs/ANALYSIS.md)。

## 系統架構

```mermaid
flowchart TB
    subgraph PS["ARM（PS）"]
        direction LR
        CAM["USB 攝影機"] --> APP["EgoDesk<br/>辨識、網頁、MQTT"] --> DRV["Linux 驅動"]
    end
    subgraph PL["FPGA（PL，50 MHz）"]
        direction LR
        RV["PicoRV32 RISC-V<br/>AXI4-Lite master"] --> SMC["AXI SmartConnect"]
        SMC --> FF["flower_feat<br/>特徵加速器"]
        SMC --> DMA["AXI DMA"]
        SMC --> MB["mailbox"]
        SMC --> LED["led_irq_ctrl<br/>按鈕、LED"]
        DMA -- "AXI-Stream" --> FF
    end
    DDR[("DDR3")] -- "HP0" --> DMA
    DRV -- "M_AXI_GP0" --> SMC
    PL -. "4 條中斷" .-> DRV
```

- **Linux**：AI編寫的 U-Boot 2026.01、kernel 6.18.0-ego（linux-xlnx `xilinx-v2026.1`），根目錄是 Ubuntu 26.04 armhf（離線安裝到 USB 隨身碟）。
- **EgoDesk**：觸控螢幕桌面、網頁（`http://<板子>:8080`）與 MQTT 遠端操作，功能包括拍照與影片辨識、訓練資料、模型訓練、資料管理、回收桶。

實際的 Vivado Block Design：

![Vivado Block Design](成果/03a_BlockDesign.png)

詳細的架構、FSM、流程圖在 [docs/DESIGN.md](docs/DESIGN.md)。

## 白板要求對照

| 要求 | 在哪裡 |
|---|---|
| 1. 作業的 GitHub MD | |
| ① AXI wrapper：Slave | [rtl/flower_feat.v](rtl/flower_feat.v)（AXI4-Lite＋AXI-Stream）、[rtl/mailbox.v](rtl/mailbox.v)、[rtl/led_irq_ctrl.v](rtl/led_irq_ctrl.v) |
| ① AXI wrapper：Master | [rtl/rv_subsys.v](rtl/rv_subsys.v)（PicoRV32 經 AXI4-Lite master 控制 LED 與 mailbox） |
| ② RTL modules | [rtl/](rtl/)、Block Design [vivado/design_1_bd.tcl](vivado/design_1_bd.tcl) |
| ③ Driver（Linux） | [driver/](driver/)：`flower_feat.ko`（DMA、ISR）、`egombox.ko`、`ledirq.ko` 與測試程式 |
| ④ Bonus：PPA | [docs/PPA.md](docs/PPA.md)（效能、面積、功耗、時序、記憶體存取次數） |
| ⑤ Specifications | [docs/SPEC.md](docs/SPEC.md)（功能、效能、介面、驗證、限制） |
| ⑤ Analysis（Breakdown） | [docs/ANALYSIS.md](docs/ANALYSIS.md) |
| ⑤ Design（架構、FSM、流程圖） | [docs/DESIGN.md](docs/DESIGN.md) |
| ⑤ Verification（期待 vs 量測） | [docs/VERIFICATION.md](docs/VERIFICATION.md) |
| ⑤ Code（*.v、*.c、BD） | [rtl/](rtl/)、[driver/](driver/)、[riscv/](riscv/)、[vivado/](vivado/)、[egodesk/](egodesk/) |

## 重點數字

| 項目 | 數值 |
|---|---|
| 每張特徵計算 | numpy 64.1 ms → CPU 逐點寫入 PL 4.571 ms → **DMA 2.593 ms（24.7 倍）** |
| 面積 | LUT 35,559（66.8%）、FF 11,165（10.5%）、BRAM 3、DSP 0 |
| 功耗（Vivado 估算） | 晶片 1.779 W，其中 PL 約 0.1 W（flower_feat 0.087 W） |
| 時序 | 50 MHz，WNS +3.640 ns |
| 記憶體存取 | 每張 DDR 讀 64 KiB（每個像素一次），結果 AXI4-Lite 讀 494 次 |
| 辨識驗收（板子重新診斷，2026-12-07） | 每類「信心 ≥95% 的照片比例」**96.0～100%**（細節見 [docs/VERIFICATION.md](docs/VERIFICATION.md)） |

限制：只辨識白紙上的藥材，一張最多 8 塊（[docs/SPEC.md](docs/SPEC.md) 第 5 節）。

## 文件

| 文件 | 內容 |
|---|---|
| [docs/SPEC.md](docs/SPEC.md) | 規格：功能、效能、位址與暫存器、中斷、驅動與軟體介面、測試、限制 |
| [docs/ANALYSIS.md](docs/ANALYSIS.md) | 問題拆解成 10 個方塊、每塊的輸入輸出、軟硬體切分理由與量測 |
| [分工.md](分工.md) | 組員分工、規格與分析交給 AI 的流程 |
| [docs/DESIGN.md](docs/DESIGN.md) | 架構圖、子模組 I/O、FSM、驅動流程、辨識流程圖 |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | 期待 vs 量測 |
| [docs/PPA.md](docs/PPA.md) | 效能、面積、功耗、時序、記憶體存取次數 |
| [docs/辨識準確度.md](docs/辨識準確度.md) | 辨識流程、各版修正與量測 |
| [docs/課程背景.md](docs/課程背景.md) | 結合的三門課 |
| [egodesk/tests/TEST_REPORT.md](egodesk/tests/TEST_REPORT.md) | 每一版的測試結果 |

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
| `docs/` | 規格、分析、AI 流程、設計、驗證、PPA、辨識準確度、課程背景 |
| `成果/` | 展示影片（8 段）與實拍 |

## 測試

```
sh tb/run_tests.sh                                   # 硬體：led_irq_ctrl、flower_feat（逐位元）、RISC-V 系統、記憶體存取次數
cd egodesk && EGO_FAKE=1 python3 -m pytest -q tests  # 軟體單元測試
EGO_FAKE=1 python3 tests/attack_web.py               # 網頁攻擊測試
EGO_FAKE=1 python3 tests/attack_mqtt.py              # MQTT 攻擊測試（需要 mosquitto）
EGO_FAKE=1 python3 tests/sim_web.py 400 1            # 隨機模擬 400 步
EGO_FAKE=1 python3 tests/ui_check.py <截圖資料夾>      # 瀏覽器畫面測試（需要 playwright）
EGO_FAKE=1 python3 tests/release_check.py herb_dataset_650.zip model_v3.7.zip   # 照 README 安裝 Release 的照片和模型再辨識
```

每一版的測試結果和抓到的問題，記在 [egodesk/tests/TEST_REPORT.md](egodesk/tests/TEST_REPORT.md)。

## 授權

- AI寫的程式（RTL、韌體、EgoDesk、腳本、文件）：MIT，見 [LICENSE](LICENSE)。
- Linux 驅動 `driver/*/*.c`：GPL-2.0（Linux 模組的要求）。
- 第三方：見 [NOTICE.md](NOTICE.md)。PicoRV32（ISC）、MQTT.js（MIT）；Release 的 zImage、U-Boot、BusyBox、e2fsprogs 都是 GPL，原始碼取得方式列在 NOTICE。
