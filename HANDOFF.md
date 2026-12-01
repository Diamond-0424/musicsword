# 專案交接

## 2026-11-25：資料夾整理

- 依用途將根目錄資料分到 `proposals/`、`docs/`、`references/`；既有 `diagrams/` 保持原位。
- 搬移 19 個檔案，移動後逐一比對 SHA-256，內容均一致；隨後僅修改兩份簡版提案與技術簡報 HTML 的草圖連結，將本機絕對路徑改成相對路徑。
- 檢查通過 14 個 Markdown 文件連結與 HTML 圖片路徑。
- 保留全部原始檔名、PDF 與圖片，未刪除文件。原 `期中提案/` 內的講稿已搬至 `proposals/midterm/`，空目錄移除。
- `README.md` 提供閱讀入口、目錄用途與版本注意事項。
- 整理前 Git 尚無提交，所有專案文件皆未追蹤；本次未執行 commit 或 push。

## 2026-11-25：當機重開後恢復手機劍柄測試（`phone-sound-test` 分支）

17:04 電腦重開機，只有 loopMIDI 自動啟動。依序遇到的問題與處理：

| # | 現象 | 原因 | 處理 |
|---|---|---|---|
| 1 | `phone_app/td/td_logic.py` 出現未提交的修改 | TouchDesigner 的同步 Text DAT 把舊內容寫回檔案（多了 BOM，少了 commit 裡的按鈕逐則事件 `btn_events` 修正） | 備份後 `git checkout` 還原成 commit 版；備份在 session scratchpad 的 `td_logic.crash_backup.py`，重開機後可能被清掉 |
| 2 | 手機連不到電腦 | 筆電熱點沒有自動開；手機 Wi‑Fi 也是關的 | 用 PowerShell（WinRT TetheringManager）開熱點（SSID GPR、192.168.137.1），`adb shell svc wifi enable`；手機回到 192.168.137.245，跟 `td_build.py` 的 `PHONE_IP` 一致 |
| 3 | TD 收到 0 則 OSC | 手機 App 還是當機前的程序，socket 是 Wi‑Fi 關著時開的 | `adb shell am force-stop tw.musicsword.phonetest` 後重開 |
| 4 | bridge 找不到 MIDI 埠 | 重開機後 loopMIDI 只剩預設的 `loopMIDI Port`，沒有 `Sword` | 使用者在 loopMIDI 新增 `Sword` |
| 5 | Surge XT 鍵盤有聲音，測試音沒聲音 | Surge 原本只勾 `MotionInstrument`；改勾 `Sword` 後仍沒聲音，測 loopMIDI 回送：`Sword` 送 8 則收 0 則，`MotionInstrument` 8／8。新增的 `Sword` 埠收進去不會傳出來（電腦有跑 Windows MIDI Services `MidiSrv`，可能有關，未查證） | **暫時改用 `MotionInstrument`**：bridge 用 `py midi_bridge.py --port-name MotionInstrument`，Surge 勾 `MotionInstrument` |
| 6 | 測試音有聲音，巡檢沒聲音 | TD 從 17:20 起停止執行 `onFrameStart`（`td_live.txt` 停止更新、不送 MIDI），程序仍有回應；原因未查明，可能是時間軸被暫停 | 不存檔直接重開 TD（`.toe` 只有 bootstrap，網路會自動重建） |

**目前狀態（17:30）**：整條線通了，手機 → 熱點 → TD → `midi_bridge` → `MotionInstrument` → Surge XT，使用者確認巡檢有聲音。

**巡檢結果（TD 有收到的 4 次，結果幾乎一樣）**：揮、停、刺、短按 3、長按 1 都正確；**劈只有 21–22／29（約 73%）**，上次紀錄是 97%。

### 待處理

