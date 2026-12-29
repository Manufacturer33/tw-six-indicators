# 台股基本面評分《格局：財務六大指標》跨對話銜接與雲端備份手冊

> **用途**：在開啟全新對話框或全新 VM 環境時，透過本文件＋雲端資料包＋全域技能 `tw-six-indicators`，於 5 秒內完整還原程式碼、10 年期歷史資料庫、回測審計腳本與已定案規則，無縫接續開發或紀錄交易。
>
> **備份日期**：2026-12-29（台灣時間）｜**基準 Commit**：`cfe992f`

---

## 一、線上站台與目前官方基準（`2026-11` 營收 / `2026Q3` 財報）

- **線上網站（GitHub Pages）**：https://manufacturer33.github.io/tw-six-indicators/
- **GitHub 儲存庫**：https://github.com/Manufacturer33/tw-six-indicators
- **GitHub Actions 自動排程**（`.github/workflows/refresh-data.yml`）：
  - 每月 **11 日、16 日 10:00（台灣時間）**：月營收與季報公布後自動抓資料、重新計分、重建 `site/` 並部署 Pages。
  - 每週日 **09:00（台灣時間）**：更新收盤價與本益比。
- **目前全市場基準數字（commit `cfe992f`）**：
  - 總家數：`1,996` 家（排除金融業 `40` 家）
  - 已完整計分（非金融）：**`1,872` 家**，全市場平均總分 **`1.80`**
  - 值得投資（`≧ 3.0` 無 `C`、未退步 `≧ 0.30`）：**`206` 檔**
  - 嚴格門檻（`≧ 3.2`）：**`103` 檔**
  - `2026E` 雙軸甜蜜點（`Z1+Z2`）：**`67` 檔**（`2330` 台積電為 `MID_TO_H`，未入列）
  - `2027E` 雙軸甜蜜點（`Z1+Z2`）：**`65` 檔**（`2330` 台積電為 `L_TO_MID`，已入列）
  - Ch.22 `INTANGIBLE_SURGE` 警示：**`63` 檔**（已完成 MOPS `ajax_t164sb03` 二階段核對，由原 `102` 檔降為 `63` 檔）

---

## 二、新 VM / 新對話 5 秒環境還原 SOP

```bash
# 1. 若尚未 clone 儲存庫，先 clone；若已存在則拉取最新
test -d /home/antigravity/tw-six-indicators || git clone https://github.com/Manufacturer33/tw-six-indicators.git /home/antigravity/tw-six-indicators

# 2. 從 Google Drive 下載並還原 10 年期資料庫與動態回測審計包（130.89 MB）
gdrive readonly download 1flmU6vxVdSRHy6PXu0EHWM-z1UJct1pF --out /tmp/tw_six_indicators_data_kit_20261229.tar.gz && \
tar -xzf /tmp/tw_six_indicators_data_kit_20261229.tar.gz -C /home/antigravity/tw-six-indicators/ && \
cp /home/antigravity/tw-six-indicators/site/data/scored_market.json /home/antigravity/tw-six-indicators/data/scored_market.json && \
rm -f /tmp/tw_six_indicators_data_kit_20261229.tar.gz

# 3. 確認單元測試全過
cd /home/antigravity/tw-six-indicators && \
python3 tests/test_book_examples.py && \
python3 tests/test_valuation_engine.py && \
node --check static/app.js && node --check static/api-shim.js
```

> **注意**：`gdrive` CLI 已遷移為巢狀命名空間，讀取／下載請用 `gdrive readonly ...`，上傳／更新請用 `gdrive mutate ...`。

### 資料包內含清單（`tw_six_indicators_data_kit_20261229.tar.gz`，ID：`1flmU6vxVdSRHy6PXu0EHWM-z1UJct1pF`）
- `data/tw_six_indicators.db`（11.5 MB）：最新全市場原始財報、月營收與 Ch.22 明細資料庫
- `data/backtest_10y.db`（24.8 MB）：10 年期基本面歷史資料庫
- `data/prices_10y.db`（429.5 MB）：10 年期日行情與還原股價資料庫（含 `TAIEX_TR`）
- `data/backtest_10y_results.json`：初版 10 年期回測結果
- `audits/audit_dynamic_valuation.py`：107 期動態月／季評估回測主程式
- `audits/audit_expost_valuation.py`：拆股一致化股價與年度 PE 建構模組
- `audits/audit_dynamic_valuation_results.json`：完整回測數據 JSON
- `audits/audit_dynamic_valuation_stdout.txt`：完整回測報告輸出

---

## 三、已定案系統規則與架構重點

