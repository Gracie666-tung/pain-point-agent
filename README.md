# 輿情用戶痛點分析 CLI

輸入一個產品名稱（例如「國泰CUBE」信用卡、「Owala」水壺），自動從多個公開平台蒐集真實使用者
評論／討論，整理成一份「痛點排名 → 代表原句 → user story 需求定義 → Now/Next/Later 產品路線圖」
的分析報告。用途：PM 風格的市場探索工具，方便快速掃描一個產品在網路上被抱怨的重點。

## 快速開始（第一次使用）

```bash
git clone https://github.com/Gracie666-tung/pain-point-agent.git
cd pain-point-agent
pip3 install -r requirements.txt

python3 app.py          # 開網頁介面（推薦）
```

瀏覽器會自動開啟 `http://127.0.0.1:8787/`，輸入產品名稱按「查詢」即可。
沒有 Anthropic API key 也能用——見下方〈API Key 設定〉，會改成「產出分析 Prompt
讓你貼給 Claude／Claude Code」的模式。

Python 3.12+，只依賴 `requests`、`anthropic`、`google-play-scraper`。

## 安裝（僅命令列）

```bash
cd pain_point_agent
pip install -r requirements.txt
```

## 用法

```bash
# 只蒐集資料，不呼叫 Claude 分析（適合先確認資料量、或沒有 API key 時使用）
python src/analyze.py "國泰CUBE" --no-llm --limit 30

# 實體商品範例（沒有對應 App，App Store / Google Play 會自動略過）
python src/analyze.py "Owala" --no-llm --limit 30

# 有設定 ANTHROPIC_API_KEY 時，會自動呼叫 Claude 產出完整分析報告
export ANTHROPIC_API_KEY=sk-ant-...
python src/analyze.py "國泰CUBE"
```

### 參數

| 參數 | 說明 |
|---|---|
| `product`（位置參數） | 要分析的產品名稱 |
| `--sources` | 逗號分隔的資料源清單，預設 `ptt,dcard,reddit,appstore,googleplay` |
| `--limit N` | 每個資料源最多蒐集的筆數，預設 50 |
| `--no-llm` | 只蒐集資料、產出語料檔與分析提示詞檔，不呼叫 Claude API |

## API Key 設定

程式會自動偵測 `ANTHROPIC_API_KEY`（或其他 Anthropic SDK 支援的憑證方式）。若沒有設定：
1. 程式會自動改用 `--no-llm` 模式，不會報錯中斷。
2. `reports/` 下會產出 `<slug>_<日期>_corpus.json`（完整蒐集到的原始語料）與
   `<slug>_<日期>_prompt.md`（完整的分析提示詞，已內嵌語料，可直接複製貼給 Claude 或
   Claude Code 使用）。
3. 之後可以：(a) `export ANTHROPIC_API_KEY=...` 後重新執行不加 `--no-llm`，或
   (b) 直接把 `prompt.md` 的內容貼給 Claude Code 請它幫忙分析。

有設定 API key 時，程式使用 `claude-opus-4-8` 模型、串流方式呼叫，輸出完整報告到
`reports/<slug>_<日期>.md`。

## 資料源與限制（誠實說明）

| 資料源 | 方式 | 實測狀況 |
|---|---|---|
| PTT | 逐板搜尋 `search?q=` 頁面（正則解析，需 `over18` cookie） | 可正常運作，是目前最穩定的資料源 |
| Dcard | 公開搜尋 API | **常被 Cloudflare 擋下（HTTP 403）**。本工具不做任何規避手段，被擋下時會誠實回報 `status: skipped`，不會讓程式崩潰，也不會在報告中假裝有資料 |
| Reddit | `search.json` 公開端點 | **雲端主機 IP 常被擋下（HTTP 403）**，同樣優雅略過，不規避 |
| App Store | iTunes Search API 判斷是否有對應 App，有則抓 RSS 評論 | 只有「有上架 App 的產品」才會有資料；實體商品（如水壺）會自動略過並標註原因 |
| Google Play | `google-play-scraper` 套件 | 同上，僅限有對應 App 的產品 |

