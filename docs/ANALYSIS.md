# 分析（Breakdown）

目標是「拍一張白紙上的照片，說出每一塊是哪種藥材」。這個大問題拆成 10 個方塊（B1～B10）：每個方塊只做一件事，並寫清楚它收什麼、交出什麼。拆完再逐塊決定放 FPGA 還是 ARM，[DESIGN.md](DESIGN.md) 就照這些方塊和介面去做。

結論：**B4「逐像素計數」用 ARM 算最花時間，而且規則固定，所以做成 FPGA 電路**；常常要改規則的方塊留在 ARM 軟體。

## 1. 拆成哪些方塊

![Breakdown：10 個方塊與它們之間傳遞的資料](images/breakdown.png)

上層是 ARM 軟體，下層是 FPGA 電路，紫色的兩個方塊負責連接兩邊（FPGA 電路＋Linux 驅動）。箭頭上的字是方塊之間傳遞的資料。

B3 和 B4 會重複執行：第一輪看整張縮圖，找出藥材在哪裡（橘色）；之後每一塊藥材各執行一次，算那一塊的特徵（綠色）。照片裡有 3 塊藥材，就執行 1＋3＝4 次。

## 2. 每個方塊的輸入與輸出

| 方塊 | 解決什麼問題 | 輸入 | 輸出 | 放哪裡 | 程式 |
|---|---|---|---|---|---|
| **B1** 取像 | 拿到一張清楚的照片 | 拍照請求 | JPEG 照片 640×480 | ARM | [hw.py](../egodesk/ego/hw.py) |
| **B2** 前處理 | 消除燈光差異、統一大小 | JPEG（解碼成 320×240） | 校正後的照片，和它中央正方形縮成的 128×128 RGB 縮圖 | ARM | [model.py](../egodesk/ego/model.py) 的 `light_fix`、`prepare` |
| **B3** 影像搬運 | 把影像送進 FPGA、把結果拿回來 | 128×128 RGB（16,384 個 32-bit，64 KiB） | 像素流，每拍一個像素；完成後讀回 493 個整數 | ARM＋FPGA | [flower_feat.c](../driver/flower_feat/flower_feat.c)、AXI DMA |
| **B4** 逐像素計數 | 把影像變成數字 | 16,384 個像素、前景門檻 | 236 個特徵計數、前景像素數 1、列投影 128、行投影 128 | FPGA | [flower_feat.v](../rtl/flower_feat.v) |
| **B5** 找出每一塊藥材 | 一張照片可能有好幾塊 | 列／行投影、128×128 縮圖、校正後的照片 | 0～8 塊；每塊有框、細長度、填滿率，和從照片裁下來的 128×128 縮圖 | ARM | [bbox.py](../egodesk/ego/bbox.py)、[model.py](../egodesk/ego/model.py) 的 `piece_crop` |
| **B6** 分類 | 判斷是哪一種 | 每塊 238 個數字（236 計數＋2 形狀） | 每塊的類別（7 選 1）與信心 | ARM | [model.py](../egodesk/ego/model.py) 的 `Recognizer` |
| **B7** 顯示與保存 | 讓人看到並留下紀錄 | 類別、信心、框 | 觸控螢幕、網頁、MQTT 畫面；JPG＋JSON 紀錄 | ARM | [remote.py](../egodesk/ego/remote.py)、[webserver.py](../egodesk/ego/webserver.py)、[db.py](../egodesk/ego/db.py) |
| **B8** 按鈕與燈號 | 不靠螢幕也能操作 | 按鈕、辨識完成的通知 | 拍照請求；LED0 亮滅；ARM 沒回應時兩燈快閃 | FPGA | [led_irq_ctrl.v](../rtl/led_irq_ctrl.v)、[rv_subsys.v](../rtl/rv_subsys.v)、[main.c](../riscv/main.c) |
| **B9** 核心間訊息 | ARM 和 RISC-V 互相通知 | 一側寫入的 8 個 32-bit 字 | 另一側收到同樣 8 個字；ARM 側另有中斷 | ARM＋FPGA | [mailbox.v](../rtl/mailbox.v)、[egombox.c](../driver/egombox/egombox.c) |
| **B10** 訓練（離線） | 求出 B6 用的權重 | 標好類別的照片（特徵同樣由 B2～B5 產生） | 權重 238×7、偏移 7、每個特徵的平均與標準差 | ARM | [model.py](../egodesk/ego/model.py) 的 `TrainJob` |

FPGA 只輸出投影，不輸出整張遮罩，所以 B5 分塊時，ARM 會用同一條前景規則再算一次遮罩。

## 3. 怎麼決定放 FPGA 還是 ARM

每個方塊問三個問題，三個都是「是」才值得做成電路：

| 方塊 | 每個像素都要做？ | 只用整數加減、比較、小乘法？ | 規則固定、很少改？ | 決定 |
|---|---|---|---|---|
| B2 前處理 | 是 | 否（JPEG 解碼、縮放內插） | 否 | ARM |
| **B4 逐像素計數** | **是** | **是** | **是**（門檻用暫存器調整） | **FPGA** |
| B5 找出每一塊 | 部分 | 否（連通區域要反覆計算） | 否（v3.7.4 到 v3.7.30 改了二十多次） | ARM |
| B6 分類 | 否（每塊只有 238 個數字） | 否（小數運算） | 否（重新訓練就換權重） | ARM |