1. **財務六大指標核心（原書 55/55 範例驗證通過）**
   - 1、2 月營收強制合併為單一觀測期（`01-02`）；2 月上旬僅公布 1 月營收時暫停更新。
   - 稅後淨利虧損減少防呆（淨利 `≦ 0` 強制記負值）；網龍 `AA-2` 優先序特例；低／零存貨免評改算 **5 項平均**。
   - 三道門檻：`平均 ≧ 3.00`、無任一 `C（0 分）`、未較上期退步 `≧ 0.30`；金融業排除，營建與 KY 股保留並提供篩選開關。
   - Ch.22–23 四項輔助排雷僅作警示不扣分；`INTANGIBLE_SURGE` 已啟用官方 MOPS `ajax_t164sb03` 二階段核對（`src/fetcher.py --verify-ch22`）。
2. **估價與五色「現價位置」分區（commit `8b76c1e`）**
   - 全面停用舊版易受區間寬度干擾的 `(P-L)/(H-L)` 位階百分比，統一改用**現價直接對照 L / M / H 的距離百分比**（`dist_l_pct` / `dist_m_pct` / `dist_h_pct`）。
   - 五區與門檻（`X = -20%`）：
     - `EXTREME_LOW`（橘黃 `遠低於L`）：`dist_l < -20%`
     - `BELOW_L`（淺藍 `低於L`）：`-20% ≦ dist_l < 0%`（Z1）
     - `L_TO_MID`（翠綠 `L～中線`）：`L ≦ P ≦ M`（Z2）
     - `MID_TO_H`（灰藍 `中線～H`）：`M < P ≦ H`（Z3）
     - `RERATING_OR_HOT`（粉紅 `超過H` 或 `超預期(>H)`）：`P > H`（Z4）
   - **`★ 雙軸甜蜜點（Z1+Z2）`**：同時滿足 `investable=True` AND `confidence=HIGH` AND `dist_l >= -20%` AND `P <= M`。
3. **跨年滾動保護與雙年度選股切換（commit `9e44f20`）**
   - 每年 **3/11**（1–2 月合併營收公告後）全站自動從 `2026E / 2027E` 滾動為 `2027E / 2028E`，不需改碼。
   - `src/scorer.py` 已補上 `max_comp_yr`（排除尚未有全年 EPS 的未結算年度，防止 1–3 月擠掉 5 年 PE 第 5 年樣本）與「非金融過半數申報」基準期別防呆。
   - `curr_horizon` 與 `next_horizon` 皆預先計算完整 `L/M/H`、`zone`、`confidence`、`sweet_spot`；**個股健診 / 多檔 PK / 全市場探索**三頁共用同一年度切換狀態，`src/server.py` 與 `static/api-shim.js` 支援 `val_horizon=curr|next` 且 16 組條件完全一致。
4. **互動式名詞速查（commits `2646d5f` / `cfe992f` + 講堂×世界擴充）**
   - 離線文件：[docs/glossary.md](glossary.md)（已新增第六部分《講堂 × 世界》財報心法與 10 年實證取捨）
   - 網站第 4 個分頁：**「名詞速查」**（即時搜尋、6 大分類切換、真實五色膠囊／標籤預覽、新手 3 步驟與快捷跳轉鈕）。
5. **《財務自由的講堂 × 世界》進階財報品質與流動性升級（2026-12-29）**
   - **原則**：六大指標原始分數、`55/55` 原書驗算、以及官方 `scored_market.json` 基準（`1,872` / `206` / `103` / `67` / `65`）**完全不變**。
   - **官方免費資料擴充**（`src/fetcher.py --enrich-books`，不覆蓋既有收盤價）：
     - `mopsfin /compare/data`：`AccountsReceivableTurnover`、`AccountsReceivableTurnoverDay`、`FinancingCashflow`、`DebtRatio`
     - `mopsfin /compare/report`（`BalanceSheet`，`batch_size=35` 追蹤重複 `會計科目` 表頭）：現金（含約當＋流動金融資產）、**正港有息金融負債（排除 IFRS 16 租賃負債）**、總資產、總負債
     - Yahoo `chart`（`interval=1d`）：`first_trade_date`、`avg_vol_20d_lots`、`avg_turnover_20d_m`
   - **新增 4 項輔助排雷警示**（獨立 `code`，不影響既有 `fcf_clean` / `sweet_spot`）：
     - `CAPITAL_DILUTION_3Y`（3 年股本膨脹 `> 15%`，補足 1 年版漏網的 `178` 檔）
     - `AR_TURNOVER_SLUMP`（應收週轉連 2 季累計下滑 `≧ 20%`，現況 `133` 檔）
     - `PAPER_PROFIT_OCF`（近 4 季淨利 `> 0` 且 `OCF ≦ 0`，取代重複的 `CASH_DEPRECIATION_CHECK`，現況 `283` 檔）
     - `DEBT_FINANCED_BURN`（近 4 季 `OCF ≦ 0`、`FCF < 0` 且 `FinCF > 0`，現況 `380` 檔）
   - **全市場選配篩選與欄位**（預設不啟用，`server.py` 與 `api-shim.js` 1:1 對齊）：`市值(億)`、`20日均量` 欄位／排序／篩選、「近3年零股本膨脹」、「排除新股(`<2年`)」。
   - **6863 提示**：個股健診 `5Y/3Y` PE 切換旁，未滿 4 年完整年度自動顯示 `5Y/3Y 樣本相同（3年）` 膠囊。

