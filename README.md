# Musicsword

以揮劍動作演奏音樂的劍柄裝置。本資料夾目前收錄提案、技術說明、接線圖解與參考資料。

## 常用文件

- 期末提案 v10：[PDF](proposals/final/Musicsword_期末呈現提案_簡版_v10.pdf)／[HTML 原稿](proposals/final/proposal_simple_v10.html)
- 技術邏輯簡報：[PDF](docs/technical/Musicsword_技術邏輯簡報.pdf)／[HTML 原稿](docs/technical/tech_deck.html)
- TD–Surge 溝通圖解：[PDF](docs/technical/Musicsword_TD-Surge溝通圖解.pdf)／[HTML 原稿](docs/technical/td_surge_guide.html)
- 電路接線圖解：[HTML 原稿](docs/wiring/wiring_guide.html)／[N16R8＋18650 PDF](docs/wiring/Musicsword_電路接線圖解_N16R8_18650.pdf)
- 系統架構：[SVG（含 draw.io 資料）](diagrams/system_architecture.drawio.svg)／[PNG](diagrams/system_architecture.drawio.png)

## 資料夾

| 位置 | 內容 |
| --- | --- |
| `proposals/final/` | 期末提案 v10 與 HTML 原稿 |
| `proposals/final/earlier/` | 較早提案、簡版原稿及 v9 PDF，保留原始檔名 |
| `proposals/midterm/` | 期中提案講稿 |
| `docs/technical/` | 技術邏輯與 TD–Surge 文件 |
| `docs/wiring/` | 接線 HTML 與各硬體版本 PDF |
| `diagrams/` | 系統架構圖 |
| `references/` | 基礎電路學習筆記 |
| `references/images/` | 劍柄設計草圖、參考截圖 |

接線 PDF 保留一般版、N16R8、N16R8＋MP2161、N16R8＋18650 四種檔名，尚未判定哪些版本已停用；請按實際硬體選用。HTML 是可編輯文件，PDF 是既有輸出快照，不保證各版 PDF 都有對應的獨立 HTML。

## 編輯與預覽

以瀏覽器開啟 HTML 即可閱讀。兩份簡版提案與技術簡報的草圖使用相對路徑，搬移時請保留資料夾結構。HTML 字型仍引用 Windows 的 `C:/Windows/Fonts/NotoSerifTC-VF.ttf`；其他電腦缺少此字型時，排版可能不同。

新文件依用途放入上述資料夾；輸出新版本時在檔名標示版本或硬體配置，保留需要追溯的舊版。整理紀錄見 [HANDOFF.md](HANDOFF.md)。
