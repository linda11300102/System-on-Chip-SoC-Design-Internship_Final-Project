# 程式導覽

這份文件帶你讀懂程式：先看一張照片經過哪些檔案，再看每一層最關鍵的一段程式，最後是「想改功能時改哪裡」。

[一張照片走過的程式](#1-一張照片走過的程式) ・ [FPGA 電路](#2-fpga-電路verilog) ・ [Linux 驅動](#3-linux-驅動c) ・ [RISC-V 韌體](#4-risc-v-韌體c) ・ [辨識與訓練](#5-辨識與訓練python) ・ [應用程式](#6-應用程式-egodeskpython) ・ [想改功能](#7-想改功能時改哪裡) ・ [檔案清單](#8-檔案清單)

## 1. 一張照片走過的程式

| 順序 | 做什麼 | 程式 | 在哪裡執行 |
|---|---|---|---|
| 1 | 收到「拍照」：螢幕、網頁、MQTT 或板子按鈕 | [photo.py](../egodesk/apps/photo.py)、[remote.py](../egodesk/ego/remote.py)、[rv_link.py](../egodesk/ego/rv_link.py) | ARM |
| 2 | 從 USB 攝影機取最新一張 JPEG | [hw.py](../egodesk/ego/hw.py) 的 `Camera` | ARM |
| 3 | 用白紙顏色校正光線，縮成 128×128 | [model.py](../egodesk/ego/model.py) 的 `light_fix`、`prepare` | ARM |
| 4 | 送進 FPGA 第一次，判斷有沒有藥材 | [fpga.py](../egodesk/ego/fpga.py) → [flower_feat.c](../driver/flower_feat/flower_feat.c) → [flower_feat.v](../rtl/flower_feat.v) | ARM → FPGA |
| 5 | 把藥材分成一塊一塊，每塊裁一張 128×128 | [bbox.py](../egodesk/ego/bbox.py) 的 `shape_info`、`model.py` 的 `piece_crop` | ARM |
| 6 | 每一塊再送進 FPGA 一次，得到特徵 | 和第 4 步相同，由 `model.py` 的 `part_vec` 呼叫 | ARM → FPGA |
| 7 | 替 7 個類別打分數，取最高的 | `model.py` 的 `Recognizer.predict` | ARM |
| 8 | 顯示、存檔、送 MQTT、通知 RISC-V 熄燈 | [system.py](../egodesk/ego/system.py) 的 `save_result`、`remote.py`、[mqtt_link.py](../egodesk/ego/mqtt_link.py) | ARM、RISC-V |

第一次讀程式，建議照這個順序：`model.py` 的 `predict` → `bbox.py` 的 `shape_info` → `flower_feat.c` 的 `ff_write` → `flower_feat.v` 的像素狀態機。

## 2. FPGA 電路（Verilog）

[flower_feat.v](../rtl/flower_feat.v) 是特徵加速器。像素一個一個進來，每個像素走過下面的狀態，更新各組計數器：

| 狀態 | 動作 |
|---|---|
| `S_A` | 累加 RGB 與平方；算出飽和度、亮度、灰階、是不是前景 |
| `S_B` | 決定色相區間；把 2×2 像素合成一個灰階點 |
| `S_H` | 顏色直方圖加 1；前景像素讓列、行投影加 1 |
| `S_W` | 把新的灰階點推進 3×3 視窗 |
| `S_L` | 紋路（LBP）直方圖加 1；算左右、上下的明暗差 |
| `S_G`、`S_G2` | 決定明暗變化的方向，累加強度 |
| `S_N` | 換下一個像素；第 16,384 個時設定 `DONE` 並發出中斷 |

例如 `S_H` 就是「替這個像素的顏色記一票」：

```verilog
S_H: begin
    hsv_hist[hidx_r] <= hsv_hist[hidx_r] + 16'd1;   // 顏色直方圖
    if (fg_r) begin                                 // 是藥材才記位置
        row_proj[y] <= row_proj[y] + 8'd1;
        col_proj[x] <= col_proj[x] + 8'd1;
        fg_count    <= fg_count + 15'd1;
    end
    st <= win_r ? S_W : S_N;
end
```

設計上的三個重點：

- **沒有除法器**：色相、飽和度、方向都改成「乘完再比大小」，全部是整數，所以能和 [feat.py](../egodesk/ego/feat.py) 逐位元比對。
- **兩個像素入口**：CPU 可以逐筆寫 `PIXEL` 暫存器，DMA 走 AXI-Stream；兩者共用同一條計算路徑。
- **反壓**：電路還在算時會讓 `s_axis_tready` 保持 0，DMA 自動等待，不會漏像素。

其他模組：[mailbox.v](../rtl/mailbox.v) 讓 ARM 和 RISC-V 互傳 8 個字的訊息；[led_irq_ctrl.v](../rtl/led_irq_ctrl.v) 處理按鈕去彈跳、中斷和 LED；[rv_subsys.v](../rtl/rv_subsys.v) 是 PicoRV32 加 8 KB 記憶體。暫存器表見 [SPEC.md](SPEC.md) 第 3 節。

## 3. Linux 驅動（C）

[flower_feat.c](../driver/flower_feat/flower_feat.c) 讓應用程式用「寫檔、讀檔」的方式使用加速器：對 `/dev/flower_feat` 寫入一張影像，再讀出結果。主要流程在 `ff_write`（以下省略鎖與錯誤處理）：

```c
copy_from_user(ff->buf, buf, len);                      /* 影像放進 DMA 緩衝區 */
ff->done = false;  ff->dma_done = false;                /* 先清旗標，再啟動 */
iowrite32(0x3, ff->base + REG_CTRL);                    /* START + 允許中斷 */
iowrite32(lower_32_bits(ff->buf_bus), ff->dma + DMA_SA);
iowrite32(IMG_BYTES, ff->dma + DMA_LEN);                /* 寫入長度，DMA 就開始搬 */
wait_event_timeout(ff->wq, READ_ONCE(ff->dma_done), msecs_to_jiffies(500));
wait_event_timeout(ff->wq, READ_ONCE(ff->done), msecs_to_jiffies(500));
ff_collect(ff);                                         /* 讀回 493 個計數 */
```

- **等待時不佔 CPU**：程式睡著，由中斷服務程式 `ff_isr`、`ff_dma_isr` 叫醒；等超過 500 ms 就回報錯誤，DMA 逾時還會先重設。
- **兩種鎖**：`mutex` 保證一次只處理一張；`spinlock` 保護和中斷共用的旗標，因為中斷裡不能睡眠。
- **DMA 緩衝區**：用 `dmam_alloc_coherent` 配置，避免 CPU 快取和 DDR 內容不一致。

另外兩個驅動：[egombox.c](../driver/egombox/egombox.c) 收發 RISC-V 的訊息，[ledirq.c](../driver/ledirq/ledirq.c) 示範按鈕中斷。測試程式在 [driver/apps/](../driver/apps/)。

## 4. RISC-V 韌體（C）

[main.c](../riscv/main.c) 是一個不停執行的迴圈，負責四件事：

1. 按鈕按下 → 透過 mailbox 通知 ARM 拍照，並點亮 LED0。
2. 收到辨識結果 → LED0 熄滅，表示辨識完成。
3. 按下按鈕後 3 秒沒有回應 → 兩顆燈一起快閃 3 下。
4. 每 0.5 秒送一次心跳，讓 ARM 知道 RISC-V 還在執行。

韌體編譯後由 [bin2v.py](../riscv/bin2v.py) 轉成 `rtl/rv_fw_ram.v`，和 FPGA 設定檔一起載入，所以上電就會執行。

> 2026-12-26 拿掉了「LED1 閃幾下代表哪一種藥材」，因為螢幕已經會顯示結果。這個修改通過模擬（`tb/tb_rv_system.v`），還沒有上板；Release v3.7.30 的 `BOOT.BIN` 仍是修改前的韌體，重新產生 FPGA 設定檔後才會套用。

## 5. 辨識與訓練（Python）

**找藥材**：一個點夠鮮豔，或比白紙明顯暗，就算藥材。FPGA 裡用的是同一條規則。

```python
fg = ((a.max(axis=2) - a.min(axis=2)) >= c_th) | (a.max(axis=2) < d_th)   # bbox.py，門檻 40 與 160
```

相鄰的點歸成同一塊，大塊優先，最多 8 塊（`MAX_PARTS`）。

**特徵**：每一塊用 238 個數字描述。前 236 個由 FPGA 計數，形狀由 ARM 計算。

| 內容 | 數量 | 描述什麼 |
|---|---|---|
| RGB 平均與標準差 | 6 | 整體顏色 |
| HSV 直方圖（18×3×3） | 162 | 各種顏色各有多少 |
| LBP 直方圖 | 59 | 表面紋路 |
| 梯度方向直方圖 | 9 | 明暗變化的方向 |
| 細長度、填滿率 | 2 | 形狀 |

**分類**：使用多類邏輯斯迴歸（softmax），`predict` 裡只有一行。標準化之後乘上權重 `W`、加上偏移 `b`，再換算成總和為 1 的分數：

```python
P = softmax(((np.array(vecs) - m["mu"]) / m["sd"]) @ m["W"] + m["b"])
```

**訓練**：`TrainJob` 從權重 0 開始，重複「用目前的權重猜、和答案比較、往誤差變小的方向修正」。每張照片會多學一份左右鏡射，張數少的類別會加重。訓練在板子的背景執行，不需要重新產生 FPGA 設定檔。

**檢查訓練照片**：[datacheck.py](../egodesk/ego/datacheck.py) 做 5 折交叉驗證，每張照片都由沒看過它的模型判斷；驗收數字就是從這裡來的。

## 6. 應用程式 EgoDesk（Python）

[egodesk.py](../egodesk/egodesk.py) 是主程式，由 systemd 開機自動啟動。同時進行的工作：

| 工作 | 程式 |
|---|---|
| 主迴圈：讀觸控、更新畫面、執行辨識 | `egodesk.py` |
| 讀攝影機，只保留最新一張 | `ego/hw.py` |
| 網頁與 HTTP API | [ego/webserver.py](../egodesk/ego/webserver.py) |
| MQTT 請求與狀態發布 | [ego/mqtt_rpc.py](../egodesk/ego/mqtt_rpc.py)、`ego/mqtt_link.py` |
| 等 RISC-V 的按鈕訊息 | `ego/rv_link.py` |
| 檔案有變動時更新索引 | [ego/db.py](../egodesk/ego/db.py) |

- **辨識集中在主迴圈**：網頁和 MQTT 不直接呼叫辨識器，而是把工作排進佇列，由主迴圈依序執行。
- **網頁和 MQTT 共用一套程式**：MQTT 的請求交給 `RpcHandler`，它繼承網頁的處理程式，所以兩邊的功能和檢查相同。
- **檔案是唯一的資料來源**：照片和模型都是一般檔案，SQLite 只是索引，壞了可以重建。

資料放在板子的 `/home/ego/herb/`：

| 資料夾 | 內容 |
|---|---|
| `results/` | 辨識結果：每筆一個 JPG 和 JSON，另有總表 `results.csv` |
| `training/dataset/<類別>/` | 訓練照片 |
| `training/models/` | 訓練好的模型（`.npz`）與說明（`.json`） |

## 7. 想改功能時改哪裡

| 想改什麼 | 改哪裡 | 要重做什麼 |
|---|---|---|
| 加一個觸控螢幕功能 | 複製 [apps/_template.py](../egodesk/apps/_template.py)，桌面會自動列出 | 重新啟動 EgoDesk |
| 網頁或 MQTT 功能 | `ego/webserver.py`（兩邊共用）與 [web/app.js](../egodesk/web/app.js) | 重新啟動 EgoDesk |
| 找藥材的門檻 | `ego/bbox.py` 的 `FG_C_TH`、`FG_D_TH`（會寫進 FPGA 暫存器），並更新 `FEAT_VER` | 重新訓練模型 |
| 一張最多幾塊 | `ego/model.py` 的 `MAX_PARTS` | 重新啟動 EgoDesk |
| 按鈕與燈號的行為 | `riscv/main.c` | `make -C riscv`，再重新產生 FPGA 設定檔 |
| 特徵的算法 | `rtl/flower_feat.v`、`ego/feat.py` 要一起改，並更新 `FEAT_VER` | 模擬比對、重新產生 FPGA 設定檔、重新訓練 |

改完請執行測試，指令見 [BUILD.md](BUILD.md)。

## 8. 檔案清單

| 資料夾 | 內容 |
|---|---|
| [rtl/](../rtl/) | Verilog：`flower_feat.v`、`mailbox.v`、`led_irq_ctrl.v`、`rv_subsys.v`、`rv_fw_ram.v`（內含韌體）、`picorv32.v`（第三方，ISC） |
| [tb/](../tb/) | testbench、`run_tests.sh`、與 Python 版逐位元比對的腳本 |
| [riscv/](../riscv/) | RISC-V 韌體與轉換工具 |
| [vivado/](../vivado/) | Block Design Tcl、建專案腳本、XDC、檢查腳本 |
| [driver/](../driver/) | 三個 Linux 驅動、測試程式、安裝與示範腳本 |
| [linux/](../linux/) | U-Boot、kernel、裝置樹、Ubuntu 離線安裝程式 |
| [egodesk/ego/](../egodesk/ego/) | 應用程式核心：辨識、硬體介面、網頁、MQTT、資料庫 |
| [egodesk/apps/](../egodesk/apps/) | 觸控螢幕的各個功能，一個檔案一個 |
| [egodesk/web/](../egodesk/web/)、[egodesk/pc/](../egodesk/pc/) | 網頁、筆電的 MQTT dashboard |
| [egodesk/tests/](../egodesk/tests/) | 單元測試、攻擊測試、隨機模擬、測試報告 |
| [成果/](../成果/) | 展示影片、實機照片與截圖 |