---

## 四、2018–2026 動態回測關鍵基準與已否決清單（防重複實驗）

> 評估任何新策略想法或參數調整前，必先查閱 `quant-critical-audit` 技能並與以下基準做反事實 A/B 對照（**看報酬、PF、MAE、MDD、MAR，不單看勝率**）。

- **樣本**：107 個月度檢查點（`2018-01 ～ 2026-11`，OOS `2021-01 ～ 2026-11`），扣台股來回稅費 `0.671%`（買 `0.1855%`、賣 `0.4855%`）。
- **基準對照（淨報酬 / MDD / MAR）**：
  - OOS `2021–26`：`TAIEX_TR`（含息大盤）CAGR **`+23.49%`** / MDD `-28.47%` / MAR `0.82`；`EW_Mkt`（非金融等權）CAGR **`+14.99%`** / MDD `-28.85%` / MAR `0.52`。
  - OOS `2021–26`：`M3Q BASE All>=3.0`（無估值濾網季換倉）CAGR **`+18.26%`** / MDD `-30.00%` / MAR `0.61`。
  - OOS `2021–26`：`M3Q M2A Z1+Z2 enter, buf hold`（甜蜜點進場＋動態緩衝續抱，季換倉）CAGR **`+21.42%`** / MDD **`-26.78%`** / MAR **`0.80`**。
  - Full `2018–26`：`TAIEX_TR` `+21.35%`（MDD `-28.55%`）；`EW_Mkt` `+13.14%`（MDD `-28.85%`）；`M3Q BASE` `+14.25%`（MAR `0.48`）；`M3Q M2A Z1+Z2, buf hold` `+13.92%`（MDD `-28.11%`、MAR `0.50`）。
- **已驗證現象／已否決規則**：
  - **✅ 動態緩衝續抱優於機械式月重篩**：漲離便宜區即機械賣飛（`M1 Z1+Z2`）OOS 年化僅 `+11.16%`，遠遜於 `M3Q` 動態續抱 `+21.42%`。
  - **❌ 過熱機械停利出場（`M2B TP>H noBeat`）**：把 OOS 年化由 `+20.60%` 壓低至 `+15.79%`，不採用。
  - **❌ 兩個陷阱區機械持有（`-49%～-59%` 回撤來源）**：
    - `Z0 EXTREME_LOW`（`dist_L < -20%`）：Next-Q IS/OOS `αEW` 皆負（`-1.24% / -1.19%`）；Full `2018–26` 機械月換 CAGR `+1.72%`、MDD **`-48.72%`**。
    - `Z4 NO_BEAT`（超過 H 無驚喜）：Next-Q `αEW -0.51%`；OOS CAGR `+3.73%`、MDD **`-59.04%`**（平均僅 4–5 檔，集中度高）。
  - **⚠️ 誠實提醒**：`dist_L < -20%` 的 `+1M` OOS 邊際接近 0（`αEW +0.02%`），負超額主要出現在 Next-Q / +3M；門檻係選自 `15%～50%` 平原。
  - **✅ 年度切換季節性實證（`M3Q` 107 期對照）**：
    - 全年用「當年度預估」：OOS CAGR `+22.30%` / MDD `-27.06%` / MAR `0.82`。
    - 全年用「明年展望」：OOS CAGR `+21.34%` / MDD `-31.03%` / MAR `0.69`（Q1/Q2 外推過早導致回撤擴大 ~4%）。
    - **12～3 月用「明年展望」、4～11 月用「當年度」**：OOS CAGR **`+23.55%`** / MDD **`-27.21%`** / MAR **`0.87`**。
  - **《財務自由的講堂 × 世界》10 年實證審計（`audits/audit_freedom_books_10y.py`）**：
    - **❌ 建中生高價股（Top 30%–40% 股價）**：Full `+1.64%` / MDD **`-78.02%`** / MAR `0.02`（OOS `+9.45%` / MDD `-57.05%`），嚴格否決。
    - **❌ 強制 `OCF/NI ≧ 100%`**：IS `-1.47%` / OOS `+18.34%` / MDD `-28.46%`（MAR `0.64`），雙輸基準，改為警示不設硬門檻。
    - **❌ 單季 AR 週轉驟降 `≧ 20%`**：受出貨旺季扭曲（OOS Next-Q Mean `+9.19%` / `αEW +5.48%`），修正為**連 2 季累計下滑 `≧ 20%`**（OOS `αEW -2.09%` / 勝率 `41.6%`）。
    - **⚠️ 強制市值 `≧ 50 億` 或均量 `≧ 300 張`**：OOS MDD 擴大至 `-30.94%` / `-34.33%`（MAR `0.73` / `0.65`），僅作選配篩選。
    - **✅ 3 年零股本膨脹（`≦ 0.5%`）**：疊加 Z1+Z2 OOS **`+29.18%`** / MDD `-28.83%` / MAR **`1.01`**（Full `+18.47%` / MAR `0.64`）；`> 25%` 膨脹族群 IS `αEW -3.41%` / OOS `-0.24%`。已新增 `CAPITAL_DILUTION_3Y` 警示與「近3年零股本膨脹」選配按鈕。
    - **✅ 上市未滿 2 年避險**：IS 疊加 Z1+Z2 `+7.29%` / MDD `-11.45%` / MAR `0.64`；已提供「排除新股(`<2年`)」選配按鈕與個股黃色提醒標籤。
  - **系統誠實定位**：這是幫主動選股者打敗**等權重市場平均**、並避開嚴重估值陷阱的濾網與續抱框架，**並非**在集中權值牛市中打敗 0050／加權報酬指數的聖杯。

