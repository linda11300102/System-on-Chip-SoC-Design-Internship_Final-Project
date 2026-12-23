# 成果

實機照片、Vivado 與模擬截圖、展示影片（影片無聲）。影片檔案較大，網頁不能播放時請按下載。

## 依展示順序

| 段 | 內容 | 白板項目 |
|---|---|---|
| [01](01_板子與接線.jpg) <img width="420" alt="5DBB5761-0CA3-4123-B034-0A6074B13AE1" src="https://github.com/user-attachments/assets/bee044b6-024a-48d9-8809-6dbb1e217fac" />| 照片：板子、攝影機、螢幕、接線 | 題目 |
| 02 點連結| **Linux 開機與驅動（上板）**<br>截圖：[開機](02a_開機.png)（U-Boot 2026.01 → kernel 6.18 → Ubuntu 登入）、[網路](02b_網路.png)（ifconfig、ping）、[驅動載入與卸載](02c_驅動載入卸載.png)（insmod → lsmod → /dev → 執行 → rmmod → 執行失敗） | ③ Driver |
| [03a](03a_BlockDesign.png) <img width="420" alt="03a_BlockDesign" src="03a_BlockDesign.png" /> | Vivado Block Design：PS、AXI SmartConnect、flower_feat、AXI DMA、mailbox、led_irq_ctrl、RISC-V | ①②⑤ 架構 |
| [03b](03b_AddressEditor.png) <img width="420" alt="03b_AddressEditor" src="03b_AddressEditor.png" /> | 位址表：ARM 與 RISC-V 兩邊看到的位址；DMA 經 HP0 讀 DDR | ① ⑤ 介面 |
| [03c](03c_Utilization.png) <img width="420" alt="03c_Utilization" src="03c_Utilization.png" /> | 資源用量：LUT 35,559（66.84%）、FF 11,165、BRAM 3、DSP 0 | ④ Area |
| [03d](03d_Timing.png) <img width="420" alt="03d_Timing" src="03d_Timing.png" /> | 時序：WNS 3.640 ns、WHS 0.027 ns，全部通過（50 MHz） | ④ Performance |
| [03e](03e_Power.png) <img width="420" alt="03e_Power" src="03e_Power.png" /> | 功耗：1.779 W，PS7 1.525 W、PL 約 0.107 W | ④ Power |
| [03e3](03e3_Power_各模組.png) <img width="420" alt="03e3_Power_各模組" src="03e3_Power_各模組.png" /> | 各模組功耗：flower_feat 0.087 W、rv_subsys 0.004 W、axi_dma 0.004 W | ④ Power |
| [03f](03f_testbench全過.png) <img width="420" alt="03f_testbench全過" src="03f_testbench全過.png" /> | `sh tb/run_tests.sh` 全部通過：led_irq_ctrl、flower_feat 26/26、記憶體存取次數、RISC-V | ⑤ Verification |
| [03g](03g_DesignRuns.png) <img width="420" alt="03g_DesignRuns" src="03g_DesignRuns.png" /> | impl_1 總覽：WNS 3.640、功耗 1.779 W、LUT、FF、BRAM、Failed Routes 0 | ④ PPA |
| 04 點連結| **AXI 與驅動實測（上板）**<br>截圖：[fftest](04a_fftest.png)（CPU vs DMA）、[mboxtest](04b_mboxtest.png)（RISC-V 心跳）、[ledirqtest](04c_ledirqtest.png)（按鈕中斷計數） | ①③ |
| 05 影片太大了，請下載| **板子觸控螢幕**<br>拍照辨識：[影片 1](05a_觸控螢幕拍照辨識_1.mp4)（2 分 05 秒）、[影片 2](05b_觸控螢幕拍照辨識_2.mp4)（1 分 52 秒）、[影片 3](05c_觸控螢幕拍照辨識_3.mp4)（42 秒）<br>影片辨識：[影片](05d_觸控螢幕影片辨識.mp4)（1 分 16 秒） | 功能 |
| 06 自行下載 | **筆電遠端（MQTT dashboard，與網頁畫面相同）**<br>拍照辨識：[影片](06a_遠端拍照辨識.mp4)<br>影片辨識：[影片](06b_遠端影片辨識.mp4)（結果自動存進辨識紀錄） | 功能、介面 |
| [07a](07a_驗收SQL.png) <img width="420" alt="07a_驗收SQL" src="07a_驗收SQL.png" /> | **驗收 SQL**（網頁「資料管理 → SQL 查詢」）：7 類「信心≥95%的比例」全部 ≥ 95%（最低黨參 96.0%、西洋參 96.5%）；信心來自重新診斷（5 折交叉驗證） | ⑤ 驗證 |
| [07b](07b_模型.png) <img width="420" alt="07b_模型" src="07b_模型.png" /> | **模型**：辨識使用第 36 代 `model_20261207_014427`（訓練 100.0%、驗證 99.3%、1,597 張照片） | ⑤ 驗證 |
| 08 點連結| 文件：[docs/PPA.md](../docs/PPA.md)（效能、面積、功耗、時序、記憶體存取次數）、[docs/VERIFICATION.md](../docs/VERIFICATION.md)（期待 vs 量測） | ④⑤ |

