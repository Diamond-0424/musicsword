# Musicsword 手機測試劍柄（`phone-sound-test` 分支）

劍柄還沒做好前，先用 **Android 手機當劍柄**，把所有聲音動作測一遍。
手機的行為跟 ESP32 劍柄一樣：感測器用 OSC 送到電腦 `:9000`，在 `:9001` 收 TouchDesigner 回傳的 `/led/*` 燈光指令。

```
手機 App ──OSC :9000──▶ TouchDesigner ──MIDI──▶ loopMIDI "Sword" ──▶ Surge XT   （模式 A：測整條線）
   ▲  └────OSC /midi :9002──▶ midi_bridge.py ──▶ loopMIDI "Sword" ──▶ Surge XT   （模式 B：直連，不用 TD）
   └──────── OSC /led/* :9001 ◀── TouchDesigner（oscout_led 改指向手機 IP）
```

## 安裝 App

```powershell
cd phone_app
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"
.\gradlew assembleDebug
adb install -r app\build\outputs\apk\debug\app-debug.apk
```

或直接用 Android Studio 開 `phone_app/` 按 Run。
小米／HyperOS：開發者選項要打開「USB 安裝」，安裝時手機上要按「允許」。

## 連線

1. 手機和筆電在同一個網路，最好是筆電開熱點（筆電 IP 通常是 `192.168.137.1`）。
2. App「連線」區填筆電 IP。
3. 第一次執行時，Windows 防火牆跳出來要按「允許」。

## TouchDesigner 專案（已經接好）

直接開 `td/musicsword_phone_test.toe`。開啟時 bootstrap 會執行 `td/td_build.py`，自動建好整個網路：

| 節點 | 作用 |
|---|---|
| `oscin_dat`（OSC In DAT，:9000） | 收劍柄／手機的每一則 OSC，交給 `logic_src` 的 `onReceiveOSC` |
| `logic_src`（Text DAT） | 同步讀 `td/td_logic.py`，**改檔存檔就自動重新載入**；劈／揮／刺／停／按鈕的判斷都在這裡 |
| `logic`（Execute DAT） | 每一格呼叫 `logic_src` 的 `onFrameStart` |
| `sword_vals` → `trail1` | 仰角、角速度、加速度、揮速、CC11 最近 5 秒的曲線 |
| `oscout_led`（→ 手機 :9001） | 回傳 `/led/flash`、`/led/hue`、`/led/level`、`/led/thrust` |
| `oscout_bridge`（→ 127.0.0.1:9002） | MIDI 包成 OSC 給 `midi_bridge.py`（`td_logic.py` 的 `MIDI_ROUTE = 'bridge'`） |
| `midiout1` | 裝好 loopMIDI、在 MIDI Device Mapper 指到 Sword 後，把 `MIDI_ROUTE` 改成 `'midiout'` 就改走這裡 |

手機 IP 在 `td/td_build.py` 的 `PHONE_IP`。TD 會把即時狀態寫到 `td/td_live.txt`（收到幾則 OSC、送出幾則 MIDI、最近的動作、錯誤）。
`.toe` 本身只有 bootstrap，要重新產生：`py td\make_toe.py`。

**為什麼用 OSC In DAT 而不是 CHOP**：OSC In CHOP 每一格只留最後一個值。Wi‑Fi 常把封包一批一批送到，只有 30 ms 的「劈」尖峰會被同一批後面的封包蓋掉（實測只抓到約一半）。DAT 的 callback 每則都會進來，就不會漏。

**實測結果**（自動巡檢連跑 3 次，手機 → 熱點 → TD → midi_bridge）：揮、停、刺、短按、長按全部正確；劈 84／87（97%），漏掉的是 Wi‑Fi 一次掉了整個尖峰的封包。
給真劍柄的建議：`/sword/btn` 要像其他感測器一樣持續送（只在變化時送一次，掉一包「放開」就會變成長按）；如果展場 Wi‑Fi 掉包更嚴重，就照提案說的把「劈」改在 ESP32 上判斷，再送事件。

## 模式 A：測 TouchDesigner → Surge XT（跟真劍柄一樣）

