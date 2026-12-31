# EGO-XZ7：用 MQTT 遠端操作板子（EgoDesk v3.7.30）

板子上能做的事（觸控螢幕和板子網頁 `http://192.168.10.2:8080` 能做的），現在全部也能透過 MQTT 做，有兩種方式：

1. **筆電的 `dashboard.html`**：畫面和板子網頁一樣，但所有操作、照片、下載、影片都經過 MQTT，不用連板子的 8080。
2. **任何 MQTT 工具**（例如 MQTT Explorer、`mosquitto_pub`）：照下面的格式送 JSON 指令。

兩種方式和板子網頁用的是**同一套程式**，檢查與結果完全一樣，所以不會出現「網頁說一套、MQTT 說另一套」。

---

## 一、筆電 dashboard

1. 筆電的 Mosquitto 服務要在跑（設定見 [README_電腦端MQTT.md](broker/README_電腦端MQTT.md)，port 1883 給板子、9001 給網頁）。
2. 用 Chrome 或 Edge 開 `egodesk\pc\dashboard.html`（直接點兩下）。
   - 這個網頁用的是同一個資料夾裡的 `web\app.js`，所以 **pc 資料夾要和 web 資料夾放在同一個 egodesk 資料夾裡**。
3. 登入畫面：
   - 位址填 `ws://localhost:9001`（Mosquitto 在別台電腦就換成那台的 IP）。
   - 帳號、密碼填板子 `config.json` 裡的 MQTT 帳密。
4. 登入後的功能和板子網頁一樣：

| 頁面 | 可以做的事 |
|---|---|
| 即時 | 遠端拍照、開始/停止影片辨識、**開始/停止錄影**、最新照片與結果、系統狀態 |
| 辨識紀錄 | 查詢、篩選、看單筆、下載照片／JSON、匯出 CSV、移到回收桶、加入訓練照片 |
| 資料管理・SQL | 時間軸、模型世代、問題資料（重新診斷、標對了保留）、唯讀 SQL、對查到的照片直接停用／改標／回收 |
| 訓練照片 | 依類別／使用中／已停用／批次瀏覽，停用、啟用、改標類別、移到回收桶；**上傳筆電的照片、從 SD 卡匯入、打包下載（zip）** |
| 訓練照片 › 遠端拍訓練照片 | **和觸控螢幕的「訓練資料」一樣**：即時預覽（含目前模型的判斷）、選類別、拍 1 張／連拍 10 張／錄影 10 秒擷取（可中途停止）、即時學習開關、復原上一批 |
| 模型 | **訓練新模型／接著訓練／停止（含進度）**、換模型、停用、回收 |
| 影片 | 一格一格播放（MQTT 不能串流）、看單格、下載、回收 |
| 回收桶 | 還原、永久刪除 |
| 系統 | 溫度／記憶體／RISC-V 心跳曲線、驅動、儲存空間、**重新啟動 EgoDesk／重新開機／關機（會再問一次）** |

右上角的燈號：

- 「同步中」：板子一有變動（不管是觸控、網頁、MQTT，或直接在板子上改檔案），畫面 1～2 秒內自動更新。
- 「板子：線上／離線」：板子有沒有連上 MQTT。
- 「訓練中 xx%」：板子正在訓練，點一下到模型頁。

如果出現紅色的「板子是 vX、這個網頁是 vY」，表示筆電和板子上的 egodesk 版本不同。請放同一版。

---

## 二、MQTT 主題

| 主題 | 方向 | 內容 |
|---|---|---|
| `ego-xz7/req` | 你 → 板子 | JSON 請求（下面說明） |
| `ego-xz7/res/<你取的名字>` | 板子 → 你 | 對應的 JSON 回答 |
| `ego-xz7/event` | 板子 → 大家 | 狀態有變就送（retained）：`rev`、`counts`、`active_model`、`job`（診斷）、`train`（訓練進度） |
| `ego-xz7/cmd` | 你 → 板子 | 純文字快速指令：`capture`、`video_start`、`video_stop`、`record_start`、`record_stop` |
| `ego-xz7/result`、`image`、`status`、`online` | 板子 → 大家 | 和以前一樣：辨識結果、畫框照片、系統狀態、上線狀態 |

