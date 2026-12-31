# PPA：效能、功耗、面積（Vivado 2026.1，XC7Z020-CLG484-1）

PL 時脈 FCLK0 = 50 MHz（週期 20 ns）。數字來自 2026-11-27 用 `vivado/` 的設計重新產生的 bitstream（就是 Release 裡的那一個）的 `report_utilization`、`report_power`、`report_timing_summary`。效能是板子上 `fftest` 量的；那時的 bitstream 和現在的只差 RISC-V 韌體（BRAM 內容），flower_feat 的邏輯與繞線完全相同。

## 效能（每張 128×128 RGB 影像算 236 個特徵＋投影）

| 做法 | 時間 | 倍數 |
|---|---|---|
| ARM numpy（Python） | 64.1 ms | 1× |
| PL，CPU 逐筆寫入 AXI4-Lite | 4.571 ms（傳輸 4,285 µs） | 14× |
| PL，AXI DMA 從 DDR 經 HP0 送 AXI-Stream | **2.593 ms**（傳輸 2,309 µs） | **24.7×** |

電路模擬的結果和 numpy 版逐位元相同（`tb/check_python.py`）；板子上 CPU 和 DMA 兩種送法的結果也逐位元相同（`fftest`）。

## 面積

| 資源 | 用量 | 比例 | 其中 flower_feat |
|---|---|---|---|
| LUT | 35,559 | 66.8% | 32,512 |
| FF | 11,165 | 10.5% | |
| BRAM | 3 | | |
| DSP | 0 | | |

![Utilization](../成果/03c_Utilization.png)

## 功耗（Vivado 估算，Confidence Low）

| 項目 | 功耗 |
|---|---|
| 晶片總計 | 1.779 W |
| PS7（ARM、DDR 控制器） | 1.525 W |
| PL 動態（時脈 0.047、邏輯 0.028、訊號 0.029、I/O 0.003） | 約 0.107 W（flower_feat 0.087 W、rv_subsys 0.004 W、axi_dma 0.004 W、mailbox 0.003 W） |
| 靜態 | 0.147 W |
| 接面溫度 | 45.5 °C |

Confidence Low 是因為沒有餵模擬的切換活動（SAIF），Vivado 用預設的切換率估算。

上表是實作時存下的報告（impl_1）。打開 Implemented Design 後在 GUI 重新跑 Report Power，得到 1.781 W（PL 的 I/O 0.004 W），差 0.002 W，是重新估算的小幅變動。

| 實作時的報告（1.779 W） | GUI 重新估算（1.781 W） |
|---|---|
| ![Power impl_1](../成果/03e_Power.png) | ![Power GUI](../成果/03e2_Power_GUI重新估算.png) |

各模組功耗：

![各模組功耗](../成果/03e3_Power_各模組.png)

## 時序

| 項目 | 數值 |
|---|---|
| WNS（setup） | +3.640 ns |
| WHS（hold） | +0.027 ns |
| 可達頻率（估算） | 約 61 MHz（20 − 3.640 = 16.36 ns） |

![Timing](../成果/03d_Timing.png)

impl_1 總覽（WNS、功耗、資源一行看完）：

![Design Runs](../成果/03g_DesignRuns.png)

## 記憶體存取次數（每張 128×128 影像，DMA 路徑）

數字來自 `tb/tb_memcount.v`：用 Icarus Verilog 跑 `rtl/flower_feat.v`，照驅動程式 `ff_write`／`ff_collect` 的順序送 6 張測試影像，在每個時脈依 pixel FSM 的狀態計數。不需要板子；`sh tb/run_tests.sh` 會一起跑。

### 晶片外（DDR 與 AXI 匯流排）

| 存取 | 次數 | 說明 |
|---|---|---|
| DDR → PL（AXI DMA 經 HP0 讀） | 16,384 次 32-bit，共 64 KiB | 每個像素只讀一次，之後不再回 DDR；DMA 用 IP 預設 32-bit、每 burst 16 拍時約 1,024 個 burst |
| AXI-Stream 拍數 | 16,384 | 一拍一個像素（模擬實測） |
| flower_feat AXI4-Lite 寫 | 2 | START＋IRQ_EN、清 DONE |
| flower_feat AXI4-Lite 讀 | 494 | 1 次 STATUS＋493 個結果（6＋162＋59＋9＋1＋128＋128） |
| AXI DMA 暫存器 | 寫 3、讀 2 | SA、LENGTH、SR 清除；SR 讀兩次 |
| 對照：CPU 逐筆寫入路徑 | AXI4-Lite 寫 16,384＋2、讀 494 | 每個像素一次 GP0 交易，所以比 DMA 慢（4.571 ms 對 2.593 ms） |

### 晶片內（flower_feat 的暫存器陣列）

| 陣列 | 讀 | 寫 | 何時 |
|---|---|---|---|
| hsv_hist[162] | 16,384 | 16,384 | 每個像素一次讀改寫 |
| ds_line[64] | 4,096 | 4,096 | 2×2 降取樣：偶數列寫、奇數列讀 |
| lb0[64]、lb1[64] | 各 4,096 | 各 4,096 | 64×64 灰階的 3×3 視窗列緩衝 |
| lbp_hist[59] | 3,844 | 3,844 | 62×62 個完整視窗 |
| grad_hist[9] | 3,844 | 3,844 | 同上 |
| row_proj[128]、col_proj[128] | 各 fg | 各 fg | 只有前景像素；fg 是前景像素數（0～16,384，看影像） |
| 清除（START 後 162 個時脈） | | 678 | 所有直方圖、列緩衝、投影歸零 |

- 合計：讀 36,360＋2×fg，寫 37,038＋2×fg。前景佔滿整張（fg = 16,384）時最多讀 69,128、寫 69,806。
- 平均每個像素：DDR 讀 1 次（4 B）；晶片內讀約 2.2 次、寫約 2.3 次（不含投影）。
- 一張影像從 START 到 DONE 是 114,098 個時脈，約 7.0 個時脈／像素；50 MHz 時是 2.28 ms，和板子量的 DMA 傳輸 2,309 µs 吻合。
- 限制：只算 PL 這一側。ARM 把影像從使用者空間複製到 DMA 緩衝區（64 KiB `copy_from_user`）、快取與 DDR 控制器內部的存取沒有計入，那要在板子上用效能計數器量。
