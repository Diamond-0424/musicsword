# 音色實驗室（WebAudio 原型，`webaudio-synth` 分支）

這是給不熟 Surge XT 的人調音色用的。Chrome 或 Edge 用 Web MIDI 直接收 loopMIDI 的 `Sword` 埠，再用 WebAudio 發聲。TD 和 `midi_bridge.py` 都不用改。

```
手機 → TD → midi_bridge → loopMIDI "Sword" ─┬→ Surge XT（可留著比較，不想重疊就取消勾選 Sword）
                                            └→ Chrome：web_synth/index.html
```

## 開啟

1. 雙擊 `start_synth.bat`。它會在 `http://localhost:8765` 開網頁。Web MIDI 只能在 localhost 或 https 下使用，所以不能直接開 html 檔。
2. Chrome 問要不要允許 MIDI 時，按「允許」。
3. 按「啟動音訊」。瀏覽器規定要先點一下頁面，才可以發出聲音。
4. MIDI 輸入選 `Sword`，網頁會自動找名稱裡有 Sword 的埠。

## 對應

| TD 送出 | 網頁 |
|---|---|
| 聲道 1 Note On（劈、刺） | 「劈／刺」面板：每下一個聲部，FM 加上噪音，力道影響音量和亮度 |
| 聲道 2 Note On／Off（揮） | 「揮」面板：單聲部持續音，換格時用滑音 |
| 聲道 2 CC11 | 揮的音量（「CC11 曲線」決定反應曲線） |
| 聲道 2 CC1 | 揮的濾波開度（「CC1 開濾波」決定開多少） |
| Pitch Bend | 刺的滑音（「總輸出 → 滑音範圍」） |
| CC123／CC120 | 全部停止 |

## 預設

- 內建四組可以當起點：金屬劍鳴、弓弦、玻璃、風聲。
- 調整的內容會自動存在瀏覽器裡，重開還在。「另存預設」會存成「我的」預設。
- 「匯出 JSON」可以把音色存成檔案，帶到別台電腦，或跟別人分享。

## 已知限制

- 比 Surge 多一層瀏覽器的延遲，還沒實測，估計大約 10–20 ms。
- 殘響是用程式產生的，不是錄下真實空間的殘響。