- **劈漏抓**：TD 每秒只收到約 255–275 則 OSC，正常約 400 則。下一步量手機端實際送出率，分出是手機送得少（省電、背景節流），還是熱點掉包。
- ~~**`Sword` 埠**~~：2026-11-28 已修好，見下方。
- **TD 停止更新**：再發生時看 `td/td_live.txt` 第一行時間有沒有在走，並確認時間軸是否暫停。`td_logic.py` 的 `_status()` 會吞掉 `OSError`；檔案放在 OneDrive 資料夾，寫入失敗不會顯示。
- **防止 TD 覆寫 `td_logic.py`**：TD 開著時改檔要注意，看到 BOM 或舊內容就是被寫回。
- 重開機後的啟動順序：loopMIDI（確認埠）→ 開熱點 → 手機 Wi‑Fi → 開 TD 專案 → `midi_bridge.py` → Surge XT（確認 MIDI 輸入）→ 重開手機 App。

## 2026-11-28：`Sword` 埠修復

- 使用者在 loopMIDI 重建 `Sword` 後，回送測試仍是送 8 收 0（`MotionInstrument` 8／8）。當時 TD 和 Surge XT 都開著，bridge 沒在跑。
- 關掉 TD 和 Surge 後，`Sword` 變成 8／8。之後依序重開 Surge、TD，仍維持 8／8。
- 推測原因：TD 和 Surge 在重建埠**之前**就已經開著，手上還握著舊埠的連線，新埠因此收不到。沒有再進一步查證。**規則：在 loopMIDI 新增或重建埠之後，要把正在用 MIDI 的程式全部重開。**
- bridge 已改回預設埠 `Sword`（`py phone_app\bridge\midi_bridge.py`）。Surge 的 MIDI 輸入要改勾 `Sword`，並取消勾選 `MotionInstrument`。
- 改回 `Sword` 後還是沒聲音。查到 TD 從 15:09:50 起停止運算：程序有回應，但幾乎不用 CPU，`td_live.txt` 也不再更新。當時 TD **視窗是最小化的**，還原後立刻恢復。**TD 視窗不要最小化**；被其他視窗蓋住會不會也停，還沒測。11/25 那次 TD 停止更新，很可能也是這個原因。
- **目前狀態（15:12）**：手機 → 熱點 → TD → `midi_bridge` → `Sword` → Surge XT 全線通，使用者確認有聲音。
- 回送測試腳本放在 session scratchpad 的 `midi_loopback.py`（用法：`py -I midi_loopback.py Sword`），重開機後可能被清掉。

## 2026-11-28：WebAudio 音色實驗室（`webaudio-synth` 分支，從 `phone-sound-test` 分出）

- 使用者不熟 Surge XT，想自己調音色。新增 `phone_app/web_synth/`：Chrome 用 Web MIDI 讀 `Sword`，再用 WebAudio 發聲。TD 和 bridge 都不用改。開啟方式是 `start_synth.bat`（localhost:8765）。
- 已 commit `6073039`，只包含 `web_synth/`。JS 語法檢查通過；**還沒有接手機實際聽過**，延遲也還沒量。
- 要避免跟 Surge 的聲音重疊，就在 Surge 取消勾選 `Sword`。

## 2026-11-28：OSC 掉包原因（spec 第 1 步）

- 手機 App 確實每秒送 400 包：每 10 ms 一批，每批 angle、gyro、acc、btn 四則（`MainActivity` ticker、`SwordEngine.tick`）。
- **掉包原因**：筆電只有一張 Wi‑Fi 網卡，同時連 eduroam 又開熱點 GPR，TD 每秒只收到 246–280 則。中斷 eduroam 約 7 秒後回到 397–403 則。**測試時筆電的 Wi‑Fi 不要連其他網路**，上網改用有線網路（乙太網路）。
- 熱點會自己斷：16:00 前後熱點關閉，手機改連 eduroam，結果 TD 收到 0 則。每次測試前先確認手機的 IP 是 `192.168.137.245`。
- 用 Python 在 9000 埠直接收會收到 0 則：防火牆只在「公用」網路設定檔放行 python.exe，TD 則是全部放行。
- 用 `Start-Process` 開 TD 時，視窗會是最小化的，所以不會運算，要把視窗還原。
- **下一個要改的**：App 每 10 ms 只送當下的讀數。劈的尖峰只有約 30 ms，可能夾在兩次送出之間被漏掉。要改成送 10 ms 內的峰值。
- adb 路徑：`%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`（不在 PATH 裡）。

