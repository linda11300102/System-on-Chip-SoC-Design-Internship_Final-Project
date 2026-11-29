# PPA：效能、功耗、面積（Vivado 2026.1，XC7Z020-CLG484-1）

PL 時脈 FCLK0 = 50 MHz（週期 20 ns）。數字來自 2026-11-27 用 `vivado/` 的設計重新產生的 bitstream（就是 Release 裡的那一個）的 `report_utilization`、`report_power`、`report_timing_summary`。效能是板子上 `fftest` 量的；那時的 bitstream 和現在的只差 RISC-V 韌體（BRAM 內容），flower_feat 的邏輯與繞線完全相同。

## 效能（每張 128×128 RGB 影像算 236 個特徵＋投影）

| 做法 | 時間 | 倍數 |
|---|---|---|
| ARM numpy（Python） | 64.1 ms | 1× |
| PL，CPU 逐筆寫入 AXI4-Lite | 4.571 ms（傳輸 4,285 µs） | 14× |
| PL，AXI DMA 從 DDR 經 HP0 送 AXI-Stream | **2.593 ms**（傳輸 2,309 µs） | **24.7×** |

PL 的結果和 numpy 版逐位元相同（`fftest` 與 `tb/check_flower_feat.py`）。

## 面積

| 資源 | 用量 | 比例 | 其中 flower_feat |
|---|---|---|---|
| LUT | 35,559 | 66.8% | 32,512 |
| FF | 11,165 | 10.5% | |
| BRAM | 3 | | |
| DSP | 0 | | |

## 功耗（Vivado 估算，Confidence Low）

| 項目 | 功耗 |
|---|---|
| 晶片總計 | 1.779 W |
| PS7（ARM、DDR 控制器） | 1.525 W |
| PL 動態（時脈 0.047、邏輯 0.028、訊號 0.029、I/O 0.003） | 約 0.107 W（flower_feat 0.087 W、rv_subsys 0.004 W、axi_dma 0.004 W、mailbox 0.003 W） |
| 靜態 | 0.147 W |
| 接面溫度 | 45.5 °C |

Confidence Low 是因為沒有餵模擬的切換活動（SAIF），Vivado 用預設的切換率估算。

## 時序

| 項目 | 數值 |
|---|---|
| WNS（setup） | +3.640 ns |
| WHS（hold） | +0.027 ns |
| 可達頻率（估算） | 約 61 MHz（20 − 3.640 = 16.36 ns） |