### 請求格式

```json
{"id": "1", "reply": "linda", "method": "GET", "path": "/api/state"}
{"id": "2", "reply": "linda", "method": "POST", "path": "/api/cmd", "body": {"cmd": "capture"}}
```

- `id`：你自己取，64 字以內，回答會帶同一個 id。
- `reply`：回答會送到 `ego-xz7/res/<reply>`。只能用英文、數字、`-`、`_`，最多 40 字。格式不對的請求不會有回答。
- `method`：`GET`（查詢）或 `POST`（改東西）。
- `path`：只能是 `/api/...` 或 `/files/...`（和板子網頁的網址一樣）。

### 回答格式

```json
{"id": "1", "status": 200, "type": "application/json", "data": {...}}
```

- 成功：`status` 是 200。
- 錯誤：`status` 是 400 以上，原因在 `data.error`，例如 `{"error": "電源動作要再確認一次（confirm 要和 action 相同）"}`。
- 照片：放在 `b64`（base64）。CSV 和文字放在 `text`。下載檔名放在 `name`。

---

## 三、指令一覽

### 查詢（GET）

| path | 內容 |
|---|---|
| `/api/state` | 各種數量、目前使用的模型 |
| `/api/overview` | 首頁資料：最新結果、今天統計、最近 20 筆 |
| `/api/results?limit=20&offset=0&label=紅參&from=2026-11-23&to=2026-11-23&min_conf=70` | 辨識紀錄（不含回收桶） |
| `/api/result/<id>` | 單筆詳細 |
| `/api/folders` | 每一類的使用中／已停用／回收數量與批次 |
| `/api/dataset/紅參?state=active`（或 `disabled`） | 那個資料夾的照片 |
| `/api/batch/<批次>` | 一批照片 |
| `/api/timeline`、`/api/generations` | 時間軸、模型世代 |
| `/api/models`、`/api/model/<名稱>` | 模型列表、單一模型詳細 |
| `/api/train` | 訓練設定與進度、各類照片數 |
| `/api/videos`、`/api/video/<名稱>`、`/api/video/<名稱>/frame/<格>` | 影片列表、詳細、單格照片 |
| `/api/trash` | 回收桶 |
| `/api/actions` | 操作紀錄（誰在什麼時候改了什麼） |
| `/api/system`、`/api/storage`、`/api/status/history?hours=24` | 系統、儲存空間、歷史曲線 |
| `/api/sql?q=SELECT%20...` | 唯讀 SQL（只能 SELECT／WITH，3 秒、2000 列） |
| `/api/schema` | 資料表、檢視和範例查詢 |
| `/api/results.csv`、`/api/sql.csv?q=SELECT%20...` | 把辨識紀錄、SQL 結果匯出成 CSV |
| `/api/photobox?path=results/...` | 一張照片裡找到的藥材框（只限辨識結果和訓練照片的 JPEG） |
| `/api/labels` | 辨識紀錄裡出現過的類別 |
| `/api/config`、`/api/rev` | 版本、類別清單；資料有沒有變動（網頁自己用） |
| `/files/<路徑>`、`/files/<路徑>?thumb=160` | 照片原圖或縮圖（base64，最大 4 MB） |

### 觸控螢幕上的操作（POST）

| path | body | 作用 |
|---|---|---|
| `/api/cmd` | `{"cmd": "capture"}` | 拍照辨識 |
| `/api/cmd` | `{"cmd": "video_start"}`／`{"cmd": "video_stop"}` | 開始／停止影片辨識 |
| `/api/cmd` | `{"cmd": "record_start"}`／`{"cmd": "record_stop"}` | 開始錄影（同時影片辨識）／停止並存檔 |
| `/api/train` | `{"action": "new", "sources": ["photo"], "classes": ["紅參","黨參","西洋參","丹參","其他"], "epochs": 300}` | 訓練新模型（`sources`、`classes`、`epochs` 可省略，省略就用板子上次的設定） |
| `/api/train` | `{"action": "resume"}` | 接著訓練目前使用的模型 |
| `/api/train` | `{"action": "stop"}` | 停止（已訓練的部分會存成一代） |
| `/api/act` | `{"kind": "model", "op": "use", "keys": ["model_20261123_101446"]}` | 辨識改用這個模型（`keys: [""]` 改回示範規則） |
| `/api/diagnose` | `{}` | 重新診斷（找出可疑照片） |
| `/api/result_to_training` | `{"id": 12, "label": "紅參"}` | 把一筆辨識結果的照片加入訓練照片 |

