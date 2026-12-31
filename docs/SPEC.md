# 規格（Specifications）

EGO-XZ7（Xilinx Zynq-7020，XC7Z020-CLG484-1）上的中藥材辨識系統：攝影機拍白紙上的藥材，FPGA 算影像特徵，ARM 分類，結果顯示在觸控螢幕、網頁與筆電的 MQTT dashboard。

## 1. 功能

| 功能 | 說明 |
|---|---|
| 辨識 7 類 | 紅參、黨參、西洋參、丹參、玫瑰花、月季花、其他（空白紙、不是藥材的東西） |
| 拍照辨識 | 一張照片找出每一塊藥材（最多 8 塊），每塊給類別、信心與框 |
| 影片辨識 | 連續辨識約 3.7 張／秒，最近 7 格投票；結果穩定時自動存進辨識紀錄 |
| 特徵加速 | `flower_feat` 在 PL 算 236 個特徵與找框用的列／行投影，AXI DMA 從 DDR 餵資料 |
| ARM ↔ RISC-V | PicoRV32 讀按鈕、控制 LED；經 `mailbox` 通知 ARM 拍照，ARM 回傳結果後 LED0 熄滅；ARM 3 秒沒回應時兩燈快閃 |
| 訓練與資料管理 | 拍訓練照片、訓練模型（2000 次）、重新診斷（5 折交叉驗證）、SQL 查詢、回收桶 |
| 三種操作介面 | 3.5 吋觸控螢幕（480×320）、網頁 `http://<板子>:8080`、筆電 MQTT dashboard |

## 2. 效能

| 項目 | 規格／量測 | 出處 |
|---|---|---|
| 每張 128×128 特徵計算 | 2.593 ms（DMA），ARM numpy 64.1 ms，快 24.7 倍 | 板子 `fftest` |
| 一張照片 8 塊藥材的特徵 | 約 276 ms（PL 運算 9 次：先看整張一次，再每塊一次） | 網頁辨識結果 |
| 影片辨識 | 約 3.7 張／秒 | 網頁攝影機畫面 |
| 辨識驗收 | 每類「信心 ≥95% 的照片比例」96.0～100% | 板子重新診斷＋驗收 SQL（2026-12-07） |
| PL 時脈 | 50 MHz，WNS +3.640 ns | `report_timing_summary` |
| 面積 | LUT 35,559（66.8%）、FF 11,165、BRAM 3、DSP 0 | `report_utilization` |
| 功耗（估算） | 晶片 1.779 W，PL 約 0.107 W | `report_power`，見 [PPA.md](PPA.md) |
| 記憶體存取 | 每張 DDR 讀 64 KiB（每個像素一次） | `tb/tb_memcount.v`，見 [PPA.md](PPA.md) |

## 3. 介面

### 3.1 位址表

| IP | ARM 位址（M_AXI_GP0） | RISC-V 位址（m_axi） | 大小 |
|---|---|---|---|
| `led_irq_ctrl_0` | 0x4000_0000 | 0x4000_0000 | 4 KB |
| `axi_dma_0`（S_AXI_LITE） | 0x4040_0000 | 0x4040_0000 | 64 KB |
| `mailbox_0` ARM 埠 `s_axi_a` | 0x4200_0000 | — | 4 KB |
| `mailbox_0` RISC-V 埠 `s_axi_r` | 0x4201_0000 | 0x4201_0000 | 4 KB |
| `flower_feat_0` | 0x43C0_0000 | 0x43C0_0000 | 4 KB |
| DMA MM2S → DDR（S_AXI_HP0） | 0x0000_0000～0x3FFF_FFFF | — | 1 GB |

RISC-V 的韌體只用到 `led_irq_ctrl` 與 mailbox 的 RISC-V 埠。

### 3.2 中斷

| IRQ_F2P | GIC ID | 來源 | Linux 驅動 |
|---|---|---|---|
| [0] | 61 | `led_irq_ctrl` 按鈕 | `ledirq.ko` |
| [1] | 62 | `flower_feat` DONE | `flower_feat.ko` |
| [2] | 63 | `axi_dma` MM2S | `flower_feat.ko` |
| [3] | 64 | `mailbox` irq_a（RISC-V 按了門鈴） | `egombox.ko` |

