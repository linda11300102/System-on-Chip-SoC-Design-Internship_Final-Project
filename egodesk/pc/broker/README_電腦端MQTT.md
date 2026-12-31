# 電腦端：Mosquitto ＋ 遠端監看網頁

1. 下載安裝 Mosquitto（Windows 64 位元）：https://mosquitto.org/download/
   安裝到預設的 `C:\Program Files\mosquitto`。
2. 用「系統管理員」開命令提示字元：
   ```
   cd "C:\Program Files\mosquitto"
   mosquitto_passwd -c ego_passwd ego
   ```
   輸入兩次密碼（板子和網頁都用這組帳號密碼）。
3. 把 `mosquitto_ego.conf` 複製到 `C:\Program Files\mosquitto\`，先用前景模式試跑：
   ```
   mosquitto -c mosquitto_ego.conf -v
   ```
   看到 `Opening ipv4 listen socket on port 1883` 和 `port 9001` 就成功。
4. 防火牆開放 1883 埠，讓板子連進來（系統管理員）：
   ```
   netsh advfirewall firewall add rule name="Mosquitto 1883" dir=in action=allow protocol=TCP localport=1883
   ```
5. 查電腦 IP：`ipconfig`（筆電直接接板子時，照 [INSTALL.md](../../../docs/INSTALL.md) 設成 192.168.10.1），填到板子 EgoDesk 的 config.json：
   `"mqtt": {"host": "192.168.10.1", "port": 1883, "user": "ego", "password": "你的密碼"}`
6. 直接雙擊上一層資料夾的 `dashboard.html` 用瀏覽器打開，填 `ws://localhost:9001`、帳號、密碼，按「連線」。

登入後的畫面和功能與板子網頁相同：即時、辨識紀錄、資料管理、訓練照片、模型、影片、回收桶、系統。每一頁的說明見 [README_MQTT遠端操作.md](../README_MQTT遠端操作.md)。
（網頁要直接用檔案打開或從 localhost 開；放在外部網站上，瀏覽器會擋住連到本機的連線。）

## 讓 broker 開機自動執行（只要做一次，建議）

安裝程式註冊了 Windows 服務 `mosquitto`（開機自動啟動），但它用的是預設的 `mosquitto.conf`（只收本機、沒有 9001）。改成用我們的設定（系統管理員 PowerShell）：
```
cd "C:\Program Files\mosquitto"
Copy-Item mosquitto.conf mosquitto.conf.orig
Copy-Item mosquitto_ego.conf mosquitto.conf -Force
icacls ego_passwd /grant SYSTEM:R
Add-Content mosquitto.conf "log_dest file C:\ego_pl\mosquitto.log"
Restart-Service mosquitto
netstat -an | findstr LISTENING | findstr "1883 9001"
```
- `icacls` 那行一定要做：`mosquitto_passwd` 建的密碼檔只有建立者能讀，服務用 SYSTEM 身分執行會出現 `Unable to open pwfile` 並直接結束。
- 服務的 log 寫在 `C:\ego_pl\mosquitto.log`；檔案權限被鎖住時，先 `takeown /f C:\ego_pl\mosquitto.log` 再 `icacls C:\ego_pl\mosquitto.log /grant "${env:USERNAME}:R"`。
- 之後要用前景模式看即時 log：先 `Stop-Service mosquitto`，再 `.\mosquitto -c mosquitto_ego.conf -v`，用完 `Start-Service mosquitto`。
- 防火牆也可用：`New-NetFirewallRule -DisplayName Mosquitto1883 -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow`
