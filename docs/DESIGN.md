# 設計（Design）

依 [ANALYSIS.md](ANALYSIS.md) 拆出的方塊（B1～B10）與介面來設計：PL 放三顆自己寫的 AXI IP＋一顆 RISC-V 子系統，ARM 跑 Ubuntu、驅動與 EgoDesk。Block Design 是 `vivado/design_1_bd.tcl`。

## 1. 系統架構

```mermaid
flowchart LR
    subgraph PS["PS：ARM Cortex-A9 ×2（Ubuntu 26.04、kernel 6.18）"]
        APP["EgoDesk<br/>辨識、網頁、MQTT"]
        DRV["驅動<br/>flower_feat.ko、egombox.ko、ledirq.ko"]
        GP0["M_AXI_GP0"]
        HP0["S_AXI_HP0"]
        DDR[("DDR3")]
        GIC["GIC<br/>IRQ_F2P[3:0]"]
    end
    subgraph PL["PL：50 MHz"]
        SMC["AXI SmartConnect<br/>2 主 5 從"]
        FF["flower_feat<br/>AXI4-Lite slave＋AXI-Stream"]
        DMA["AXI DMA<br/>MM2S"]
        SMCHP["SmartConnect HP"]
        MB["mailbox<br/>2 個 AXI4-Lite slave"]
        LED["led_irq_ctrl<br/>AXI4-Lite slave"]
        RV["rv_subsys<br/>PicoRV32＋8 KB RAM<br/>AXI4-Lite master"]
    end
    CAM["USB 攝影機"] --> APP
    APP --> DRV --> GP0 --> SMC
    RV -- m_axi --> SMC
    SMC --> FF & DMA & MB & LED
    DMA -- 讀影像 --> SMCHP --> HP0 --> DDR
    DMA -- AXI-Stream --> FF
    BTN["按鈕 BTNC"] --> LED --> LEDS["LED0、LED1"]
    LED -- "irq [0]" --> GIC
    FF -- "irq [1]" --> GIC
    DMA -- "irq [2]" --> GIC
    MB -- "irq_a [3]" --> GIC
```

## 2. 子模組介面（input／output）

| Breakdown 方塊 | 模組 | 輸入 | 輸出 | 接到 |
|---|---|---|---|---|
| B4 逐像素計數 | `flower_feat` | `s_axi`（AXI4-Lite，12-bit 位址）、`s_axis`（32-bit tdata／tvalid／tlast） | `s_axis_tready`、`irq`（DONE & IRQ_EN） | SmartConnect M01、DMA M_AXIS_MM2S、IRQ_F2P[1] |
| B3 影像搬運 | `axi_dma`（Xilinx IP，無 SG） | `S_AXI_LITE` 控制 | `M_AXI_MM2S`（讀 DDR）、`M_AXIS_MM2S`、`mm2s_introut` | SmartConnect M04、HP0、flower_feat、IRQ_F2P[2] |
| B9 核心間訊息 | `mailbox` | `s_axi_a`（ARM）、`s_axi_r`（RISC-V） | `irq_a`、`irq_r` | SmartConnect M02／M03、IRQ_F2P[3] |
| B8 按鈕與燈號 | `led_irq_ctrl` | `s_axi`、`btn_in` | `led_out[1:0]`、`irq`（PENDING & MASK） | SmartConnect M00、板子按鈕與 LED、IRQ_F2P[0] |
| B8 按鈕與燈號 | `rv_subsys` | `aclk`、`aresetn`、`rv_resetn` | `m_axi`（AXI4-Lite master） | SmartConnect S01 |

位址與暫存器見 [SPEC.md](SPEC.md) 第 3 節。

## 3. flower_feat 內部

```mermaid
flowchart LR
    IN["像素入口<br/>PIXEL 暫存器 或 s_axis"] --> FSM["像素 FSM"]
    FSM --> ACC["RGB 和、平方和"]
    FSM --> HSV["整數 HSV → hsv_hist[162]"]
    FSM --> FG["前景判斷（FG_CFG）<br/>row_proj[128]、col_proj[128]、FG_COUNT"]
    FSM --> DS["2×2 降取樣 → ds_line[64]"]
    DS --> WIN["3×3 視窗（lb0、lb1 列緩衝）"]
    WIN --> LBP["uniform LBP → lbp_hist[59]"]
    WIN --> GRD["梯度方向 → grad_hist[9]"]
    ACC & HSV & FG & LBP & GRD --> REG["AXI4-Lite 讀回"]
```

### 像素 FSM