## 檔案清單

| 檔案 | 內容 |
|---|---|
| `01_板子與接線.jpg` | 照片：板子、攝影機、螢幕、接線 |
| `02a_開機.png` | PuTTY 開機畫面：U-Boot 2026.01 → kernel 6.18.0-ego → Ubuntu 26.04 登入 |
| `02b_網路.png` | `ifconfig end0`（192.168.10.2/24）、`ping` 筆電 0% loss |
| `02c_驅動載入卸載.png` | `demo_driver.sh ledirq`：insmod → lsmod → /dev/ledirq → 執行成功 → rmmod → 執行失敗 |
| `03a_BlockDesign.png` | Vivado Block Design 全圖 |
| `03b_AddressEditor.png` | 位址表：ARM 與 RISC-V 兩邊看到的位址、DMA 經 HP0 讀 DDR |
| `03c_Utilization.png` | 資源用量（Implemented）：LUT 35,559（66.84%）、FF 11,165、BRAM 3 |
| `03d_Timing.png` | 時序：WNS 3.640 ns、WHS 0.027 ns，全部通過 |
| `03e_Power.png` | 功耗（實作時存下的報告）：1.779 W |
| `03e2_Power_GUI重新估算.png` | 功耗（GUI 重新估算）：1.781 W |
| `03e3_Power_各模組.png` | 各模組功耗：flower_feat 0.087 W、PS7 1.525 W |
| `03f_testbench全過.png` | `sh tb/run_tests.sh` 全部通過 |
| `03g_DesignRuns.png` | impl_1 總覽：WNS、功耗、LUT、FF、BRAM、DSP、Failed Routes 0 |
| `04a_fftest.png` | 上板 `fftest`：CPU vs DMA 時間、逐位元比對 |
| `04b_mboxtest.png` | 上板 `mboxtest status`：RISC-V 心跳 |
| `04c_ledirqtest.png` | 上板 `ledirqtest`：按 BTNC，press N = hw count N |
| `05a_觸控螢幕拍照辨識_1.mp4` | 觸控螢幕拍照辨識，影片 1（2 分 05 秒，無音軌） |
| `05b_觸控螢幕拍照辨識_2.mp4` | 觸控螢幕拍照辨識，影片 2（1 分 52 秒，無音軌） |
| `05c_觸控螢幕拍照辨識_3.mp4` | 觸控螢幕拍照辨識，影片 3（42 秒，無音軌） |
| `05d_觸控螢幕影片辨識.mp4` | 板子觸控螢幕：影片辨識（1 分 16 秒，無音軌） |
| `06a_遠端拍照辨識.mp4` | 筆電 MQTT dashboard：遠端拍照辨識 |
| `06b_遠端影片辨識.mp4` | 筆電 MQTT dashboard：影片辨識，結果自動存進辨識紀錄 |
| `07a_驗收SQL.png` | 驗收 SQL：每類「信心≥95%的比例」≥ 95% |
| `07b_模型.png` | 模型頁：使用中第 36 代 model_20261207_014427 |