---

## 五、Google Drive 雲端資源 ID 對照表

| 資源名稱 | Drive ID | 說明 |
|---|---|---|
| 原始書頁照片資料夾（黃國華） | `1ohNKrYZrfI3hDs0O8tfg4PVMPTqbvPY3` | 160 張原書照片（p.05～p.164） |
| 電子書與專案備份資料夾 | `1pFFS5VIeYdE_g16D1I3PTkqmHdsgAqSN` | 本專案雲端備份根資料夾 |
| 10 年資料庫與回測審計包 | `1flmU6vxVdSRHy6PXu0EHWM-z1UJct1pF` | `tw_six_indicators_data_kit_20261229.tar.gz`（130.89 MB） |
| 跨對話銜接手冊雲端副本 | `1eUFkBrblmQNN2FzXHIYpuTMY_YLfO698` | `格局_跨對話銜接與雲端備份手冊.md` |
| 電子書 EPUB / PDF / MD | `1LsdgjmzksLfQC-GoZLzOAUc-ZyMo1_7Z` / `1e3c2XiyxwI_oM5_OTj3qPa8jvt9JXgJ-` / `1d6LWenGl2VcE3xcOw37kGQ_1XlqdLD6d` | 含 11 張曲面拉直校準 `figures/`（`1sxJRj7tvc3cjjlfmAnZOfJYmzNV056Fz`） |

---

## 六、待接續事項（下個對話框優先事項）

1. **Google Sheets 進場點代填追蹤表**：使用者預計在對話中回報進場價與張數，由 AI 自動帶入六大指標總分、估價年度、`L/M/H` 區間與現價／未實現損益公式寫入 Google 試算表。**新對話框請先連線 `gsheets` 外掛**，並確認要使用既有試算表還是新建一份追蹤表。
2. ~~**選做 UI 小提示**~~（✅ 已於 2026-12-29 完成）：掛牌未滿 4 個完整年度的股票（如 `6863`）在近 5 年 / 近 3 年 PE 切換按鈕旁顯示 `5Y/3Y 樣本相同（3年）` 提示膠囊。

---

## 七、開新對話框一鍵貼上開場白

```text
接續 tw-six-indicators（格局：財務六大指標）專案。請先讀取 `tw-six-indicators` skill 與 GitHub repo `/home/antigravity/tw-six-indicators/docs/HANDOFF.md`（若本機沒有 10 年期資料庫與回測包，再依手冊從 Drive ID `1flmU6vxVdSRHy6PXu0EHWM-z1UJct1pF` 還原）。我想接著處理：[在這裡填你要做的事，例如：連上 Google Sheets 幫我建立／填寫進場點追蹤表]
```