勾「感測器 OSC → TouchDesigner」，不勾「直連」。TouchDesigner 的 OSC In CHOP 設 Port 9000，會收到：

| OSC 地址 | 參數 | 單位 |
|---|---|---|
| `/sword/angle` | pitch（仰角）roll（側傾） | 度 |
| `/sword/gyro` | x y z | rad/s |
| `/sword/acc` | x y z（含重力，靜止時長度 ≈ 1） | g |
| `/sword/btn` | 1 按下／0 放開（每格都送，防掉包） | — |

劍柄座標：**x＝劍身方向（手機頂端）**，y＝手機右側，z＝螢幕背面。每秒 100 次（4 個地址，約 400 則／秒）。
手動按鈕和自動巡檢也會產生對應的虛擬訊號（加速度尖峰、角速度），所以不揮手機也能測 TD 的判斷。

燈光回傳：`oscout_led` 的 Network Address 填**手機 IP**，Port 9001。App 狀態列會顯示「燈光來源：TouchDesigner 回傳 ✓」。

## 模式 B：直連 Surge XT（TouchDesigner 還沒做好時）

手機自己判斷動作（規則照 `td_surge_guide.html` 第 3–4 節），把 MIDI 送到電腦上的橋接程式：

```powershell
py phone_app\bridge\midi_bridge.py            # 送到 loopMIDI 的 "Sword"
py phone_app\bridge\midi_bridge.py --list     # 看有哪些 MIDI 埠
py phone_app\bridge\midi_bridge.py --port-name Microsoft   # 沒裝 loopMIDI：用 Windows 內建合成器先聽
```

只用 Python 標準函式庫，不用 pip install。App 勾「直連 Surge XT」，狀態列出現「已連上 ✓」就通了。
**不要兩個模式同時讓 TD 也送 MIDI**，否則每個音會彈兩次。

| 動作 | 手機怎麼做 | 送出的 MIDI |
|---|---|---|
| 選音 | 手機頂端抬高／放低 | 仰角 ±60° → 五聲音階 11 格 |
| 劈 | 往前急揮急停 | ch1 Note On，力道＝加速度峰值，120 ms 後 Note Off |
| 揮 | 持續揮動 | ch2 Note On ＋ CC11／CC1（揮越快越大） |
| 刺 | 沿手機頂端方向往前戳 | ch1／ch2 Pitch Bend 往上滑再回來 |
| 停 | 停住不動 | CC11 在 0.4 秒內淡到 0，再 Note Off ch2 |
| 短按按鈕 | 點「劍柄按鈕」 | 換一組音：C 大調五聲 → A 小調五聲 → D 大調五聲 → E 都節 |
| 長按按鈕 | 按住 0.6 秒 | All Notes Off，回到 C 大調五聲 |

Surge XT 端：Scene Mode 設 Channel Split（ch1＝敲擊、ch2＝拉弦），CC11／CC1 用 MIDI Learn 綁到 Macro 1／2，Pitch Bend 範圍設大一點（例如 ±12）。

## App 畫面

- **開始感測**：手機變成劍柄；關掉時改用「虛擬仰角」拉桿。
- **手動測試**：輕／中／重劈、慢揮／快揮（按住）、刺、全部靜音。
- **自動巡檢**（約 25 秒）：音階 → 力道 → 揮 → 邊揮邊換音 → 停 → 刺 → 按鈕，把每個聲音動作跑一遍。
- **判斷門檻**：拉桿即時調整，會記住。先看畫面上的「揮速」「加速」讀數再調。
- **護手 LED**：8 顆圓點，模擬 WS2812 的閃光、顏色、亮度、流光；劈的時候手機會震動（模擬震動馬達）。

除錯：`adb logcat -s Musicsword` 可以看事件紀錄；
`adb shell am start -n tw.musicsword.phonetest/.MainActivity --ez autotest true` 會直接開始自動巡檢。

## 跟真劍柄的差別

- 手機用 Android 的 Game Rotation Vector（不含磁力計），沒有水平方向 yaw，跟目前「聲音只用 pitch、roll、揮速」的取捨一致。
- 手機加速度計量程和取樣率跟 BMI270 不同，門檻要等劍柄做好後重新調；但 OSC 格式相同，TD 那邊不用改。
