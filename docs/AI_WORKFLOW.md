# 餵給 AI：規格與分析如何變成程式

組員之一是 Claude（Anthropic 的 AI）。做法是把 [SPEC.md](SPEC.md)、[ANALYSIS.md](ANALYSIS.md) 這類規格、分析與量測結果交給 Claude，由它寫出或修改 RTL、驅動、EgoDesk 與測試；每一次都用 testbench、自動測試和板子實測驗證，再把結果回饋給它。

## 1. 流程

```mermaid
flowchart LR
    S["規格與分析<br/>白板要求、暫存器表、量測數字"] --> P["交給 Claude"]
    P --> C["產生或修改<br/>RTL／驅動／EgoDesk／測試／文件"]
    C --> V1["模擬與自動測試<br/>tb/run_tests.sh、pytest、攻擊測試"]
    V1 -- 失敗 --> P
    V1 -- 通過 --> B["上板實測<br/>fftest、驗收 SQL、截圖、錄影"]
    B -- 不符合期待 --> F["回饋：截圖、影片、SQL 結果"]
    F --> P
    B -- 符合 --> R["發布更新包、寫進文件"]
```

## 2. 分工

| 誰 | 負責 |
|---|---|
| 我 | 題目與規格、驗收標準（每類信心 ≥95%）、接線與上板、拍訓練照片、看結果截圖錄影、決定展示範圍與最後版本 |
| Claude | 依規格寫 RTL、testbench、Linux 驅動、RISC-V 韌體、EgoDesk（辨識、網頁、MQTT）、自動測試、文件；分析量測數據、提出做法讓我選 |
| 我家那隻 | 利用AI製作demo初版(太無聊)、增加調整要求 |


## 3. 實例

### 3.1 flower_feat：從規格到位元一致

- 給 AI 的輸入：特徵定義（HSV 162、LBP 59、梯度 9、統計 6）、「不能用除法」、AXI4-Lite 與 AXI-Stream 兩個入口、暫存器表、Python 參考模型。
- AI 產出：`rtl/flower_feat.v`（像素 FSM、整數 HSV）、`tb/tb_flower_feat.v`、`tb/check_flower_feat.py`。
- 驗證：testbench 與 Python 逐位元比對 26 項全過；板子 `fftest` 也位元一致，DMA 2.593 ms。

### 3.2 記憶體存取次數（白板 PPA Bonus）

- 給 AI 的問題：「記憶體存取次數，不在板子與軟體邊能解決嗎？」
- AI 產出：`tb/tb_memcount.v`，在模擬時依 FSM 狀態數每個陣列的讀寫。
- 驗證：模擬的 114,098 時脈（2.28 ms）和板子量的 2,309 µs 對得上，代表計數的對象就是真正跑的電路。

### 3.3 辨識驗收掉下來時，用數據找原因

- 輸入：驗收 SQL 截圖（紅參掉到 92.7%）。
- AI 做法：給一條依「類別 × 來源 × 日期」分組的 SQL，找出是 12-06 加進去的影片畫面拉低；在本機用同樣的 5 折交叉驗證模擬三種處理方式。
- 結果：停用那一批後回到每類 96.0～100%，和模擬一致。
