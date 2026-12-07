# 成果

實機照片、Vivado 與模擬截圖、展示影片（影片無聲，說明在畫面字幕）。

| 檔案 | 內容 |
|---|---|
| `精華.mp4` | 約 1 分鐘精華版（README 首頁播放） |
| `01_板子與接線.jpg` | 照片：板子、攝影機、螢幕、接線（README 首頁直接顯示） |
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
| `04d_按鈕拍照.mp4` | 按 BTNC → RISC-V → mailbox → ARM 拍照辨識 → LED1 閃類別次數 |
| `05a_觸控螢幕拍照辨識_1.mp4` | 觸控螢幕拍照辨識，影片 1（2 分 05 秒，無音軌） |
| `05b_觸控螢幕拍照辨識_2.mp4` | 觸控螢幕拍照辨識，影片 2（1 分 52 秒，無音軌） |
| `05c_觸控螢幕拍照辨識_3.mp4` | 觸控螢幕拍照辨識，影片 3（42 秒，無音軌） |
| `05d_觸控螢幕影片辨識.mp4` | 板子觸控螢幕：影片辨識（1 分 16 秒，無音軌） |
| `06a_遠端拍照辨識.mp4` | 筆電 MQTT dashboard：遠端拍照辨識 |
| `06b_遠端影片辨識.mp4` | 筆電 MQTT dashboard：影片辨識，結果自動存進辨識紀錄 |
| `07_訓練與驗收.mp4` | 訓練、重新診斷、驗收 SQL |

影片用 GitHub Desktop 推上來，每個檔案小於 50 MiB（git 的警告門檻）；`精華.mp4` 小於 10 MB；照片建議 2 MB 以內。
