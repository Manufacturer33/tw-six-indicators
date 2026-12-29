# 台股基本面評分：黃國華《格局》財務六大指標平台

依黃國華《格局：財務六大指標》（全書 30 章，第 44 號作品集）正式規則實作之台股上市櫃基本面評分、個股深度健診、多檔候選 PK（含拍照／截圖 OCR 上傳辨識）與全市場探索平台。

## 核心特色

- **55/55 原書個股範例驗證通過**：所有指標公式與邊界防呆（1–2 月營收合併平滑、稅後淨利虧損減少防呆、網龍 AA-2 優先序特例、零／低存貨免評改 5 項平均）皆經 `tests/test_book_examples.py` 自動驗證。
- **官方一級資料源**：直連公開資訊觀測站（MOPS `t21sc03` 月營收、`ajax_t163sb04/sb05` 彙總報表、`mopsfin.twse.com.tw` 單季財務指標）與 TWSE OpenAPI / MIS 收盤價與本益比。
- **三大功能介面（RWD 桌面／平板／手機自適應）**：
  1. **個股健診**：即時搜尋、總分與三道「值得投資」門檻、六大指標 `AA~C` 評等與白話條款說明、近 6 期迷你柱狀圖、評分軌跡折線圖、同業基準對照、Ch.22–23 四項輔助排雷警示燈、原始財報核對表。
  2. **多檔 PK 挑強**：批次文字輸入、**拍照／上傳截圖辨識股票清單**（本機 `RapidOCR` + `OpenCC` 繁簡校準，自動偵測「成交價／漲跌幅／成交量」欄位並濾除整數股價誤判）、自存觀察清單、橫向評分矩陣與族群均值（Ch.27）。
  3. **全市場探索**：1,872 家非金融上市櫃公司篩選排序、產業平均總覽（Ch.27）、UTF-8 BOM CSV 匯出。

## 快速啟動

```bash
# 1. 驗證原書 55 組範例規則
python3 tests/test_book_examples.py

# 2. 更新全市場最新資料與重新計分（需要時執行）
python3 src/fetcher.py
python3 src/scorer.py

# 3. 啟動本地網頁伺服器（預設 http://localhost:8088）
cd src && python3 server.py
```

## 目錄結構

- `config/rules_v3.yaml` — 六大指標評分門檻、p.107 免評名單與輔助排雷參數
- `src/fetcher.py` — MOPS / mopsfin / TWSE / MIS 全市場資料擷取管線 → SQLite
- `src/scorer.py` — 六大指標評分與 6 期滾動軌跡引擎 → `data/scored_market.json`
- `src/ocr_extractor.py` — 圖片／截圖台股清單 OCR 辨識引擎（含欄位與同列股價防誤判）
- `src/server.py` — FastAPI 後端與靜態前端服務
- `static/` — 響應式 HTML / CSS / Vanilla JS 前端
- `tests/test_book_examples.py` — 原書 55 組範例自動化單元測試
- `docs/scoring_specification.md` — 正式量化評分規格書
- `docs/glossary.md` — 網站名詞定義與新手速查手冊（雙軸甜蜜點、五色現價位置、估價與回測名詞）
- `docs/HANDOFF.md` — 跨對話銜接與雲端備份還原手冊（含 Google Drive 10 年資料庫包 ID 與基準數字）
- `book/` — 數位化重排版之 EPUB3 / B5 PDF / 完整版 Markdown