每個像素 5～9 個時脈（平均約 7.0），16,384 個像素約 114,098 時脈。

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> A: 有像素（pix_go）
    A --> B: 累加 RGB、算 S／V 區間、灰階、前景
    B --> H: 色相區間、2×2 降取樣
    H --> W: 湊滿一個 64×64 灰階點
    H --> N: 否則
    W --> L: 視窗完整（X ≥ 2 且 Y ≥ 2）
    W --> N: 否則
    L --> G: LBP 直方圖 +1、算 gx、gy
    G --> G2: 梯度方向區間
    G2 --> N: 梯度直方圖 += |gx|+|gy|
    N --> IDLE: 下一個像素；第 16,384 個時 DONE=1
```

START 後先花 162 個時脈把所有直方圖、列緩衝、投影清成 0（清除期間 FSM 停在 IDLE）。

## 4. 驅動流程：一張影像（DMA 模式）

```mermaid
sequenceDiagram
    participant U as EgoDesk（使用者空間）
    participant K as flower_feat.ko
    participant D as AXI DMA
    participant F as flower_feat
    U->>K: write(64 KiB 影像)
    K->>K: mutex、copy_from_user 到 DMA 緩衝區
    K->>F: CTRL = START + IRQ_EN
    K->>D: SA、LENGTH = 65536
    D->>F: AXI-Stream 16,384 拍
    D-->>K: IRQ（MM2S 完成）
    F-->>K: IRQ（DONE）
    K->>F: 寫 PIXCOUNT（清 DONE）
    K->>F: 讀 493 個結果
    K-->>U: write() 回傳
    U->>K: read() 496 字結果
```

兩個等待都有 500 ms 逾時；DMA 錯誤或逾時會記在 `errors`，`ioctl(FF_IOC_GET_INFO)` 讀得到。

## 5. 流程圖（AoV）：一張照片的辨識

```mermaid
flowchart TD
    S(["攝影機一張 320×240"]) --> L["白紙校正"]
    L --> C["取中央 85% 正方形，縮成 128×128"]
    C --> H{"有手？"}
    H -- 有 --> HM["手塗成白紙"] --> P1
    H -- 沒有 --> P1["PL 第 1 次：前景投影"]
    P1 --> B{"找到藥材？"}
    B -- 沒有 --> O["其他（空白）"]
    B -- 有 --> SEG["分塊（ARM），最多 8 塊"]
    SEG --> LOOP["每一塊：裁成正方形<br/>PL 第 2 次：236 特徵＋2 形狀特徵"]
    LOOP --> CL["標準化 → 多類邏輯斯迴歸"]
    CL --> HO{"有手？"}
    HO -- 有 --> ONE["只留手上那一塊"] --> R
    HO -- 沒有 --> R["每塊：類別、信心、框"]
    O --> R
    R --> UI["觸控螢幕、網頁、MQTT 顯示"]
    R --> SV["存進辨識紀錄"]
    R --> RV["結果經 mailbox 給 RISC-V：LED1 閃（類別+1）次"]
```

影片辨識每一格走同一個流程，再用最近 7 格投票；結果穩定、和上一筆不同、隔 3 秒以上時自動存一筆。

## 6. 按鈕拍照：ARM 與 RISC-V

```mermaid
sequenceDiagram
    participant B as 按鈕
    participant R as RISC-V 韌體
    participant M as mailbox
    participant A as ARM（egombox.ko＋EgoDesk）
    B->>R: led_irq_ctrl PENDING（輪詢）
    R->>M: TX_MSG[0]=CAPTURE、按門鈴
    R->>R: LED0 亮
    M-->>A: irq_a
    A->>M: BUSY
    A->>A: 拍照辨識
    A->>M: RESULT（類別、信心）
    M-->>R: RX pending（輪詢）
    R->>R: LED0 滅，LED1 閃（類別+1）次
    Note over R: 3 秒沒回應：兩顆 LED 快閃 3 次
```

## 7. 軟體：網頁與 MQTT 走同一條路

```mermaid
flowchart LR
    W["瀏覽器"] -- HTTP --> WS["webserver.RpcHandler"]
    PC["筆電 dashboard"] -- "ego-xz7/req" --> BR[("Mosquitto<br/>筆電")] --> MQ["mqtt_rpc"] --> WS
    WS --> ACT["db.act()<br/>唯一的修改入口"]
    ACT --> FS[("照片、模型檔案<br/>唯一的真相")]
    ACT --> DB[("SQLite 索引")]
    WS -- 回答 --> MQ -- "ego-xz7/res/&lt;reply&gt;" --> BR --> PC
```
