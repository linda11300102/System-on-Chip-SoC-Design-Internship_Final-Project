# EGO-XZ7 中藥材辨識系統

**把中藥材放在白紙上，開發板就能說出每一塊是什麼。**

整個系統都在一塊開發板（EGO-XZ7）上執行。最慢的一步，是把照片的每個像素都算一次顏色和紋路，所以把這一步做成 FPGA 電路來加速。

[成果](#成果) ・ [運作方式](#運作方式) ・ [FSM、AoV、API](#fsmaovapi) ・ [程式說明](#程式說明) ・ [驗證](#驗證verification) ・ [技術組成](#技術組成) ・ [快速開始](#快速開始) ・ [文件導覽](#文件導覽) ・ [白板要求對照](#白板要求對照)

| 板子觸控螢幕：一張照片認出 6 種藥材 | 筆電遠端：邊放邊辨識（2.5 倍速） |
|:---:|:---:|
| <img width="430" alt="板子的觸控螢幕，同時框出玫瑰花、丹參、西洋參、黨參、紅參、月季花" src="docs/images/demo_board.jpg" /> | <img width="430" alt="筆電遠端畫面，藥材放上白紙後陸續被框出並標上名稱" src="docs/images/demo_remote.gif" /> |

完整影片與實測截圖在 [成果/](成果/)。

## 這個專案在做什麼

- **問題**：有些藥材外形很像，功用卻不同，例如玫瑰花和月季花。
- **目標**：拍一張照片，同時認出白紙上的多塊藥材，並顯示位置和信心。
- **可辨識**：紅參、黨參、西洋參、丹參、玫瑰花、月季花，另有一類「其他」（空白紙、不是藥材的東西）。
- **作法**：FPGA 負責又多又固定的計數，ARM 負責會常常調整的判斷。
- **操作**：板子觸控螢幕、板子按鈕、瀏覽器，或筆電的 MQTT dashboard。

遠端操作有兩種方式，功能相同，用途不同：

| 方式 | 訊息怎麼走 | 為什麼要做 |
|---|---|---|
| 瀏覽器 | 直接連到板子的網頁 | 最簡單：打開網址就能操作，筆電不用另外安裝程式 |
| MQTT dashboard | 先送到筆電上的轉接站（Mosquitto），再轉給板子 | 物聯網常用的方式：板子送一次訊息，多台設備可以同時收到，也看得到板子是否在線上 |

## 成果

| 項目 | 結果 | 依據 |
|---|---|---|
| 計算一張影像的特徵 | 64.1 ms → **2.593 ms**（對照組：ARM 上的 numpy） | [PPA.md](docs/PPA.md) |
| 辨識驗收 | 每一類都有**超過 95%** 的照片，信心達到 95%（最低是黨參 96.0%；1,597 張） | [驗收截圖](成果/07a_驗收SQL.png) |
| 一張照片可辨識的數量 | 最多 **8 塊** | [SPEC.md](docs/SPEC.md) |
| 硬體正確性 | FPGA 算出的特徵和軟體版**逐位元相同** | [VERIFICATION.md](docs/VERIFICATION.md) |
| FPGA 資源與功耗 | LUT 66.8%、BRAM 3 個、DSP 0 個；晶片功耗約 1.8 W（Vivado 估算） | [PPA.md](docs/PPA.md) |


## 運作方式

1. **拍照**：ARM 從 USB 攝影機取一張照片，用白紙的顏色校正光線。
2. **找藥材**：找出照片裡有幾塊藥材、各在哪裡。
3. **數特徵**：FPGA 掃過每一個像素，數出顏色、紋路、方向各有多少。這一步最花時間，所以做成電路。
4. **打分數**：ARM 用訓練好的權重替 7 個類別打分數，最高分就是答案。

下圖是把問題拆成 10 個方塊（Breakdown）後，方塊之間傳遞的資料：

![Breakdown：10 個方塊與它們之間傳遞的資料](docs/images/breakdown_plain.png)

每個方塊的輸入、輸出，以及為什麼放在 FPGA 或 ARM，見 [docs/ANALYSIS.md](docs/ANALYSIS.md)。想先看白話圖解，見 [docs/圖解說明.md](docs/圖解說明.md)。

## FSM、AoV、API

**FSM**〔有限狀態機〕：特徵電路 `flower_feat.v` 每收到一個像素，就依序走過這些狀態。

![FSM 示意圖：IDLE、A、B、H、W、L、G、G2、N 九個狀態與切換條件，每個狀態對應一行程式](docs/images/fsm.png)

**AoV**〔工作順序圖〕：一張照片從拍照到輸出要做的工作，箭頭表示哪一件要先做完。

![AoV 示意圖：13 件工作的先後關係，每塊藥材的裁切與特徵計算互相不用等，但共用一顆 FPGA](docs/images/aov.png)

**API（Resource）**：每個模組收什麼、交出什麼、怎麼呼叫，以及硬體用到的位址和中斷。

<details open>
<summary>軟體模組 API（依照一張照片的處理順序；Method 為呼叫的函式，Param 為常數與設定）</summary>

| 模組 | Input | Output | Param | Method | 演算法 |
|---|---|---|---|---|---|
| 取像<br>[hw.py](egodesk/ego/hw.py) | 裝置 `/dev/video0`、寬 640、高 480 | 最新一張 JPEG、張數 | 60 Hz 防閃爍、曝光 8.3 ms、增益 64 | `Camera.start` → `latest` → `stop` | 找開頭 `FF D8` 和結尾 `FF D9`，切出一張 |
| 校正與縮小<br>[model.py](egodesk/ego/model.py) | 照片 320×240 RGB | 校正後的照片、128×128 縮圖 | 紙色目標 200、取中央 85% | `light_fix` → `prepare` | 較亮的 60% 像素當作白紙，紅、綠、藍各乘一個倍數 |
| 分塊<br>[bbox.py](egodesk/ego/bbox.py) | 128×128 縮圖 | 每塊的框、細長度、填滿率 | 鮮豔度 40、亮度 160、最小 12 格 | `model.analyze` → `shape_info` | 鮮豔或比紙暗的點是藥材，相連的算同一塊 |
| 裁切<br>[model.py](egodesk/ego/model.py) | 校正後的照片、一塊藥材的框 | 那一塊的 128×128 圖 | 最多 8 塊 | `piece_crop` | 裁成正方形，旁邊的藥材塗成紙色 |
| 硬體存取<br>[fpga.py](egodesk/ego/fpga.py) | 128×128 圖 | 一塊藥材：236 個特徵計數；整張照片：再加上每行、每列的藥材點數 | 裝置 `/dev/flower_feat`、找藥材的門檻 | `open` → `ensure_fg` → `analyze`／`counts` | —（把紅、綠、藍合成一個數字，寫入再讀回） |
| 驅動程式<br>[flower_feat.c](driver/flower_feat/flower_feat.c) | 16,384 個像素（64 KiB） | 496 個數字：493 個計數、模式、2 個時間 | 模式 DMA／CPU、逾時 500 ms | `open` → `write` → `read`；`ioctl`：`FF_IOC_GET_INFO`、`FF_IOC_SET_MODE`、`FF_IOC_SET_FG` | —（寫暫存器、START、睡眠等中斷） |
| 特徵整理<br>[model.py](egodesk/ego/model.py) | 236 個計數、2 個形狀 | 238 個特徵 | — | `counts` → `normalize` → `part_vec` | 計數除以總數，換成比例 |
| 分類<br>[model.py](egodesk/ego/model.py) | 每塊 238 個特徵 | 每塊的名稱、信心、框 | 模型檔的 `W`、`b`、`mu`、`sd` | `Recognizer.reload` → `predict` | 多類邏輯斯迴歸，用 softmax 換成百分比 |
| 訓練<br>[model.py](egodesk/ego/model.py) | 分好類別的照片 | 模型檔 `.npz`、說明 `.json` | 重複 2,000 次、學習率 0.3、每 5 張留 1 張考試 | `build_features` → `TrainJob.run` → `save_model` | 梯度下降，動量 0.9 |
| 存檔<br>[system.py](egodesk/ego/system.py) | JPEG、辨識結果 | JPG、JSON、`results.csv` 一列、資料庫一筆 | 來源：觸控、按鈕、網頁、MQTT | `save_result` → `add_result_json` | — |
| 網頁<br>[webserver.py](egodesk/ego/webserver.py) | `GET`／`POST` `/api/...` | JSON、照片、CSV | 埠 8080、要登入、請求最大 64 KB（上傳照片除外） | `dispatch_get`、`dispatch_post` | — |
| MQTT<br>[mqtt_rpc.py](egodesk/ego/mqtt_rpc.py) | `ego-xz7/req` 的 JSON | `ego-xz7/res/<名字>` 的 JSON | 每個名字每秒最多 100 個 | `submit` → `handle` | —（交給網頁的同一套程式） |
| 信箱驅動<br>[egombox.c](driver/egombox/egombox.c) | 要送的 1～8 個字 | 收到的 8 個字、RISC-V 心跳 | 裝置 `/dev/egombox` | `open` → `poll` → `read`／`write`；`ioctl(MBOX_IOC_STATUS)` | —（等 RISC-V 的中斷） |
| RISC-V 韌體<br>[main.c](riscv/main.c) | 按鈕、ARM 送來的結果 | 拍照通知、LED、心跳 | 等 ARM 3 秒、心跳 0.5 秒 | 主迴圈，上電自動執行 | 輪詢按鈕和信箱；逾時就兩燈快閃 3 下 |

</details>

<details open>
<summary>硬體模組 API（Resource 為 ARM 看到的位址與中斷編號）</summary>

| 模組 | Input | Output | Param | Method | 演算法 | Resource |
|---|---|---|---|---|---|---|
| 特徵電路<br>[flower_feat.v](rtl/flower_feat.v) | AXI-Stream：16,384 個像素 | 493 個計數、完成中斷 | `FG_CFG`：找藥材的門檻 | 寫 `CTRL` 的 START → 送像素 → 等 DONE → 讀結果 | 顏色直方圖、LBP 紋路、梯度方向、行列投影 | `0x43C0_0000`<br>中斷 62 |
| AXI DMA<br>（Xilinx IP） | 記憶體位址、長度 | AXI-Stream、完成中斷 | 長度 65,536 bytes | 寫 `SA` → 寫 `LENGTH` → 等中斷 | —（從 DDR 搬資料） | `0x4040_0000`<br>中斷 63 |
| 信箱<br>[mailbox.v](rtl/mailbox.v) | 8 個字、門鈴 | 對方收到 8 個字、中斷 | `IRQ_EN`：允許中斷 | 寫 `TX_MSG` → 寫 `DOORBELL` → 對方讀 `RX_MSG` → 清 `RX_STATUS` | — | `0x4200_0000`<br>（RISC-V 端 `0x4201_0000`）<br>中斷 64 |
| 按鈕和 LED<br>[led_irq_ctrl.v](rtl/led_irq_ctrl.v) | 按鈕 | 2 顆 LED、按下的中斷 | `DEBOUNCE_CYCLES`：20 ms | 讀 `PENDING` → 寫 1 清除；寫 `LED` | 訊號穩定 20 ms 才算按一次 | `0x4000_0000`<br>中斷 61 |
| RISC-V<br>[rv_subsys.v](rtl/rv_subsys.v) | 8 KB 記憶體裡的韌體 | AXI4-Lite master：讀寫信箱、按鈕和 LED | — | 重置結束後自動執行 | PicoRV32 處理器 | 沒有給 ARM 的位址 |

</details>

完整內容：

| 想看 | 位置 |
|---|---|
| 狀態機與流程的設計說明 | [docs/DESIGN.md](docs/DESIGN.md) 第 3～5 節 |
| 驅動 API、暫存器、位址、中斷 | [docs/SPEC.md](docs/SPEC.md) 第 3 節 |
| 網頁和 MQTT 的 API 清單與格式 | [README_MQTT遠端操作.md](egodesk/pc/README_MQTT遠端操作.md) 第二、三章 |

## 程式說明

一張照片從取像到輸出，依序經過這些程式：

| 步驟 | 程式 | 做什麼 |
|---|---|---|
| 1. 取像 | [hw.py](egodesk/ego/hw.py) | 從 USB 攝影機取最新一張照片 |
| 2. 校正 | [model.py](egodesk/ego/model.py) 的 `light_fix`、`prepare` | 用白紙顏色校正光線，縮成 128×128 |
| 3. 分塊 | [bbox.py](egodesk/ego/bbox.py) 的 `shape_info` | 比白紙鮮豔或明顯暗的點算藥材，相鄰的歸成一塊 |
| 4. 送進硬體 | [fpga.py](egodesk/ego/fpga.py) 的 `analyze`、`counts` → [flower_feat.c](driver/flower_feat/flower_feat.c) 的 `ff_write` | Python 寫入影像；驅動程式把影像交給 DMA，睡著等中斷，再讀回結果 |
| 5. 算特徵 | [flower_feat.v](rtl/flower_feat.v) | 逐像素累加顏色、紋路、方向的計數器 |
| 6. 分類 | [model.py](egodesk/ego/model.py) 的 `Recognizer.predict` | 238 個特徵乘上權重，算出 7 類的分數 |
| 7. 輸出 | [photo.py](egodesk/apps/photo.py) 的 `recognize` | 存檔、更新螢幕和網頁、送到 MQTT；用按鈕拍照時，辨識完 LED0 熄滅 |

第 4、5 步會執行好幾次：先用整張縮圖判斷有沒有藥材，之後每一塊各執行一次。

### 每一步的示意圖

**1. 取像**：[hw.py 第 412～421 行](egodesk/ego/hw.py#L412-L421)

![取像：攝影機一直送資料過來，找到開頭 FF D8 和結尾 FF D9，就切出一張照片](docs/images/step1_capture.png)

第 1 步的 `hw.py` 除了攝影機，也負責觸控和螢幕。下圖說明整個檔案的 9 個部分：

![hw.py 示意圖：看、摸、顯示和測試模式，共 9 個部分，每個部分對應一行關鍵程式](docs/images/hw_py.png)

**2. 校正**：[model.py 第 163～169 行](egodesk/ego/model.py#L163-L169)

![校正：用白紙算出紅、綠、藍各要乘幾倍，再把整張照片調回來](docs/images/step2_light.png)

第 2 步的 `model.py` 除了校正光線，也負責第 6 步的分類，還有訓練模型。下圖說明整個檔案的主要部分：

![model.py 示意圖：上面是辨識的流程，下面是訓練的流程，訓練好的模型檔給辨識使用，每個部分對應一行關鍵程式](docs/images/model_py.png)

**3. 分塊**：[bbox.py 第 111～115 行](egodesk/ego/bbox.py#L111-L115)

![分塊：顏色鮮豔或明顯比白紙暗的點是藥材，相連的點歸成同一塊，這張照片找到 4 塊](docs/images/step3_pieces.png)

第 3 步的 `bbox.py` 除了分塊，也處理畫面裡有手、藥材顏色太淺等特殊情況，最後把框畫到螢幕上。下圖說明整個檔案的主要部分：

![bbox.py 示意圖：分塊的流程、四種特殊情況的處理、把框畫到螢幕上，每個部分對應一行關鍵程式](docs/images/bbox_py.png)

**4. 送進硬體**：[fpga.py 第 85～99 行](egodesk/ego/fpga.py#L85-L99)、[flower_feat.c 第 188～226 行](driver/flower_feat/flower_feat.c#L188-L226)

![送進硬體：把照片放進記憶體，叫 DMA 搬進 FPGA，睡著等中斷，再拿回結果](docs/images/step4_driver.png)

第 4 步先由 `fpga.py` 把照片寫進裝置檔案，它是 Python 通往硬體的橋。下圖說明整個檔案的主要部分：

![fpga.py 示意圖：在程式中的位置、準備、算照片，以及沒有硬體時的處理，每個部分對應一行關鍵程式](docs/images/fpga_py.png)

接著由 `flower_feat.c` 接手。它是 Linux 驅動程式〔讓軟體能使用硬體的程式〕，除了搬照片，也負責登記中斷、讀回結果和防止卡住。下圖說明整個檔案的主要部分：

![flower_feat.c 示意圖：裝上驅動、算照片、拿結果和保護，每個部分對應一行關鍵程式](docs/images/flower_feat_c.png)

**5. 算特徵**：[flower_feat.v 第 612 行](rtl/flower_feat.v#L612)

![算特徵：看到一個像素，就在它的顏色那一格加 1](docs/images/step5_feature.png)

第 5 步的 `flower_feat.v` 是為這個專案設計的 FPGA 電路，除了數顏色，也數紋路、方向和藥材的位置。下圖說明整個檔案的主要部分：

![flower_feat.v 示意圖：歸零、逐一數像素、完成後發出中斷，以及三個設計重點，每個部分對應一行關鍵程式](docs/images/flower_feat_v.png)

**6. 分類**：[model.py 第 914～917 行](egodesk/ego/model.py#L914-L917)

![分類：特徵乘上權重，換算成 7 類的百分比，最高的丹參就是答案](docs/images/step6_classify.png)

**分數怎麼打的**：每個類別都有一張評分表，表上的權重就是「這個特徵佔幾分」：符合的加分，不符合的扣分。同一塊藥材會對過 7 張評分表，總分最高的就是答案。評分表不是人工填的，是用自己拍的照片訓練出來的。

![打分數示意圖：用評分表替一塊藥材打分數，紅參 14 分最高](docs/images/scoring.png)

圖中的分數是示意，只用 3 個特徵說明，實際是 238 個。這一步由 ARM 執行，程式在 [model.py 第 914 行](egodesk/ego/model.py#L914)。

評分表是照片「教」出來的：先猜一次，再對答案，照差距調一點點，重複 2,000 次。下圖用一張紅參的照片當例子：

![評分表怎麼來的示意圖：準備照片，重複猜一次、對答案、調一點點，完成後考試並存成模型檔，每個部分對應一行關鍵程式](docs/images/score_table.png)

**信心度怎麼來的**：信心度就是畫面上的「信心」，表示系統對這個答案有多少把握。它由三個部分組成：

| 組成 | 說明 | 在哪裡算 |
|---|---|---|
| 特徵 | 用 238 個數字描述一塊藥材的顏色、紋路、方向和形狀 | FPGA 算 236 個，ARM 算 2 個 |
| 權重 | 每個特徵對每個類別佔幾分，用自己拍的照片訓練出來 | 訓練時算好，存在模型檔 |
| 換算 | 特徵乘上權重再加總，得到 7 個類別的分數；再用 softmax 換算成百分比，加起來是 100% | ARM，[model.py 第 914 行](egodesk/ego/model.py#L914) |

7 個百分比中最高的，就是辨識結果和它的信心度。舉例（示意數字）：紅參 97%、玫瑰花 2%、其餘合計 1%，畫面就顯示「紅參 97%」。

下圖用同一組示意數字，說明分數怎麼換成信心度：

![信心度怎麼來的示意圖：特徵乘上權重得到 7 個分數，換成百分比，最高的紅參 97% 就是信心度，每個部分對應一行關鍵程式](docs/images/confidence.png)

信心度是系統自己的把握，不保證一定正確；實際的準確度，以沒看過的照片測試的結果為準，見[成果](#成果)。

**7. 輸出**：[photo.py 第 49～59 行](egodesk/apps/photo.py#L49-L59)

![輸出：拿到結果後更新觸控螢幕、存檔、送到 MQTT、通知 RISC-V 熄滅 LED0](docs/images/step7_output.png)

第 7 步的 `photo.py` 除了輸出，也負責整個「拍照辨識」的畫面。下圖說明整個檔案的主要部分：

![photo.py 示意圖：看畫面、辨識、輸出、顯示，以及三個設計重點，每個部分對應一行關鍵程式](docs/images/photo_py.png)

三個設計原則：

- **固定的放硬體，會變的放軟體**：重新訓練模型或調整門檻，都不用重做 FPGA 電路。
- **硬體和軟體可以互相核對**：[feat.py](egodesk/ego/feat.py) 用相同的整數規則算一次，結果必須逐位元相同。
- **網頁和 MQTT 共用一套處理程式**：功能和安全檢查只寫一次。

關鍵程式片段、訓練方式、資料存放位置，以及「想改功能時改哪裡」，見 [docs/CODE.md](docs/CODE.md)。

## 驗證（Verification）

每一項都先訂好規格，再用模擬、自動測試或板子量測。

| 名詞 | 說明 |
|---|---|
| Python 版 | 用 Python 寫的同一套算法，當作標準答案 |
| 空拍 | 這一拍沒有送資料，用來測試電路會不會正確等待 |
| 交叉驗證 | 每張照片都由沒看過它的模型來判斷 |

### 規格對照

| 規格 | 驗證方法 | 量測值 | 結果 |
|---|---|---|---|
| 特徵算得正確 | 模擬 6 張影像，和 Python 版比對 | 每張 236 個特徵，0 個不同 | PASS |
| 計算速度 | 板子 `fftest`，用 DMA 送照片 | 2.593 ms（ARM 上的 Python 版 64.1 ms） | PASS |
| 時脈 50 MHz | Vivado 佈局繞線後的時序 | WNS +3.640 ns、WHS +0.027 ns | PASS |
| 晶片放得下 | Vivado 資源報告 | LUT 66.8%、BRAM 3 個、DSP 0 個 | PASS |
| 驅動程式 | 板子 `fftest`，比對 CPU 和 DMA 兩種送法 | 493 個數字，0 個不同 | PASS |
| 按鈕中斷 | 板子 `ledirqtest`，按 N 次 | 收到 N 次中斷 | PASS |
| ARM 和 RISC-V 溝通 | 板子按 BTNC；另外讓 ARM 不回應 | RISC-V 通知 ARM 拍照；ARM 3 秒沒回應，兩燈快閃 | PASS |
| 辨識準確 | 板子上做 5 折交叉驗證，1,597 張照片 | 每一類信心達 95% 的照片佔 96.0～100% | PASS |
| 沒看過的拍攝 | 整次拍攝都沒拿來訓練的 725 張，在電腦上模擬 | 判對 99.7% | PASS |
| 一張最多 8 塊 | 板子，6 種藥材混放 8 塊 | 8 塊全對 | PASS |
| 網頁和 MQTT 安全 | 自動攻擊測試 | 網頁 107 項、MQTT 132 項全部擋下 | PASS |
| 功耗 | Vivado 估算 | 約 1.8 W | 沒有實際量測 |
| 手拿著藥材 | 手掌上的新照片 | 信心達 95% 的只有 55～84% | 未達標，只支援放在白紙上 |

### 電路模擬

`sh tb/run_tests.sh` 依序執行下列測試，自動比對並列出 PASS／FAIL：

| 測試（`tb/`） | 對象 | 測試內容 | 檢查數 | 結果 |
|---|---|---|---|---|
| `tb_led_irq_ctrl.v` | 按鈕和 LED 電路 | 暫存器讀寫、按鈕抖動、中斷的遮罩和清除、次數歸零 | 12 | PASS |
| `tb_flower_feat.v` | 特徵電路 | 6 張影像、隨機插入 30% 空拍、兩個入口結果相同、改門檻、算到一半重新開始 | 26 | PASS |
| `tb_memcount.v` | 特徵電路 | 計算每張影像讀寫記憶體的次數 | 6 張影像 | 每個像素只從 DDR 讀 1 次 |
| `tb_rv_system.v` | RISC-V、信箱、按鈕和 LED 電路 | 按鈕通知、收到結果熄燈、ARM 沒回應、交出和取回 LED | 28 | PASS |

另外兩支可以單獨執行：

- `python3 tb/check_python.py`：電路模擬的特徵和 Python 版逐一比對，6 張影像全部相同。
- `python3 tb/mutation_test.py`：**突變測試**〔故意把電路改錯，看測試抓不抓得到〕。植入 12 種錯誤，全部抓到，表示測試有效。

軟體的自動測試有 151 項，全部通過。完整的期待值、量測值和截圖，見 [docs/VERIFICATION.md](docs/VERIFICATION.md)。

## 技術組成

| 層 | 內容 | 程式位置 |
|---|---|---|
| FPGA 電路（Verilog） | `flower_feat` 特徵加速器、`mailbox` 處理器溝通、`led_irq_ctrl` 按鈕與 LED，搭配 Xilinx AXI DMA | [rtl/](rtl/)、[vivado/](vivado/) |
| FPGA 內的處理器 | PicoRV32（RISC-V）：處理按鈕與燈號；按下後 ARM 沒回應，會用燈號示警 | [riscv/](riscv/) |
| Linux | U-Boot 2026.01、kernel 6.18、Ubuntu 26.04 | [linux/](linux/) |
| Linux 驅動（C） | `flower_feat.ko`（DMA、中斷）、`egombox.ko`、`ledirq.ko` | [driver/](driver/) |
| 應用程式（Python） | EgoDesk：辨識、訓練、資料管理、觸控介面、網頁、MQTT | [egodesk/](egodesk/) |
| 測試 | Verilog testbench、與 Python 版逐位元比對、軟體與攻擊測試 | [tb/](tb/)、[egodesk/tests/](egodesk/tests/) |

<details>
<summary>Vivado Block Design（點開看圖）</summary>

![Vivado Block Design](成果/03a_BlockDesign.png)

</details>

架構圖、模組介面、狀態機見 [docs/DESIGN.md](docs/DESIGN.md)。

## 快速開始

不用編譯，用現成檔案就能在板子上執行。

1. 到 [Releases](../../releases) 下載最新版的所有 zip。
2. 準備 EGO-XZ7、microSD 卡、USB 隨身碟（8 GB 以上，**會被清空**）、USB 攝影機、3.5 吋觸控螢幕、網路線。
3. 照 [docs/INSTALL.md](docs/INSTALL.md) 安裝。
4. 開機後用觸控螢幕操作，或在瀏覽器打開 `http://192.168.10.2:8080`（要先設定密碼，步驟在安裝說明）。

想自己編譯或執行測試，見 [docs/BUILD.md](docs/BUILD.md)。

## 文件導覽

| 我想… | 看這裡 |
|---|---|
| 看實際操作的影片和截圖 | [成果/](成果/) |
| 用圖理解原理 | [docs/圖解說明.md](docs/圖解說明.md) |
| 知道問題怎麼拆、為什麼這樣分工 | [docs/ANALYSIS.md](docs/ANALYSIS.md) |
| 看架構、模組介面、狀態機 | [docs/DESIGN.md](docs/DESIGN.md) |
| 讀懂程式、想修改功能 | [docs/CODE.md](docs/CODE.md) |
| 查規格、位址、暫存器、訊息格式 | [docs/SPEC.md](docs/SPEC.md) |
| 看期待與量測的對照 | [docs/VERIFICATION.md](docs/VERIFICATION.md) |
| 看效能、面積、功耗 | [docs/PPA.md](docs/PPA.md) |
| 看準確度怎麼一版一版改進 | [docs/辨識準確度.md](docs/辨識準確度.md) |
| 安裝到板子 | [docs/INSTALL.md](docs/INSTALL.md) |
| 編譯、執行測試 | [docs/BUILD.md](docs/BUILD.md)、[測試紀錄](egodesk/tests/TEST_REPORT.md) |
| 了解結合了哪三門課 | [docs/課程背景.md](docs/課程背景.md) |

## 白板要求對照

| 要求 | 內容 | 證據 |
|---|---|---|
| 作業的 GitHub | [HW2](https://github.com/linda11300102/System-on-Chip-SoC-Design-Internship_Hw2)、[HW3](https://github.com/linda11300102/System-on-Chip-SoC-Design-Internship_Hw3)、[HW4](https://github.com/linda11300102/System-on-Chip-SoC-Design-Internship_Hw4) | |
| ① AXI wrapper：Slave | [flower_feat.v](rtl/flower_feat.v)（AXI4-Lite＋AXI-Stream）、[mailbox.v](rtl/mailbox.v)、[led_irq_ctrl.v](rtl/led_irq_ctrl.v) | [位址表](成果/03b_AddressEditor.png) |
| ① AXI wrapper：Master | [rv_subsys.v](rtl/rv_subsys.v)（PicoRV32 經 AXI4-Lite 控制 LED 與 mailbox） | [RISC-V 心跳](成果/04b_mboxtest.png) |
| ② RTL modules | [rtl/](rtl/)、[Block Design Tcl](vivado/design_1_bd.tcl) | [Block Design](成果/03a_BlockDesign.png)、[模擬全過](成果/03f_testbench全過.png) |
| ③ Driver（Linux） | [driver/](driver/)：三個驅動與測試程式 | [開機](成果/02a_開機.png)、[載入與卸載](成果/02c_驅動載入卸載.png)、[CPU 與 DMA 比較](成果/04a_fftest.png)、[按鈕中斷](成果/04c_ledirqtest.png) |
| ④ Bonus：PPA | [docs/PPA.md](docs/PPA.md) | [面積](成果/03c_Utilization.png)、[時序](成果/03d_Timing.png)、[功耗](成果/03e_Power.png) |
| ⑤ Specifications | [docs/SPEC.md](docs/SPEC.md) | |
| ⑤ Analysis（Breakdown） | [docs/ANALYSIS.md](docs/ANALYSIS.md) | |
| ⑤ Design | [docs/DESIGN.md](docs/DESIGN.md) | [FSM、AoV、API](#fsmaovapi) |
| ⑤ Verification | [驗證](#驗證verification)、[docs/VERIFICATION.md](docs/VERIFICATION.md) | [驗收 SQL](成果/07a_驗收SQL.png)、[模型](成果/07b_模型.png) |
| ⑤ Code | [rtl/](rtl/)、[driver/](driver/)、[riscv/](riscv/)、[vivado/](vivado/)、[egodesk/](egodesk/) | [程式導覽](docs/CODE.md) |

## 限制

- 只辨識**白紙上**的藥材；整塊要放在畫面的紅框裡，彼此留空隙，碰在一起會算成一塊。
- 黨參和西洋參外形相近，是信心最低的兩類。
- 遇到沒學過的東西，仍會歸到 7 類之一。
- 網頁和 MQTT 沒有加密，只適合在自己的區域網路使用。

## 團隊

我、Claude（AI）、我家那隻。程式由 Claude 依組員訂的規格與驗收標準撰寫，再用模擬、自動測試和板子實測驗證，流程見 [分工.md](分工.md)。

## 授權

本專案的程式與文件採 MIT（[LICENSE](LICENSE)），Linux 驅動採 GPL-2.0。第三方元件見 [NOTICE.md](NOTICE.md)。