B1、B7、B10 需要檔案、網路和 USB，直接用 Linux。B8 不是為了速度才放 FPGA，而是為了不依賴 Linux：按下按鈕後 3 秒沒收到 ARM 回應，RISC-V 會自己讓兩顆燈快閃。

### 量測結果支持這個決定

B4 處理一張 128×128 影像（板子 `fftest`，2026-11-27）：

| 做法 | 時間 | 倍數 |
|---|---|---|
| ARM 用 numpy 計算 | 64.1 ms | 1× |
| FPGA，CPU 逐筆寫入像素 | 4.571 ms | 14× |
| FPGA，DMA 搬運像素 | **2.593 ms** | **24.7×** |

一張照片有 8 塊藥材時，B3＋B4 要執行 9 次：numpy 約 0.58 秒，FPGA 約 23 ms。

板子上實測 8 塊藥材的整個特徵階段是 276 ms，多出來的主要是 ARM 上的裁切與資料轉換（還沒有分段計時）。所以計數已經不是瓶頸，下一步要改善的是軟體。

## 4. 把 B4 再往下拆

B4 是主要的硬體設計，所以再拆成 7 個小方塊。每個小方塊對應 `flower_feat.v` 裡的一組計數器或緩衝，全部共用同一個像素狀態機。

```mermaid
flowchart LR
    IN["像素<br/>RGB"] --> C1["B4.1 顏色統計"]
    IN --> C2["B4.2 顏色直方圖"]
    IN --> C3["B4.3 前景與投影"]
    IN --> C4["B4.4 灰階縮小<br/>64×64"]
    C4 --> C5["B4.5 3×3 視窗"]
    C5 --> C6["B4.6 紋路直方圖"]
    C5 --> C7["B4.7 方向直方圖"]
```

| 小方塊 | 輸入 | 輸出 | 計數器數量 | 結果位址 | FSM 狀態 |
|---|---|---|---|---|---|
| B4.1 顏色統計 | RGB | R、G、B 的總和與平方和 | 6 | 0x040 | A |
| B4.2 顏色直方圖（HSV） | RGB | 色相 18 × 飽和度 3 × 亮度 3 | 162 | 0x100 | A、B、H |
| B4.3 前景與投影 | RGB、門檻 `FG_CFG` | 前景像素數、每列與每行的前景數 | 1＋128＋128 | 0x01C、0x600、0x800 | A、H |
| B4.4 灰階縮小 | RGB | 每 2×2 像素合成一個灰階點 | —（列緩衝 64） | 內部使用 | A、B |
| B4.5 3×3 視窗 | 64×64 灰階點 | 中心點與 8 個鄰居 | —（列緩衝 2×64） | 內部使用 | W |
| B4.6 紋路直方圖（LBP） | 3×3 視窗 | 59 種紋路各出現幾次 | 59 | 0x400 | L |
| B4.7 方向直方圖（梯度） | 3×3 視窗 | 9 個方向的明暗變化強度 | 9 | 0x500 | L、G、G2 |

輸出合計 6＋162＋257＋59＋9＝493 個整數，就是第 2 節 B4 的輸出。其中 236 個（6＋162＋59＋9）是分類特徵，257 個用來找藥材。

## 5. 從 Breakdown 接到 Design

| 方塊 | 設計成什麼 | 方塊之間的介面 | 白板項目 | 怎麼驗證 |
|---|---|---|---|---|
| B4 | `flower_feat`：AXI4-Lite slave＋AXI-Stream slave | 收 DMA 的像素流；結果由 ARM 讀暫存器 | ① Slave、② RTL | 和 Python 參考模型逐位元比對，26 項 |
| B3 | AXI DMA＋`flower_feat.ko` | DDR 經 HP0 到 AXI-Stream；完成時發中斷 | ③ Driver | `fftest`：CPU 與 DMA 結果相同、量時間 |
| B8 | `led_irq_ctrl`（slave）＋`rv_subsys`（PicoRV32，master） | RISC-V 經 AXI4-Lite master 讀按鈕、寫 LED | ① Master、Slave、② RTL | `led_irq_ctrl` 12 項、RISC-V 系統模擬 |
| B9 | `mailbox`（兩個 AXI4-Lite slave 埠）＋`egombox.ko` | 8 個字的訊息＋門鈴中斷 | ① Slave、② RTL、③ Driver | `mboxtest`、RISC-V 系統模擬 |
| B1、B2、B5、B6、B7、B10 | EgoDesk（Python，在 ARM 上執行） | 程式內的函式呼叫；對外是網頁與 MQTT | 功能 | `pytest` 151 項、5 折交叉驗證 |

- 模組的 input／output、狀態機、流程圖：[DESIGN.md](DESIGN.md)
- 位址、暫存器、訊息格式：[SPEC.md](SPEC.md) 第 3 節
- 期待與量測的對照：[VERIFICATION.md](VERIFICATION.md)
- 記憶體存取次數：[PPA.md](PPA.md)

這份分析和 [SPEC.md](SPEC.md) 是交給 Claude 產生、修改程式的主要輸入，過程見 [分工.md](../分工.md)。