全部是 level-high。

### 3.3 flower_feat 暫存器（AXI4-Lite slave＋AXI-Stream）

| Offset | 讀寫 | 名稱 | 說明 |
|---|---|---|---|
| 0x000 | W | CTRL | bit0 START（清除後開始）、bit1 IRQ_EN |
| 0x000 | R | STATUS | bit0 BUSY、bit1 DONE、bit2 IRQ_EN |
| 0x004 | R | ID | 0x464C5746「FLWF」 |
| 0x008 | R | VERSION | 0x0003_0000 |
| 0x00C | R／W | PIXCOUNT | 讀：已處理像素數；寫任意值：清 DONE（中斷確認） |
| 0x010 | W | PIXEL | 0x00RRGGBB，CPU 逐筆寫入路徑 |
| 0x014 | R | SIZE | (128<<16)\|128 |
| 0x018 | RW | FG_CFG | [7:0] C_TH 彩度門檻、[15:8] D_TH 暗門檻；重置值 0x6028，EgoDesk 寫 0xA028 |
| 0x01C | R | FG_COUNT | 前景像素數 |
| 0x040～0x054 | R | SUM_R/G/B、SQ_R/G/B | 6 個累加值 |
| 0x100～ | R | HSV_HIST[0..161] | 18 H × 3 S × 3 V |
| 0x400～ | R | LBP_HIST[0..58] | 64×64 灰階的 uniform LBP |
| 0x500～ | R | GRAD_HIST[0..8] | 梯度方向 9 × 20°，權重 \|gx\|+\|gy\| |
| 0x600～ | R | ROW_PROJ[0..127] | 每一列的前景像素數 |
| 0x800～ | R | COL_PROJ[0..127] | 每一行的前景像素數 |

AXI-Stream `s_axis`：一拍一個像素（0x00RRGGBB），16,384 拍一張；與 `s_axi` 同時脈。

### 3.4 mailbox 暫存器（兩個 AXI4-Lite slave 埠，各看自己的一側）

| Offset | 讀寫 | 名稱 | 說明 |
|---|---|---|---|
| 0x00 | R | ID | 0x4D424F58「MBOX」 |
| 0x04 | W／R | DOORBELL | 寫 bit0=1 按對方門鈴；讀 bit0：對方還沒收 |
| 0x08 | RW1C | RX_STATUS | bit0：對方按了我的門鈴 |
| 0x0C | RW | IRQ_EN | bit0：irq = RX pending & IRQ_EN |
| 0x10 | R | SEQ | 收到的門鈴次數 |
| 0x40～0x5C | RW | TX_MSG[0..7] | 我要送的 8 個字 |
| 0x80～0x9C | R | RX_MSG[0..7] | 對方送來的 8 個字 |

訊息協定：RISC-V → ARM `[0]=1 CAPTURE`；ARM → RISC-V `[0]=1 BUSY`（協定保留，EgoDesk 目前不送）、`2 RESULT（[1]=類別、[2]=信心%）`、`3 LEDS`、`4 RELEASE`、`5 TAKE`。RISC-V 每 0.5 秒把心跳寫在 TX_MSG[7]。

### 3.5 led_irq_ctrl 暫存器

| Offset | 讀寫 | 名稱 | 說明 |
|---|---|---|---|
| 0x00 | RW | LED | [1:0] LED0、LED1 |
| 0x04 | R | BTN | 去彈跳後的按鈕狀態 |
| 0x08 | RW1C | PENDING | 每按一次設 1，寫 1 清除 |
| 0x0C | RW | MASK | 1 = 允許中斷 |
| 0x10 | R（寫任意值歸零） | COUNT | 按鈕次數 |
| 0x14 | R | ID | 0x4C454431「LED1」 |

### 3.6 Linux 驅動（`driver/include/ego_ioctl.h`）

