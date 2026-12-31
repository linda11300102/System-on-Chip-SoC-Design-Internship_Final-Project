# 安裝到板子（用 Release 的現成檔案，不用編譯）

到 [Releases](../../../releases) 下載最新版本的所有 zip。

## 需要的東西

- EGO-XZ7 板子
- microSD 卡（FAT32）
- USB 隨身碟 ≥ 8 GB（會被清空，用來裝 Ubuntu）
- Logitech C310 USB 攝影機
- Waveshare 3.5" RPi LCD (A)（480×320，SPI＋ADS7846 觸控）
- 網路線（板子直接接筆電）
- 筆電：Windows、Python 3.8+（Vitis 內附的也可以）、PuTTY

## 第 0 步：準備 Ubuntu 套件（筆電，要能上網）
1. 把 `sd_step0.zip` 解壓縮到 SD 卡根目錄。
2. 在 SD 卡根目錄執行：
   ```
   chcp 65001
   $env:PYTHONUTF8="1"
   python get_ubuntu.py
   ```
   它會下載 Ubuntu 26.04 armhf 基本系統和所有需要的 .deb 到 `ubuntu\`。中途斷線就再跑一次，已下載的會跳過。

## 第 1 步：開機檔＋安裝 Ubuntu（會清空 USB 隨身碟）
1. 把 `sd_step1.zip` 解壓縮到 SD 卡根目錄，和第 0 步的檔案放在一起。
2. SD 卡插板子 J15，**SW8 第 3、4 位撥 1、其他 0**（SD 開機），插上 USB 隨身碟。
3. PuTTY（Serial、115200）連好後上電。看到 `>>> INSTALL.TXT found: starting the Ubuntu installer` 就會自動安裝。
4. 完成後重新上電，就會開進 Ubuntu，帳號 `ego`／`ego`（root／root）。**第一次登入請用 `passwd` 和 `sudo passwd root` 改掉兩個密碼。**

## 第 2 步：驅動＋EgoDesk
1. 把 `sd_step2.zip` 解壓縮到 SD 卡根目錄（會有 `drivers\` 和 `egodesk\`）。
2. 板子登入後執行：
   ```
   sudo sh /boot/sd/egodesk/install.sh
   ```
   它會安裝中文字型、MQTT 等套件，以及驅動和 EgoDesk，並設定開機自動啟動。
3. **設定密碼**：編輯 `/home/ego/herb/config.json` 的 `"mqtt"`（和 `"web"`）帳號密碼，再 `sudo systemctl restart egodesk`。沒設密碼時網頁只開在板子自己（127.0.0.1），網路上連不到。
4. 檢查：
   ```
   sudo /opt/ego/drivers/fftest              # CPU vs DMA 時間、逐位元比對（裝置檔只有 root 能開）
   sudo /opt/ego/drivers/mboxtest status     # RISC-V 心跳；owns LEDs 平常是 RISC-V
   sudo sh /opt/ego/drivers/demo_driver.sh ledirq   # insmod → lsmod → ./abc → rmmod → ./abc 失敗
   ```

## 第 3 步：訓練照片與模型（可選）
兩個 zip 都在板子的 `/home/ego/herb/training/` 裡解壓縮：
- **`herb_dataset_650.zip`**（7 類共 650 張，解開是 `dataset/<類別>/`）：解壓縮後到網頁「模型 → 訓練新模型」。
- **`model_v3.7.zip`**（解開是 `models/model_….npz/.json`）：用這 650 張訓練好的第 7 版特徵模型（README「成果」的驗收數字，是後來用 1,597 張照片訓練的模型，沒有放在 Release）。解壓縮後到網頁「模型」點它，按「辨識改用這一代」，就能直接辨識。這個模型是在電腦上用和 PL 逐位元相同的 numpy 版特徵訓練的，所以模型詳細頁的「特徵」會寫 ARM（辨識時仍用 FPGA）。
- 例如：
  ```
  scp herb_dataset_650.zip model_v3.7.zip ego@192.168.10.2:~/
  ssh ego@192.168.10.2 "cd ~/herb/training && unzip -o ~/herb_dataset_650.zip && unzip -o ~/model_v3.7.zip"
  ```

## 第 4 步：網路、網頁、MQTT
- **網路**：板子固定 IP `192.168.10.2/24`，筆電設成 `192.168.10.1`（直連）。
- **網頁**：`http://192.168.10.2:8080`，帳號密碼和 MQTT 帳號相同，設定在板子的 `/home/ego/herb/config.json`（沒設密碼時網路上連不到）。
- **MQTT 遠端操作**：筆電裝 Mosquitto，照 [egodesk/pc/broker/README_電腦端MQTT.md](../egodesk/pc/broker/README_電腦端MQTT.md) 設定，再雙擊 `egodesk/pc/dashboard.html`。完整指令見 [egodesk/pc/README_MQTT遠端操作.md](../egodesk/pc/README_MQTT遠端操作.md)。
- **辨識範圍**：辨識只看畫面中央的正方形，觸控螢幕和網頁的即時畫面上畫成紅框，藥材要整個放在紅框裡。
- **板子時間**：板子沒有電池時鐘，網頁發現時間不對時，上方會出現「用這台電腦的時間校正」。

想自己編譯，見 [BUILD.md](BUILD.md)。