## 2026-11-28：和弦與兩種模式（spec.md 第 2–5 節）

- `td_logic.py`：劈改成刷和弦（ch1，低八度根音加三和弦，三和弦根音在 C3–B3）；揮是旋律長音（ch2）；刺是旋律短音（ch3），揮的時候改滑 ch2，和弦不滑。調有 C 大調、A 小調、D 大調，拿掉都節。路人模式：短按換和弦，預設 C–G–Am–F。表演模式：側傾選和弦（ii IV I V vi，±45°），短按換調。長按全部重來。
- `midi_bridge.py`：新增 `http://127.0.0.1:9003`。TD 每 100 ms 送 `/state`（json）給 bridge；網頁讀 `GET /state`，用 `GET /cfg?mode=&prog=` 改設定，bridge 再轉成 OSC `/cfg` 送到 TD 的 :9000。**網頁的和弦面板要 bridge 有開才能用。**
- 網頁：新增和弦面板（目前和弦、下一個、模式切換、和弦進行編輯）。每個預設有「刷弦間隔」和「新和弦切掉舊的」。網頁儲存的模式與和弦進行會在 TD 重新載入後自動補送。
- 已驗證：在 TD 外跑過和弦計算（三個調的 7 個和弦都正確）、劈送出 4 個音、短按換和弦、側傾對應、經 bridge 切換模式與和弦進行。**還沒有拿手機實際演奏過**；側傾的左右方向不一定對，相反的話把 `CFG['roll_sign']` 改成 -1.0。

## 2026-12-02：改成光劍式的連續控制（spec.md 第 2 節改版）

- 跟使用者問答後定案：除了劈之外，都改成連續控制，聲音一直跟著手走。詳見 `spec.md` 第 2 節。
- `td_logic.py`：
  - 旋律音量 = 平滑後的轉速 + 4 × 前後速度。拿掉 `swing_on` 起始門檻和固定淡出，改成靜音區 `dead=0.3`；歸零 80 ms 後才放掉音。
  - 前後速度 `vf` 由劍身方向的加速度積分而來，有遺忘：加速中 0.4 s，沒在加速時 0.1 s。積分前會扣掉揮動的向心加速度 ω²r（`cent_r=0.25` m），再直接換成 ch2 Pitch Bend：±1.2 m/s 滑到底。ch3 不再使用。
  - 仰角變化率決定 CC71（0 = 橫揮，127 = 直揮），轉速決定 CC5（換格滑音倍率）。
  - 劈的瞬間，若最近仰角往上超過 40°/s 就算上刷：音由高送到低，力道 × 0.75。其餘情況都算下刷。不用改手機 App。
- `web_synth`：
  - 新增參數「直揮變尖」「直揮偏向波形 2」（CC71）、「往後拉滑音範圍」（`bendDown`），以及「用力時尾音拉長」「用力時刷得更快」。
  - CC5 會縮放換格滑音。「試刺」改成在旋律聲道上往前推一下。
- 已驗證：在 TD 外用模擬資料跑過，包括停住時安靜、慢揮音量從 0 起、直揮掃過音並把 CC71 拉高、單獨刺會出聲往上滑、上刷與下刷的順序和力道；JS 語法檢查通過。**還沒有拿手機實際揮過。**
- 模擬時，快速橫揮會讓音高往下偏約 0.2 半音（模擬的 r 設 0.3、估計值是 0.25）。實測時如果揮快音高會下沉，就調 `CFG['cent_r']`；如果是往上飄，就把它調小。

## 已知限制與後續確認

- 接線圖的不同硬體版本全部保留，未確認停用狀態。
- HTML 仍引用本機 Noto Serif TC 字型，跨電腦列印可能有排版差異。
- 本次不重新輸出 PDF；既有 PDF 內容保持不變。
- 請使用者開啟 v10 提案 HTML，確認草圖顯示，以及資料夾分類是否符合使用習慣。