| 裝置 | 操作 | 說明 |
|---|---|---|
| `/dev/flower_feat` | `write()` 一張 128×128 影像（16,384 個 u32）；`read()`／`lseek()` 讀 496 字的結果 | 結果：236 特徵、FG_COUNT、ROW_PROJ、COL_PROJ、模式、傳輸 µs、總時間 µs |
| | ioctl `FF_IOC_GET_INFO`、`FF_IOC_SET_MODE`（0 CPU、1 DMA）、`FF_IOC_SET_FG` | |
| `/dev/egombox` | `read()` 等 RISC-V 訊息、`write()` 送最多 8 字、`poll()` | ioctl `MBOX_IOC_STATUS`（心跳、RISC-V 讀到的 ID） |
| `/dev/ledirq` | `read()` 等按鈕事件（`press N (hw count N)`）；`write()` 設 LED | ioctl `GET_INFO`、`SET_LED`、`CLEAR`、`SET_MODE`（暫存器模式可 `lseek`） |

### 3.7 軟體介面

- 網頁與 HTTP API：`http://<板子>:8080`，`/api/*`（Basic 登入、POST 要 JSON＋`X-Ego` 標頭＋同源）。
- MQTT：`ego-xz7/req` → `ego-xz7/res/<reply>`（和網頁同一套處理程式）、`ego-xz7/event`（retained 狀態）、`ego-xz7/cmd`。broker 需要帳密。說明在 [egodesk/pc/README_MQTT遠端操作.md](../egodesk/pc/README_MQTT遠端操作.md)。

## 4. 驗證（test scripts）

| 範圍 | 指令 | 檢查什麼 |
|---|---|---|
| RTL | `sh tb/run_tests.sh` | `led_irq_ctrl` 12 項、`flower_feat` 26 項（與板子驗證過的前一版電路位元一致、AXI-Stream、投影）、RISC-V＋mailbox＋LED 系統模擬、每張的記憶體存取次數 |
| flower_feat 對 Python | `python3 tb/check_python.py` | 電路模擬的 236 個特徵和 Python 參考模型逐位元比對，6 張影像 |
| 突變測試 | `python3 tb/mutation_test.py` | 故意植入 12 種錯誤，testbench 都要抓到 |
| 板子驅動 | `fftest`、`mboxtest status`、`ledirqtest`（`driver/apps/`） | CPU 與 DMA 結果位元一致、時間、RISC-V 心跳、按鈕中斷計數 |
| 驅動載入 | `sudo sh demo_driver.sh ledirq\|flower_feat\|egombox` | insmod → lsmod → `ls /dev` → 執行成功 → rmmod → lsmod → 執行失敗 |
| EgoDesk | `EGO_FAKE=1 python3 -m pytest -q egodesk/tests` | 151 項 |
| 安全 | `egodesk/tests/attack_web.py`、`attack_mqtt.py` | 網頁 107 項、MQTT 132 項攻擊 |
| 一致性 | `egodesk/tests/sim_web.py`、`release_check.py` | 隨機操作後資料庫與檔案一致；發布模型 640／640 |
| 辨識驗收 | 板子「重新診斷」＋驗收 SQL | 每類信心 ≥95% 的比例 ≥95% |

結果整理在 [VERIFICATION.md](VERIFICATION.md)。

## 5. 限制

- 只辨識**白紙上**的藥材；手拿著藥材不在展示範圍（手掌上的新畫面信心 ≥95% 只有 55～84%）。
- 一張照片最多辨識 **8 塊**（大塊優先，`model.MAX_PARTS`）；藥材要整塊在紅色辨識範圍內，彼此留空隙，碰在一起會算成一塊。
- 手在畫面裡時，只回報手上的那一個藥材。
- PL 一次處理 128×128，輸入固定 16,384 個像素；50 MHz。
- 只有 7 類；黨參與西洋參外型相近，是信心最低的兩類（96.0%、96.5%）。
- 功耗是 Vivado 估算（Confidence Low，沒有 SAIF）。
- 記憶體存取次數只算 PL 這一側，ARM 複製到 DMA 緩衝區、快取與 DDR 控制器內部沒有計入。