- `sources` 可選 `web`（SD 匯入）、`photo`（拍照）、`video`（影片截圖）。
- `classes` 至少 2 類。
- `epochs` 只能是 100、300、600、1000、2000。

### 訓練照片：遠端拍、上傳、匯入、下載（v3.5）

| 方法 | path | body | 作用 |
|---|---|---|---|
| GET | `/api/collect` | | 各類照片數、正在連拍／錄影擷取嗎、剩幾張／幾秒、即時學習開關、上一批、目前模型對預覽的判斷 |
| GET | `/api/camera/frame` | | 攝影機目前的畫面（320×240 JPEG，b64）。有人在看預覽時攝影機保持開著，停止要求 8 秒後自動關 |
| POST | `/api/collect` | `{"action": "shot", "label": "紅參"}` | 拍 1 張 |
| POST | `/api/collect` | `{"action": "burst", "label": "紅參"}` | 連拍 10 張（每 0.4 秒一張） |
| POST | `/api/collect` | `{"action": "video", "label": "紅參"}` | 錄影擷取 10 秒（每秒 5 張，來源算「影片」） |
| POST | `/api/collect` | `{"action": "stop"}` | 停止連拍／錄影擷取（已拍的保留） |
| POST | `/api/collect` | `{"action": "undo"}` | 復原上一批：移到回收桶（可還原） |
| POST | `/api/collect` | `{"action": "live", "on": true}` | 即時學習開／關（開著時每拍完一批就重新訓練並改用） |
| POST | `/api/upload` | `{"label": "黨參", "b64": "<照片 base64>"}` | 上傳一張照片（JPEG／PNG／WEBP／BMP／GIF，最大 1.5 MB）。板子會檢查、重新壓縮成 640 像素 JPEG，回傳檔名 |
| POST | `/api/train` | `{"action": "import_sd"}` | 從 SD 卡的 `herb_images` 匯入（已匯入或後來停用／刪除的不會重複） |
| GET | `/api/zipinfo?label=紅參&state=active` | | 要下載的張數和要分幾段（每段最多 3 MB） |
| GET | `/api/zip?label=紅參&state=active&part=0` | | 第 1 段 zip（`state` 可用 `disabled`；或用 `batch=<批次>` 下載一批） |

- 中文的 `label` 放在網址裡要編碼，例如 `紅參` 是 `%E7%B4%85%E5%8F%83`。
- 上傳的照片檔名是 `up_…`，來源記為「網路」。

### 資料管理（POST `/api/act`）

| kind | 可用的 op |
|---|---|
| `photo`（訓練照片，keys＝檔名） | `disable`、`enable`、`relabel`（加 `"to": "黨參"`）、`keep`（標對了，保留）、`unkeep`（取消保留）、`trash`、`restore`、`purge` |
| `result`（辨識結果，keys＝id） | `trash`、`restore`、`purge` |
| `video`（影片，keys＝名稱） | `trash`、`restore`、`purge` |
| `model`（模型，keys＝名稱） | `disable`、`enable`、`trash`、`restore`、`purge`、`use` |

```json
{"id": "7", "reply": "linda", "method": "POST", "path": "/api/act",
 "body": {"kind": "photo", "op": "relabel", "keys": ["cam_20261123_101446_808_americanginseng_3a126a.jpg"], "to": "黨參"}}
```

- 整批處理：`"keys": []` 再加 `"batch": "americanginseng@20261123_101446"`。
- `trash`：移到板子的 `~/herb/_trash/`，可以還原。`purge`：只能對回收桶裡的東西，刪掉就救不回來。
- 停用或回收「正在使用的模型」時，辨識會先自動改回示範規則。

### 電源（POST `/api/power`，一定要確認）

```json
{"id": "9", "reply": "linda", "method": "POST", "path": "/api/power", "body": {"action": "reboot", "confirm": "reboot"}}
```