因為 Dcard／Reddit 常態性被官方防護擋下，實務上**主力資料源是 PTT，加上 App/Google Play 評論
（若產品有對應 App）**。報告最後一節「資料侷限說明」會依照當次實際抓取狀況，誠實列出哪些資料源
被略過及原因，不會隱藏。

### 補充語料：Threads / Dcard 怎麼補

Threads 內文是 JS 動態載入、Dcard 有 Cloudflare，兩者都無法直接爬（已實測，本工具不做規避）。
實務作法是**請 Claude Code 用網頁搜尋代抓**，存成補充語料檔，工具會自動併入：

1. 跟 Claude Code 說：「幫我補 <產品名> 的 Threads 和 Dcard 語料」。
2. 請它把結果存成 `reports/<slug>_<日期>_supplement.json`，格式：
   ```json
   {"collected_by": "說明文字",
    "items": [{"source": "Threads（原句查證）", "title": "...", "text": "...", "url": "...", "date": ""}]}
   ```
   `source` 開頭建議用 `Threads` / `Dcard` / `彙整來源`，後面括號標註是原句查證或搜尋轉述。
3. 之後在網頁查同一個產品，就會自動出現 THREADS / DCARD 統計卡片，
   「複製分析 Prompt」也會把補充語料一起包進去。

## 網頁模式

不想用命令列的話，也可以開一個本機網頁，用瀏覽器操作：

```bash
python3 app.py
```

執行後會印出網址（預設 `http://127.0.0.1:8787/`），並自動開啟瀏覽器。網頁上：

1. 輸入**產品名**（必填，例如「國泰CUBE卡」「Owala」），可點選下方範例快速標籤帶入。
2. 選填**競品**（逗號分隔多個，例如「Stanley, 象印」），會分別蒐集每個競品的資料，
   並在分析報告中多產出一節「競品比較」（主產品 vs 各競品的痛點/優勢對照、定位建議）。
3. 選**每源筆數**（10 / 30 / 50），按「查詢」開始蒐集，通常需要 1-3 分鐘（競品越多、
   來源越多越久），過程中網頁會顯示蒐集狀態。

網頁背後跑的就是 `src/analyze.py` 同一套蒐集與分析邏輯，只是多了一層本機網頁介面
（純 Python 標準函式庫 `http.server`，沒有加裝 Flask 等額外套件）。

結果會依環境自動分成兩種模式（跟命令列的行為一致）：

- **有設定 `ANTHROPIC_API_KEY`**：網頁直接顯示 Claude 產出的完整 Markdown 分析報告
  （痛點聚類排名、User Stories、Now/Next/Later、資料侷限說明，有競品時再加一節競品比較）。
- **沒有設定 API key（本機預設情況）**：網頁改顯示「每來源蒐集狀態表」＋「原聲清單」
  （來源／星等／文字），並提供一顆「複製分析 Prompt」按鈕，把組好的完整分析提示詞
  （已內嵌所有語料）複製到剪貼簿，貼到 Claude 或 Claude Code 即可請它生成報告。

兩種模式都會照舊把 `corpus.json`、`prompt.md`（以及有 LLM 分析時的報告 `.md`）存到
`reports/` 目錄，跟命令列模式共用同一份輸出邏輯。

## 檔案結構

- `app.py` — 本機網頁介面入口（`python3 app.py`），重用 `src/analyze.py` 的蒐集與分析邏輯
- `src/analyze.py` — 主程式入口（命令列），也是網頁模式呼叫的核心函式所在
- `src/sources/` — 各資料源模組，每個都回傳統一格式（source/title/text/url/date）
- `config.json` — PTT 看板清單、User-Agent、延遲秒數等設定
- `reports/`（不進版控）— 執行後產出的語料/提示詞/報告檔案