- `action`：`restart`（重新啟動 EgoDesk）、`reboot`（重新開機）、`poweroff`（關機）。
- `confirm` 必須和 `action` 一模一樣，否則回 400、什麼都不做。
- 板子會先回答，1.5 秒後才執行。

### 校正板子時間（POST `/api/time`，v3.5.4）

板子沒有電池時鐘、也沒有網路可以對時，斷電後時間會停在上次關機的時候（照片檔名、「今天」都會錯）。
`GET /api/state` 的 `now` 是板子現在的時間（秒）；和你的電腦差很多時，用你的電腦時間校正：

```json
{"id": "10", "reply": "linda", "method": "POST", "path": "/api/time", "body": {"epoch": 1795676400, "confirm": "set"}}
```

- `epoch`：從 1970 年起算的秒數，要在 2026～2100 年之間；`confirm` 必須是 `"set"`。
- 差不到 1 分鐘就不改（回 `"changed": false`）；改了會記在操作紀錄「校正時間」。
- 網頁和 dashboard 發現差超過 5 分鐘時，上方會自己出現提示和按鈕。

---

## 四、用 MQTT Explorer 試

1. 新增連線：Host `localhost`、Port `1883`，Username／Password 填 MQTT 帳密，連線。
2. 右邊「Publish」：
   - Topic 填 `ego-xz7/req`。
   - 格式選 `json`。
   - 內容貼 `{"id":"1","reply":"linda","method":"GET","path":"/api/state"}`。
   - 按 Publish。
3. 左邊主題樹打開 `ego-xz7/res/linda`，就看得到回答。

## 五、用 mosquitto_pub／mosquitto_sub（PowerShell）

PowerShell 會吃掉命令列裡 JSON 的雙引號，所以**把請求存成檔案再用 `-f` 送**。

1. 開一個視窗收回答：

   ```powershell
   & "C:\Program Files\mosquitto\mosquitto_sub.exe" -h localhost -u ego -P <密碼> -t "ego-xz7/res/linda" -v
   ```

2. 另一個視窗送請求：

   ```powershell
   Set-Content req.json '{"id":"1","reply":"linda","method":"POST","path":"/api/cmd","body":{"cmd":"capture"}}'
   & "C:\Program Files\mosquitto\mosquitto_pub.exe" -h localhost -u ego -P <密碼> -t "ego-xz7/req" -f req.json
   ```

3. 快速指令不用 JSON：

   ```powershell
   & "C:\Program Files\mosquitto\mosquitto_pub.exe" -h localhost -u ego -P <密碼> -t "ego-xz7/cmd" -m record_start
   ```

---

## 六、安全與限制

- Mosquitto 設定 `allow_anonymous false`：沒有帳密連不上，也就不能操作板子。
- 回答只會送到 `ego-xz7/res/<英數字>`，不能指定到別的主題（例如 `ego-xz7/cmd`）。
- 請求最多 64 KB，回答最多 4 MB（超過會回 413，例如很大的影片檔，請改用一格一格看）。
- 只有上傳照片（`/api/upload`）的請求可以到 2.3 MB，而且同時最多 4 個在排隊（超過回 503），避免塞爆板子的記憶體。
- 上傳的檔案一定先解碼成照片再重新壓縮：不是照片、宣稱超大尺寸（解壓縮炸彈）、或照片後面藏東西，都不會原樣存到板子上。
- 同時最多 50 個請求排隊（超過回 503）；同一個 reply 每秒最多 100 個（超過回 429）。dashboard 收到 429／503 會自己等一下再送。
- 檔案只能讀照片、影片、CSV、JSON，而且只限結果、訓練照片、影片、拍照、回收桶這幾個資料夾。讀不到 `config.json`（密碼）和資料庫檔。
- SQL 是唯讀的，不能改資料、不能 ATTACH、不能載入擴充。
- 發布前跑過的測試（`tests\TEST_REPORT.md`）：
  - MQTT 攻擊測試：錯密碼、格式錯誤、主題注入、路徑穿越、SQL 寫入、型別亂填、上傳惡意檔案、洪水 1500 個請求、電源沒確認……
  - MQTT＋網頁混合的隨機模擬。
  - 用瀏覽器實際操作 dashboard。
