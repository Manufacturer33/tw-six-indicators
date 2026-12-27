"""
Full-market official Taiwan stock data pipeline (MOPS + TWSE + MIS).
Fetches and normalizes:
  1. Listed (TWSE/sii) & OTC (TPEx/otc) company master, industry classification, and latest prices/P/E.
  2. Monthly consolidated operating revenues (24 months: 2024/12 – 2026/11) from MOPS t21sc03.
  3. Single-quarter financial series (2023Q1 – 2026Q3) from official MOPS mopsfin.twse.com.tw.
  4. Parent net income, non-operating income, pre-tax income, and balance sheet items from MOPS ajax_t163sb04 / sb05.
Persists raw metadata + normalized SQLite tables in data/tw_six_indicators.db.
"""

import concurrent.futures
import datetime as dt
import json
import os
import re
import sqlite3
import statistics
import sys
import threading
import time
from typing import Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
RAW_DIR = os.path.join(DATA_DIR, "raw")
DB_PATH = os.path.join(DATA_DIR, "tw_six_indicators.db")

TWSE_IND_MAP = {
    "01": "水泥工業", "02": "食品工業", "03": "塑膠工業", "04": "紡織纖維",
    "05": "電機機械", "06": "電器電纜", "08": "玻璃陶瓷", "09": "造紙工業",
    "10": "鋼鐵工業", "11": "橡膠工業", "12": "汽車工業", "13": "電子工業",
    "14": "建材營造業", "15": "航運業", "16": "觀光餐旅", "17": "金融保險業",
    "18": "貿易百貨業", "19": "綜合", "20": "其他業", "21": "化學工業",
    "22": "生技醫療業", "23": "油電燃氣業", "24": "半導體業", "25": "電腦及週邊設備業",
    "26": "光電業", "27": "通信網路業", "28": "電子零組件業", "29": "電子通路業",
    "30": "資訊服務業", "31": "其他電子業", "32": "文化創意業", "33": "農業科技業",
    "34": "電子商務", "35": "綠能環保", "36": "數位雲端", "37": "運動休閒",
    "38": "居家生活", "80": "管理股票",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
}


def parse_num(val: Optional[str]) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().replace(",", "").replace(" ", "")
    if s in ("", "-", "--", "---", "N/A", "NA", "不適用", "null", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS fetch_meta (
            source_key TEXT PRIMARY KEY,
            fetched_at TEXT,
            record_count INTEGER,
            notes TEXT
        );
        CREATE TABLE IF NOT EXISTS companies (
            stock_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            market TEXT NOT NULL,         -- 'twse' or 'tpex'
            industry TEXT NOT NULL,
            is_financial INTEGER NOT NULL DEFAULT 0,
            is_construction INTEGER NOT NULL DEFAULT 0,
            is_ky INTEGER NOT NULL DEFAULT 0,
            close_price REAL,
            price_date TEXT,
            twse_pe REAL
        );
        CREATE TABLE IF NOT EXISTS monthly_revenues (
            stock_id TEXT NOT NULL,
            ym TEXT NOT NULL,             -- 'YYYY-MM'
            rev_curr REAL,                -- 當月營收 (仟元)
            rev_prev_yr REAL,             -- 去年同月營收 (仟元)
            yoy_pct REAL,                 -- 單月年增率 (%)
            cum_rev_curr REAL,            -- 當月累計營收 (仟元)
            cum_rev_prev_yr REAL,         -- 去年累計營收 (仟元)
            cum_yoy_pct REAL,             -- 累計年增率 (%)
            PRIMARY KEY (stock_id, ym)
        );
        CREATE TABLE IF NOT EXISTS quarterly_financials (
            stock_id TEXT NOT NULL,
            yq TEXT NOT NULL,             -- 'YYYYQ1'..'YYYYQ4'
            revenue REAL,                 -- 單季營業收入 (仟元)
            gross_profit REAL,            -- 單季營業毛利 (仟元)
            cogs REAL,                    -- 單季營業成本 (仟元)
            op_income REAL,               -- 單季營業利益 (仟元)
            op_margin REAL,               -- 單季營業利益率 (%)
            non_op_income REAL,           -- 單季營業外收支 (仟元)
            pretax_income REAL,           -- 單季稅前淨利 (仟元)
            net_income REAL,              -- 單季歸屬母公司稅後淨利 (仟元)
            ni_yoy_pct REAL,              -- 單季稅後淨利年增率 (%)
            eps REAL,                     -- 單季基本每股盈餘 (元)
            inv_turnover REAL,            -- 單季存貨週轉率 (次)
            op_cashflow REAL,             -- 單季營業活動淨現金流 (仟元)
            inv_cashflow REAL,            -- 單季投資活動淨現金流 (仟元)
            fcf REAL,                     -- 單季自由現金流 = op_cashflow + inv_cashflow (仟元)
            common_stock REAL,            -- 股本 (仟元)
            noncurrent_assets REAL,       -- 非流動資產 (仟元)
            noncurrent_liab REAL,         -- 非流動負債 (仟元)
            total_equity REAL,            -- 權益總計 (仟元)
            lt_capital_ppe_ratio REAL,    -- 長期資金佔不動產廠房設備比 (%)
            bs_intangible REAL,           -- 無形資產（含商譽）(仟元)
            bs_lt_equity_inv REAL,        -- 非流動權益型投資合計 (仟元)
            bs_amortized_nc REAL,         -- 按攤銷後成本衡量之金融資產－非流動 (仟元)
            bs_detail_checked INTEGER DEFAULT 0,
            PRIMARY KEY (stock_id, yq)
        );
        CREATE TABLE IF NOT EXISTS annual_valuation_history (
            stock_id TEXT NOT NULL,
            year INTEGER NOT NULL,
            eps REAL,
            high_price REAL,
            low_price REAL,
            is_ytd INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (stock_id, year)
        );
        CREATE TABLE IF NOT EXISTS checkpoint_prices (
            stock_id TEXT NOT NULL,
            ym TEXT NOT NULL,
            close_price REAL,
            ref_date TEXT,
            PRIMARY KEY (stock_id, ym)
        );
        """
    )
    existing_cols = {r[1] for r in conn.execute("PRAGMA table_info(quarterly_financials)").fetchall()}
    for col_name, col_def in (
        ("bs_intangible", "REAL"),
        ("bs_lt_equity_inv", "REAL"),
        ("bs_amortized_nc", "REAL"),
        ("bs_detail_checked", "INTEGER DEFAULT 0"),
    ):
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE quarterly_financials ADD COLUMN {col_name} {col_def}")
    conn.commit()


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(HEADERS)
    adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16, max_retries=3)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


def fetch_industry_and_twse_prices(s: requests.Session) -> Tuple[Dict[str, dict], Dict[str, dict]]:
    """Fetch industry classification from FinMind + TWSE t187ap03_L, and TWSE prices/PE."""
    ind_info: Dict[str, dict] = {}
    try:
        r = s.get("https://api.finmindtrade.com/api/v4/data", params={"dataset": "TaiwanStockInfo"}, timeout=20)
        for row in r.json().get("data", []):
            sid = str(row.get("stock_id", "")).strip()
            tp = row.get("type", "")
            if re.fullmatch(r"[1-9]\d{3}", sid) and tp in ("twse", "tpex"):
                cat = str(row.get("industry_category", "")).strip()
                if cat in ("電子工業", "其他", "") and sid in ind_info:
                    continue
                ind_info[sid] = {
                    "name": str(row.get("stock_name", "")).strip(),
                    "market": tp,
                    "industry": cat or "其他業",
                }
    except Exception as e:
        print(f"[warn] FinMind TaiwanStockInfo fallback warning: {e}", flush=True)

    # Override TWSE official industry codes from t187ap03_L
    try:
        r_twse = s.get("https://openapi.twse.com.tw/v1/opendata/t187ap03_L", timeout=20)
        for row in r_twse.json():
            sid = str(row.get("公司代號", "")).strip()
            if re.fullmatch(r"[1-9]\d{3}", sid):
                code = str(row.get("產業別", "")).strip().zfill(2)
                ind_name = TWSE_IND_MAP.get(code, "其他業")
                nm = str(row.get("公司簡稱", "")).strip()
                ind_info[sid] = {"name": nm, "market": "twse", "industry": ind_name}
    except Exception as e:
        print(f"[warn] t187ap03_L warning: {e}", flush=True)

    prices: Dict[str, dict] = {}
    try:
        for row in s.get("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", timeout=20).json():
            sid = str(row.get("Code", "")).strip()
            if re.fullmatch(r"[1-9]\d{3}", sid):
                cp = parse_num(row.get("ClosingPrice"))
                dt_str = str(row.get("Date", "")).strip()
                if len(dt_str) == 7 and dt_str.isdigit():
                    yr = int(dt_str[:3]) + 1911
                    dt_str = f"{yr}-{dt_str[3:5]}-{dt_str[5:7]}"
                prices[sid] = {"close_price": cp, "price_date": dt_str, "twse_pe": None}
        for row in s.get("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL", timeout=20).json():
            sid = str(row.get("Code", "")).strip()
            if sid in prices:
                prices[sid]["twse_pe"] = parse_num(row.get("PEratio"))
    except Exception as e:
        print(f"[warn] TWSE price fetch warning: {e}", flush=True)

    return ind_info, prices


def fetch_otc_prices_via_mis(s: requests.Session, otc_codes: List[str], prices: Dict[str, dict]) -> None:
    """Fetch TPEx (OTC) latest closing prices via official mis.twse.com.tw batch feed."""
    missing = [c for c in otc_codes if c not in prices or prices[c].get("close_price") is None]
    print(f"Fetching MIS quotes for {len(missing)} OTC companies...", flush=True)
    chunk_size = 70
    for i in range(0, len(missing), chunk_size):
        chunk = missing[i : i + chunk_size]
        ex_ch = "|".join(f"otc_{c}.tw" for c in chunk)
        try:
            r = s.get(f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch={ex_ch}", timeout=12)
            for item in r.json().get("msgArray", []):
                cid = str(item.get("c", "")).strip()
                if not cid:
                    continue
                px = parse_num(item.get("z"))
                if px is None:
                    px = parse_num(item.get("y"))  # previous close when no trade tick right now
                if px is None:
                    # fallback best bid / ask midpoint
                    b_str = str(item.get("b", "")).split("_")[0]
                    a_str = str(item.get("a", "")).split("_")[0]
                    px = parse_num(b_str) or parse_num(a_str)
                d_raw = str(item.get("d", "")).strip()
                d_fmt = f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}" if len(d_raw) == 8 else None
                if px is not None:
                    prices[cid] = {"close_price": px, "price_date": d_fmt, "twse_pe": None}
        except Exception as e:
            print(f"[warn] MIS chunk {i} error: {e}", flush=True)
        time.sleep(0.12)


def fetch_one_monthly_file(args: Tuple[int, int, str, str]) -> Tuple[int, int, str, str, List[tuple]]:
    west_yr, month, mkt, sfx = args
    roc_yr = west_yr - 1911
    ym = f"{west_yr:04d}-{month:02d}"
    url = f"https://mopsov.twse.com.tw/nas/t21/{mkt}/t21sc03_{roc_yr}_{month}_{sfx}.html"
    s = make_session()
    for attempt in range(3):
        try:
            r = s.get(url, timeout=20)
            if r.status_code == 404:
                return (west_yr, month, mkt, sfx, [])
            r.raise_for_status()
            txt = r.content.decode("big5", errors="ignore")
            soup = BeautifulSoup(txt, "lxml")
            out = []
            for tr in soup.find_all("tr"):
                cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
                if len(cells) >= 10 and re.fullmatch(r"[1-9]\d{3}", cells[0]):
                    sid = cells[0]
                    nm = cells[1]
                    rev_curr = parse_num(cells[2])
                    rev_prev_yr = parse_num(cells[4])
                    yoy_pct = parse_num(cells[6])
                    cum_curr = parse_num(cells[7])
                    cum_prev = parse_num(cells[8])
                    cum_yoy = parse_num(cells[9])
                    out.append((sid, nm, mkt, sfx == "1", ym, rev_curr, rev_prev_yr, yoy_pct, cum_curr, cum_prev, cum_yoy))
            return (west_yr, month, mkt, sfx, out)
        except Exception:
            time.sleep(0.6 * (attempt + 1))
    return (west_yr, month, mkt, sfx, [])


def fetch_mops_quarterly_table(ep: str, roc_yr: int, season: int, mkt: str) -> List[Tuple[int, List[str], List[List[str]]]]:
    """Fetch ajax_t163sb04 or ajax_t163sb05 and return [(table_idx, headers, rows)]."""
    url = f"https://mopsov.twse.com.tw/mops/web/{ep}"
    s = make_session()
    payload = {
        "encodeURIComponent": "1",
        "step": "1",
        "firstin": "1",
        "off": "1",
        "isQuery": "Y",
        "TYPEK": mkt,
        "year": str(roc_yr),
        "season": f"{season:02d}",
    }
    for attempt in range(3):
        try:
            r = s.post(url, data=payload, timeout=30)
            r.raise_for_status()
            soup = BeautifulSoup(r.text, "lxml")
            parsed_tables = []
            for idx, tbl in enumerate(soup.find_all("table")):
                trs = tbl.find_all("tr")
                if len(trs) < 2:
                    continue
                hdrs = [th.get_text(strip=True) for th in trs[0].find_all(["th", "td"])]
                if not hdrs or "公司代號" not in hdrs[0]:
                    continue
                data_rows = []
                for tr in trs[1:]:
                    cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
                    if len(cells) >= 5 and re.fullmatch(r"[1-9]\d{3}", cells[0]):
                        data_rows.append(cells)
                if data_rows:
                    parsed_tables.append((idx, hdrs, data_rows))
            return parsed_tables
        except Exception:
            time.sleep(0.8 * (attempt + 1))
    return []


def fetch_mopsfin_metric_all(
    s: requests.Session,
    item_name: str,
    all_codes: List[str],
    min_yq: str = "2023Q1",
    mops_ind_out: Optional[Dict[str, str]] = None,
) -> Dict[Tuple[str, str], float]:
    """Batch-fetch a single-quarter metric across all companies from official mopsfin.twse.com.tw."""
    results: Dict[Tuple[str, str], float] = {}
    batch_size = 180
    for i in range(0, len(all_codes), batch_size):
        chunk = all_codes[i : i + batch_size]
        payload = [
            ("compareItem", item_name),
            ("quarter", "true"),
            ("ys", "0"),
            ("bcodeAvg", "false"),
            ("companyAvg", "false"),
        ] + [("companyId", c) for c in chunk]
        for attempt in range(3):
            try:
                r = s.post("https://mopsfin.twse.com.tw/compare/data", data=payload, timeout=25)
                r.raise_for_status()
                j = r.json()
                xaxis = j.get("xaxisList", [])
                checked = j.get("checkedNameList", [])
                gdata = j.get("graphData", [])
                label_to_id = {}
                for entry in checked:
                    ent = str(entry).strip()
                    # Format: '2330 台積電 (上市半導體業)' or '8069 元太 (上櫃光電業)'
                    m = re.match(r"^(\d{4})\s+(.+?)(?:\s*\((?:上市|上櫃|興櫃|公開發行)?([^)]*)\))?$", ent)
                    if m:
                        cid, sname, ind_lbl = m.group(1), m.group(2).strip(), (m.group(3) or "").strip()
                        label_to_id[sname] = cid
                        label_to_id[ent] = cid
                        if mops_ind_out is not None and ind_lbl:
                            mops_ind_out[cid] = ind_lbl
                for series in gdata:
                    lbl = str(series.get("label", "")).strip()
                    sid = label_to_id.get(lbl)
                    if not sid and re.match(r"^\d{4}", lbl):
                        sid = lbl[:4]
                    if not sid:
                        continue
                    for pt in series.get("data", []):
                        if not pt or len(pt) < 2:
                            continue
                        x_idx, val = pt[0], pt[1]
                        if val is None or x_idx >= len(xaxis):
                            continue
                        yq = str(xaxis[x_idx]).strip()
                        if yq >= min_yq:
                            try:
                                results[(sid, yq)] = float(val)
                            except (TypeError, ValueError):
                                pass
                break
            except Exception as e:
                if attempt == 2:
                    print(f"[warn] mopsfin {item_name} batch {i} failed: {e}", flush=True)
                time.sleep(0.7 * (attempt + 1))
    return results


def _compute_date_windows(today: Optional[dt.date] = None) -> dict:
    if today is None:
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()

    # 24 consecutive months ending at the previous calendar month
    end_y, end_m = today.year, today.month - 1
    if end_m == 0:
        end_y -= 1
        end_m = 12
    months_to_fetch = []
    y, m = end_y, end_m
    for _ in range(24):
        months_to_fetch.append((y, m))
        m -= 1
        if m == 0:
            y -= 1
            m = 12
    months_to_fetch.reverse()
    active_cutoff_ym = f"{months_to_fetch[-3][0]}-{months_to_fetch[-3][1]:02d}"

    # Latest published quarter based on Taiwan filing deadlines
    md = (today.month, today.day)
    if md <= (3, 31):
        lat_yr, lat_q = today.year - 1, 3
    elif md <= (5, 15):
        lat_yr, lat_q = today.year - 1, 4
    elif md <= (8, 14):
        lat_yr, lat_q = today.year, 1
    elif md <= (11, 14):
        lat_yr, lat_q = today.year, 2
    else:
        lat_yr, lat_q = today.year, 3

    start_yr = lat_yr - 3
    all_yqs = [
        f"{yr}Q{q}"
        for yr in range(start_yr, lat_yr + 1)
        for q in (1, 2, 3, 4)
        if (yr, q) <= (lat_yr, lat_q)
    ]
    quarters_mops = [
        (yr - 1911, q)
        for yr in range(lat_yr - 2, lat_yr + 1)
        for q in (1, 2, 3, 4)
        if (yr, q) <= (lat_yr, lat_q)
    ]
    bs_quarters = [(lat_yr - 1912, lat_q), (lat_yr - 1911, lat_q)]

    return {
        "months_to_fetch": months_to_fetch,
        "active_cutoff_ym": active_cutoff_ym,
        "lat_yr": lat_yr,
        "lat_q": lat_q,
        "start_yr": start_yr,
        "all_yqs": all_yqs,
        "quarters_mops": quarters_mops,
        "bs_quarters": bs_quarters,
    }


def main():
    t0 = time.time()
    os.makedirs(RAW_DIR, exist_ok=True)
    win = _compute_date_windows()
    months_to_fetch = win["months_to_fetch"]
    active_cutoff_ym = win["active_cutoff_ym"]
    lat_yr, lat_q = win["lat_yr"], win["lat_q"]
    lat_roc_yr = lat_yr - 1911
    start_yq = f"{win['start_yr']}Q1"
    all_yqs = win["all_yqs"]
    quarters_mops = win["quarters_mops"]
    bs_quarters = win["bs_quarters"]
    ym_start = f"{months_to_fetch[0][0]}-{months_to_fetch[0][1]:02d}"
    ym_end = f"{months_to_fetch[-1][0]}-{months_to_fetch[-1][1]:02d}"

    conn = sqlite3.connect(DB_PATH)
    init_db(conn)
    s = make_session()

    print("1/5 Fetching industry metadata & TWSE latest prices...", flush=True)
    ind_info, prices = fetch_industry_and_twse_prices(s)

    print(f"2/5 Fetching 24 months of MOPS monthly consolidated revenues ({ym_start} – {ym_end})...", flush=True)
    tasks = [(yr, m, mkt, sfx) for (yr, m) in months_to_fetch for mkt in ("sii", "otc") for sfx in ("0", "1")]

    active_companies: Dict[str, dict] = {}
    rev_rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for yr, m, mkt, sfx, rows in ex.map(fetch_one_monthly_file, tasks):
            for (sid, nm, mk, is_ky, ym, rc, rp, yoy, cc, cp, cyoy) in rows:
                rev_rows.append((sid, ym, rc, rp, yoy, cc, cp, cyoy))
                if ym >= active_cutoff_ym:
                    market_type = "twse" if mk == "sii" else "tpex"
                    info = ind_info.get(sid, {})
                    ind_cat = info.get("industry") or "其他業"
                    active_companies[sid] = {
                        "stock_id": sid,
                        "name": nm or info.get("name") or sid,
                        "market": market_type,
                        "industry": ind_cat,
                        "is_ky": 1 if (is_ky or "-KY" in nm.upper() or "KY" in nm.upper()) else 0,
                        "is_financial": 1 if ("金融" in ind_cat or "銀行" in nm or "金控" in nm or "保險" in ind_cat) else 0,
                        "is_construction": 1 if ("建材營造" in ind_cat or "營建" in ind_cat) else 0,
                    }

    conn.executemany(
        """
        INSERT OR REPLACE INTO monthly_revenues
        (stock_id, ym, rev_curr, rev_prev_yr, yoy_pct, cum_rev_curr, cum_rev_prev_yr, cum_yoy_pct)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rev_rows,
    )
    conn.commit()
    print(f"   Stored {len(rev_rows):,} monthly revenue records across {len(active_companies):,} active companies.", flush=True)

    print(f"3/5 Fetching MOPS ajax_t163sb04 (Income Statement YTD -> Single Quarter) & ajax_t163sb05 ({quarters_mops[0][0]}Q{quarters_mops[0][1]}..{lat_roc_yr}Q{lat_q})...", flush=True)
    sb04_jobs = [(yr, q, mkt) for (yr, q) in quarters_mops for mkt in ("sii", "otc")]

    ytd_is: Dict[Tuple[str, int, int], dict] = {}
    financial_table_codes = set()

    def _job_sb04(arg):
        yr, q, mkt = arg
        return (yr, q, mkt, fetch_mops_quarterly_table("ajax_t163sb04", yr, q, mkt))

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for yr, q, mkt, tbls in ex.map(_job_sb04, sb04_jobs):
            for t_idx, hdrs, drows in tbls:
                # Detect financial-sector specific tables (Banking/FHC/Insurance/Securities have 利息淨收益 / 淨收益 instead of 營業毛利)
                hdr_join = "|".join(hdrs)
                is_fin_tbl = ("利息淨收益" in hdr_join or "保險服務結果" in hdr_join or "手續費及佣金" in hdr_join) and ("營業成本" not in hdr_join)

                def find_col(keywords, exclude=()):
                    for ci, h in enumerate(hdrs):
                        if any(k in h for k in keywords) and not any(ek in h for ek in exclude):
                            return ci
                    return None

                c_rev = find_col(["營業收入", "淨收益", "收入合計"])
                c_cogs = find_col(["營業成本"])
                c_gp = find_col(["營業毛利（毛損）淨額", "營業毛利（毛損）"])
                c_op = find_col(["營業利益（損失）"])
                c_nonop = find_col(["營業外收入及支出", "營業外損益"])
                c_pre = find_col(["稅前淨利（淨損）", "繼續營業單位稅前"])
                c_pni = find_col(["淨利（淨損）歸屬於母公司業主"], exclude=["綜合損益"])
                c_ni_fallback = find_col(["本期淨利（淨損）", "本期稅後淨利"])
                c_eps = find_col(["基本每股盈餘"])

                for row in drows:
                    sid = row[0]
                    nm = row[1]
                    if is_fin_tbl:
                        financial_table_codes.add(sid)
                    if sid not in active_companies and yr == lat_roc_yr and q == lat_q:
                        info = ind_info.get(sid, {})
                        ind_cat = info.get("industry") or ("金融保險業" if is_fin_tbl else "其他業")
                        active_companies[sid] = {
                            "stock_id": sid,
                            "name": nm or info.get("name") or sid,
                            "market": "twse" if mkt == "sii" else "tpex",
                            "industry": ind_cat,
                            "is_ky": 1 if "-KY" in nm.upper() else 0,
                            "is_financial": 1 if (is_fin_tbl or "金融" in ind_cat) else 0,
                            "is_construction": 1 if "建材營造" in ind_cat else 0,
                        }

                    def gval(ci):
                        return parse_num(row[ci]) if (ci is not None and ci < len(row)) else None

                    pni = gval(c_pni)
                    if pni is None:
                        pni = gval(c_ni_fallback)
                    ytd_is[(sid, yr + 1911, q)] = {
                        "rev": gval(c_rev),
                        "cogs": gval(c_cogs),
                        "gp": gval(c_gp),
                        "op": gval(c_op),
                        "nonop": gval(c_nonop),
                        "pre": gval(c_pre),
                        "pni": pni,
                        "eps": gval(c_eps),
                    }

    for sid in financial_table_codes:
        if sid in active_companies:
            active_companies[sid]["is_financial"] = 1
            if active_companies[sid]["industry"] == "其他業":
                active_companies[sid]["industry"] = "金融保險業"

    # De-cumulate ytd_is into single_q_is
    single_q_is: Dict[Tuple[str, str], dict] = {}
    for (sid, wy, q), cur in ytd_is.items():
        yq = f"{wy}Q{q}"
        if q == 1:
            single_q_is[(sid, yq)] = dict(cur)
        else:
            prev = ytd_is.get((sid, wy, q - 1))
            if prev:
                sq = {}
                for k in ("rev", "cogs", "gp", "op", "nonop", "pre", "pni", "eps"):
                    if cur.get(k) is not None and prev.get(k) is not None:
                        sq[k] = round(cur[k] - prev[k], 4)
                    else:
                        sq[k] = None
                single_q_is[(sid, yq)] = sq

    # Fetch Balance Sheet ajax_t163sb05 for latest quarter and prior-year same quarter
    bs_map: Dict[Tuple[str, str], dict] = {}
    for roc_yr, q in bs_quarters:
        yq = f"{roc_yr + 1911}Q{q}"
        for mkt in ("sii", "otc"):
            for _, hdrs, drows in fetch_mops_quarterly_table("ajax_t163sb05", roc_yr, q, mkt):
                def fcol(kws):
                    for ci, h in enumerate(hdrs):
                        if any(k == h or k in h for k in kws):
                            return ci
                    return None
                c_nca = fcol(["非流動資產"])
                c_ncl = fcol(["非流動負債"])
                c_cap = fcol(["股本"])
                c_eq = fcol(["權益總計", "權益總額", "歸屬於母公司業主之權益合計"])
                for row in drows:
                    sid = row[0]
                    bs_map[(sid, yq)] = {
                        "nca": parse_num(row[c_nca]) if (c_nca is not None and c_nca < len(row)) else None,
                        "ncl": parse_num(row[c_ncl]) if (c_ncl is not None and c_ncl < len(row)) else None,
                        "cap": parse_num(row[c_cap]) if (c_cap is not None and c_cap < len(row)) else None,
                        "eq": parse_num(row[c_eq]) if (c_eq is not None and c_eq < len(row)) else None,
                    }

    all_codes = sorted(active_companies.keys())
    print(f"4/5 Batch-fetching 12 quarterly series from official mopsfin.twse.com.tw for {len(all_codes)} companies...", flush=True)
    mopsfin_items = [
        "Revenue",
        "GrossProfit",
        "OperatingIncome",
        "NetProfit",
        "EPS",
        "CommonStock",
        "OperatingMargin",
        "NetProfitYOY",
        "InventoryTurnover",
        "OperatingCashflow",
        "InvestingCashflow",
        "LongTermLiabilitiesRatio",
    ]
    hist5_start_yq = f"{lat_yr - 6}Q1"
    mf_data: Dict[str, Dict[Tuple[str, str], float]] = {}
    mops_ind_map: Dict[str, str] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        fut_map = {
            ex.submit(
                fetch_mopsfin_metric_all,
                make_session(),
                it,
                all_codes,
                hist5_start_yq if it in ("EPS", "NetProfit") else start_yq,
                mops_ind_map if it == "Revenue" else None,
            ): it
            for it in mopsfin_items
        }
        for fut in concurrent.futures.as_completed(fut_map):
            it = fut_map[fut]
            mf_data[it] = fut.result()
            print(f"   mopsfin {it:24s}: {len(mf_data[it]):,} company-quarter points", flush=True)

    for sid, ind_lbl in mops_ind_map.items():
        if sid in active_companies and ind_lbl:
            active_companies[sid]["industry"] = ind_lbl
            if "金融" in ind_lbl or "銀行" in ind_lbl or "保險" in ind_lbl or "證券" in ind_lbl or "金控" in ind_lbl:
                active_companies[sid]["is_financial"] = 1
            if "建材營造" in ind_lbl or "營建" in ind_lbl:
                active_companies[sid]["is_construction"] = 1

    # Assemble quarterly_financials across all (sid, yq) in dynamic window all_yqs
    q_rows = []
    for sid in all_codes:
        # First pass: collect single-quarter parent net income per yq so we can compute exact parent NI YoY
        pni_by_yq: Dict[str, float] = {}
        for yq in all_yqs:
            sq = single_q_is.get((sid, yq), {})
            pni = sq.get("pni")
            if pni is None:
                pni = mf_data["NetProfit"].get((sid, yq))
            if pni is not None:
                pni_by_yq[yq] = pni

        for yq in all_yqs:
            sq = single_q_is.get((sid, yq), {})
            bs = bs_map.get((sid, yq), {})

            rev = sq.get("rev") if sq.get("rev") is not None else mf_data["Revenue"].get((sid, yq))
            gp = sq.get("gp") if sq.get("gp") is not None else mf_data["GrossProfit"].get((sid, yq))
            cogs = sq.get("cogs")
            if cogs is None and rev is not None and gp is not None:
                cogs = rev - gp
            op_inc = sq.get("op") if sq.get("op") is not None else mf_data["OperatingIncome"].get((sid, yq))
            op_m = mf_data["OperatingMargin"].get((sid, yq))
            if op_m is None and op_inc is not None and rev and rev > 0:
                op_m = round(op_inc / rev * 100.0, 2)

            non_op = sq.get("nonop")
            pretax = sq.get("pre")
            ni = pni_by_yq.get(yq)

            # Compute exact Parent Net Income YoY (%) with prior year same quarter
            wy = int(yq[:4])
            prev_yq = f"{wy - 1}{yq[4:]}"
            ni_prev = pni_by_yq.get(prev_yq)
            ni_yoy = None
            if ni is not None and ni_prev is not None and ni_prev != 0:
                ni_yoy = round((ni - ni_prev) / abs(ni_prev) * 100.0, 2)
            elif ni is not None and ni_prev == 0:
                ni_yoy = 100.0 if ni > 0 else (-100.0 if ni < 0 else 0.0)
            if ni_yoy is None:
                ni_yoy = mf_data["NetProfitYOY"].get((sid, yq))

            eps = sq.get("eps") if sq.get("eps") is not None else mf_data["EPS"].get((sid, yq))
            inv_turn = mf_data["InventoryTurnover"].get((sid, yq))
            ocf = mf_data["OperatingCashflow"].get((sid, yq))
            icf = mf_data["InvestingCashflow"].get((sid, yq))
            fcf = (ocf + icf) if (ocf is not None and icf is not None) else None
            cap = bs.get("cap") if bs.get("cap") is not None else mf_data["CommonStock"].get((sid, yq))
            nca = bs.get("nca")
            ncl = bs.get("ncl")
            eq = bs.get("eq")
            lt_ppe = mf_data["LongTermLiabilitiesRatio"].get((sid, yq))

            if any(v is not None for v in (rev, op_m, ni, ni_yoy, eps, inv_turn, fcf)):
                q_rows.append((
                    sid, yq, rev, gp, cogs, op_inc, op_m, non_op, pretax, ni, ni_yoy,
                    eps, inv_turn, ocf, icf, fcf, cap, nca, ncl, eq, lt_ppe
                ))

    conn.executemany(
        """
        INSERT OR REPLACE INTO quarterly_financials (
            stock_id, yq, revenue, gross_profit, cogs, op_income, op_margin,
            non_op_income, pretax_income, net_income, ni_yoy_pct, eps,
            inv_turnover, op_cashflow, inv_cashflow, fcf, common_stock,
            noncurrent_assets, noncurrent_liab, total_equity, lt_capital_ppe_ratio
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        q_rows,
    )
    conn.commit()
    print(f"   Stored {len(q_rows):,} normalized company-quarter financial rows.", flush=True)

    print("5/5 Fetching OTC latest closing prices via official MIS feed...", flush=True)
    otc_codes = [sid for sid, c in active_companies.items() if c["market"] == "tpex"]
    fetch_otc_prices_via_mis(s, otc_codes, prices)
    # Also try tse_ for any twse stocks missing from STOCK_DAY_ALL
    twse_missing = [sid for sid, c in active_companies.items() if c["market"] == "twse" and sid not in prices]
    if twse_missing:
        ex_ch = "|".join(f"tse_{c}.tw" for c in twse_missing[:70])
        try:
            for item in s.get(f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch={ex_ch}", timeout=10).json().get("msgArray", []):
                cid = str(item.get("c", "")).strip()
                px = parse_num(item.get("z")) or parse_num(item.get("y"))
                if cid and px is not None:
                    prices[cid] = {"close_price": px, "price_date": None, "twse_pe": None}
        except Exception:
            pass

    comp_rows = []
    for sid, c in sorted(active_companies.items()):
        pr = prices.get(sid, {})
        comp_rows.append((
            sid,
            c["name"],
            c["market"],
            c["industry"],
            c["is_financial"],
            c["is_construction"],
            c["is_ky"],
            pr.get("close_price"),
            pr.get("price_date"),
            pr.get("twse_pe"),
        ))

    conn.executemany(
        """
        INSERT OR REPLACE INTO companies
        (stock_id, name, market, industry, is_financial, is_construction, is_ky, close_price, price_date, twse_pe)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        comp_rows,
    )

    print("6/6 Fetching 6-year annual intraday High/Low, YTD range & checkpoint prices for PE band valuation...", flush=True)
    tw_tz = dt.timezone(dt.timedelta(hours=8))
    curr_cal_yr = dt.datetime.now(tw_tz).year
    val_start_yr = lat_yr - 6
    # Annual EPS from single_q_is + mf_data["EPS"] across completed years [val_start_yr .. curr_cal_yr - 1]
    annual_eps_map: Dict[Tuple[str, int], float] = {}
    midyear_split_map: Dict[Tuple[str, int], float] = {}
    for sid in all_codes:
        for yr_i in range(val_start_yr, curr_cal_yr):
            q_eps, q_ni = [], []
            for q_i in (1, 2, 3, 4):
                yq_k = f"{yr_i}Q{q_i}"
                sq_k = single_q_is.get((sid, yq_k), {})
                ev = sq_k.get("eps") if sq_k.get("eps") is not None else mf_data["EPS"].get((sid, yq_k))
                nv = sq_k.get("pni") if sq_k.get("pni") is not None else mf_data["NetProfit"].get((sid, yq_k))
                q_eps.append(ev)
                q_ni.append(nv)
            if all(x is not None for x in q_eps):
                annual_eps_map[(sid, yr_i)] = round(sum(q_eps), 2)
                if q_eps[0] and q_ni[0] and abs(q_eps[0]) >= 0.15 and q_eps[3] and q_ni[3] and abs(q_eps[3]) >= 0.15:
                    sh1, sh4 = q_ni[0] / q_eps[0], q_ni[3] / q_eps[3]
                    if sh1 > 0 and (sh4 / sh1) >= 1.75:
                        for cand in (2.0, 4.0, 5.0, 10.0):
                            if 0.85 * cand <= (sh4 / sh1) <= 1.25 * cand:
                                midyear_split_map[(sid, yr_i)] = cand
                                break

    fmnptk_map: Dict[Tuple[str, int], Tuple[float, float]] = {}
    try:
        r_fm = s.get("https://openapi.twse.com.tw/v1/exchangeReport/FMNPTK_ALL", timeout=15)
        if r_fm.status_code == 200:
            for frow in r_fm.json():
                fsid = str(frow.get("Code", "")).strip()
                fry = parse_num(frow.get("Year"))
                fhi = parse_num(frow.get("HighestPrice"))
                flo = parse_num(frow.get("LowestPrice"))
                if fsid in active_companies and fry and fhi and flo and fhi >= flo > 0:
                    fyr = int(fry) + 1911
                    if val_start_yr <= fyr < curr_cal_yr:
                        fmnptk_map[(fsid, fyr)] = (flo, fhi)
    except Exception:
        pass

    tls = threading.local()

    def _get_y_sess() -> requests.Session:
        if not hasattr(tls, "s"):
            ys = requests.Session()
            ys.headers.update({"User-Agent": "Mozilla/5.0"})
            ad = requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=8)
            ys.mount("https://", ad)
            tls.s = ys
        return tls.s

    def _fetch_y_hl(idx_sid: Tuple[int, str]) -> Tuple[str, Dict[int, Tuple[float, float]], Dict[str, Tuple[float, float]]]:
        idx, sid = idx_sid
        mkt = active_companies[sid]["market"]
        exts = (".TW", ".TWO") if mkt == "twse" else (".TWO", ".TW")
        host = "query1" if idx % 2 == 0 else "query2"
        ys = _get_y_sess()
        for ext in exts:
            yurl = f"https://{host}.finance.yahoo.com/v8/finance/chart/{sid}{ext}?range=7y&interval=1mo&events=splits"
            for att in range(2):
                try:
                    yrsp = ys.get(yurl, timeout=10)
                    if yrsp.status_code == 429:
                        time.sleep(0.7 * (att + 1))
                        continue
                    if yrsp.status_code != 200:
                        break
                    rlist = yrsp.json().get("chart", {}).get("result")
                    if not rlist:
                        break
                    yjs = rlist[0]
                    ts_l = yjs.get("timestamp") or []
                    qt = (yjs.get("indicators", {}).get("quote") or [{}])[0]
                    hi_l, lo_l = qt.get("high") or [], qt.get("low") or []
                    op_l, cl_l = qt.get("open") or [], qt.get("close") or []
                    sps = sorted((yjs.get("events", {}).get("splits") or {}).values(), key=lambda x: x.get("date", 0))
                    if not ts_l:
                        break
                    by_y_m: Dict[int, List[Tuple[int, float, float]]] = {}
                    m_oc: Dict[str, Tuple[float, float]] = {}
                    has_sp_yr = {dt.datetime.fromtimestamp(sp["date"], tw_tz).year: True for sp in sps if "date" in sp}
                    for i_t, t_v in enumerate(ts_l):
                        h_v = hi_l[i_t] if i_t < len(hi_l) else None
                        l_v = lo_l[i_t] if i_t < len(lo_l) else None
                        o_v = op_l[i_t] if i_t < len(op_l) else None
                        c_v = cl_l[i_t] if i_t < len(cl_l) else None
                        dt_tw = dt.datetime.fromtimestamp(t_v, tw_tz)
                        yv, mv = dt_tw.year, dt_tw.month
                        if h_v is not None and l_v is not None and h_v > 0 and l_v > 0 and val_start_yr <= yv <= curr_cal_yr:
                            by_y_m.setdefault(yv, []).append((t_v, float(l_v), float(h_v)))
                        if c_v is not None and c_v > 0 and yv >= curr_cal_yr - 2:
                            ov_f = float(o_v) if (o_v is not None and o_v > 0) else float(c_v)
                            m_oc[f"{yv:04d}-{mv:02d}"] = (ov_f, float(c_v))
                    out_m: Dict[int, Tuple[float, float]] = {}
                    for yv, ml in by_y_m.items():
                        y_end = int(dt.datetime(yv, 12, 31, 23, 59, 59, tzinfo=tw_tz).timestamp())
                        fac = 1.0
                        for sp in sps:
                            num, den = sp.get("numerator") or 1.0, sp.get("denominator") or 1.0
                            if sp.get("date", 0) > y_end and den > 0:
                                fac *= (num / den)
                        unrec = midyear_split_map.get((sid, yv))
                        if unrec and not has_sp_yr.get(yv):
                            med_h = float(statistics.median([x[2] for x in ml]))
                            al, ah = [], []
                            for _, ml_v, mh_v in ml:
                                if mh_v > med_h * 1.45:
                                    al.append(ml_v / unrec)
                                    ah.append(mh_v / unrec)
                                else:
                                    al.append(ml_v)
                                    ah.append(mh_v)
                            lo_f, hi_f = min(al) * fac, max(ah) * fac
                        else:
                            lo_f = min(x[1] for x in ml) * fac
                            hi_f = max(x[2] for x in ml) * fac
                        if hi_f >= lo_f > 0:
                            out_m[yv] = (round(lo_f, 2), round(hi_f, 2))
                    if out_m:
                        return sid, out_m, m_oc
                except Exception:
                    time.sleep(0.25)
        return sid, {}, {}

    y_hl_all: Dict[str, Dict[int, Tuple[float, float]]] = {}
    y_oc_all: Dict[str, Dict[str, Tuple[float, float]]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        for sid, ymap, ocmap in ex.map(_fetch_y_hl, enumerate(all_codes)):
            y_hl_all[sid] = ymap
            y_oc_all[sid] = ocmap

    val_rows = []
    cp_rows = []
    for sid in all_codes:
        ymap = y_hl_all.get(sid, {})
        ocmap = y_oc_all.get(sid, {})
        for yr_i in range(val_start_yr, curr_cal_yr):
            ev = annual_eps_map.get((sid, yr_i))
            hl = ymap.get(yr_i)
            if not hl and (sid, yr_i) in fmnptk_map and (sid, yr_i) not in midyear_split_map:
                hl = fmnptk_map[(sid, yr_i)]
            lv, hv = hl if hl else (None, None)
            if ev is not None or lv is not None:
                val_rows.append((sid, yr_i, ev, hv, lv, 0))
        hl_curr = ymap.get(curr_cal_yr)
        cp = prices.get(sid, {}).get("close_price")
        pdate = prices.get(sid, {}).get("price_date")
        if hl_curr:
            lv, hv = hl_curr
            if cp is not None:
                lv, hv = min(lv, cp), max(hv, cp)
            val_rows.append((sid, curr_cal_yr, None, round(hv, 2), round(lv, 2), 1))
        elif cp is not None:
            val_rows.append((sid, curr_cal_yr, None, round(cp, 2), round(cp, 2), 1))

        # Populate checkpoint_prices (on today's split-adjusted share basis) for each fetched revenue month
        for ry, rm in months_to_fetch:
            ym_k = f"{ry:04d}-{rm:02d}"
            if ym_k == ym_end and cp is not None:
                cp_rows.append((sid, ym_k, round(cp, 2), pdate or f"{curr_cal_yr}"))
                continue
            ann_y, ann_m = (ry + 1, 1) if rm == 12 else (ry, rm + 1)
            ann_ym = f"{ann_y:04d}-{ann_m:02d}"
            if ann_ym in ocmap:
                ov, cv = ocmap[ann_ym]
                approx_10th = round(0.67 * ov + 0.33 * cv, 2)
                cp_rows.append((sid, ym_k, approx_10th, f"{ann_ym}-10"))
            elif ym_k in ocmap:
                cp_rows.append((sid, ym_k, round(ocmap[ym_k][1], 2), f"{ym_k}-28"))

    if len(val_rows) >= 2000:
        conn.execute("DELETE FROM annual_valuation_history")
        conn.executemany(
            "INSERT OR REPLACE INTO annual_valuation_history (stock_id, year, eps, high_price, low_price, is_ytd) VALUES (?, ?, ?, ?, ?, ?)",
            val_rows,
        )
    if len(cp_rows) >= 2000:
        conn.execute("DELETE FROM checkpoint_prices")
        conn.executemany(
            "INSERT OR REPLACE INTO checkpoint_prices (stock_id, ym, close_price, ref_date) VALUES (?, ?, ?, ?)",
            cp_rows,
        )

    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    conn.executemany(
        "INSERT OR REPLACE INTO fetch_meta (source_key, fetched_at, record_count, notes) VALUES (?, ?, ?, ?)",
        [
            ("companies", now_iso, len(comp_rows), "TWSE + TPEx active 4-digit universe"),
            ("monthly_revenues", now_iso, len(rev_rows), f"MOPS t21sc03 {ym_start}..{ym_end}"),
            ("quarterly_financials", now_iso, len(q_rows), f"MOPS ajax_t163sb04/sb05 + mopsfin {start_yq}..{lat_yr}Q{lat_q}"),
            ("annual_valuation_history", now_iso, len(val_rows), f"{val_start_yr}..{curr_cal_yr - 1} annual EPS & H/L + {curr_cal_yr} YTD"),
            ("checkpoint_prices", now_iso, len(cp_rows), f"Monthly announcement prices {ym_start}..{ym_end}"),
        ],
    )
    conn.commit()
    conn.close()
    verify_ch22_candidates_in_db(DB_PATH)
    print(f"DONE in {time.time() - t0:.1f}s! Database ready at {DB_PATH}", flush=True)


def fetch_mops_bs_detail_single(
    s: requests.Session,
    stock_id: str,
    roc_yr: int,
    q: int,
) -> Dict[str, Dict[str, float]]:
    """
    Fetch individual balance sheet details via official MOPS ajax_t164sb03
    and extract non-current asset breakdown for both current and prior-year same quarter:
      - bs_intangible: 無形資產（含商譽）
      - bs_lt_equity_inv: 採用權益法投資 + FVTPL非流動 + FVTOCI非流動
      - bs_amortized_nc: 按攤銷後成本衡量之金融資產－非流動（長天期定存／存單／債券，非商譽風險）
    """
    curr_yq = f"{roc_yr + 1911}Q{q}"
    prev_yq = f"{roc_yr + 1910}Q{q}"
    payload = {
        "encodeURIComponent": "1",
        "step": "1",
        "firstin": "1",
        "off": "1",
        "keyword4": "",
        "code1": "",
        "TYPEK2": "",
        "checkbtn": "",
        "queryName": "co_id",
        "inpuType": "co_id",
        "TYPEK": "all",
        "isnew": "false",
        "co_id": str(stock_id),
        "year": str(roc_yr),
        "season": f"{q:02d}",
    }
    html = ""
    for attempt in range(3):
        try:
            r = s.post("https://mopsov.twse.com.tw/mops/web/ajax_t164sb03", data=payload, timeout=15)
            r.raise_for_status()
            if "非流動資產" in r.text:
                html = r.text
                break
        except Exception:
            time.sleep(0.5 * (attempt + 1))
    if not html:
        return {}

    soup = BeautifulSoup(html, "html.parser")
    date_pat = re.compile(r"(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
    col_map: Dict[str, int] = {}
    for tr in soup.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if len(cells) < 3:
            continue
        texts = [c.get_text(" ", strip=True) for c in cells]
        hits = []
        # Walk cell slots accounting for colspan so amount column aligns with <td> rows
        slot = 0
        for c, txt in zip(cells, texts):
            cspan = int(c.get("colspan") or 1)
            m = date_pat.search(txt)
            if m:
                wy = int(m.group(1)) + 1911
                mo = int(m.group(2))
                qm = (mo - 1) // 3 + 1
                hits.append((f"{wy}Q{qm}", slot))
            slot += cspan
        if len(hits) >= 2:
            for yq_lbl, slot_idx in hits:
                if yq_lbl in (curr_yq, prev_yq):
                    col_map[yq_lbl] = slot_idx
            break
    if curr_yq not in col_map or prev_yq not in col_map:
        return {}

    out: Dict[str, Dict[str, float]] = {
        curr_yq: {"bs_intangible": 0.0, "bs_lt_equity_inv": 0.0, "bs_amortized_nc": 0.0, "_gw_only": 0.0, "_has_intang": 0.0},
        prev_yq: {"bs_intangible": 0.0, "bs_lt_equity_inv": 0.0, "bs_amortized_nc": 0.0, "_gw_only": 0.0, "_has_intang": 0.0},
    }
    in_nc = False
    found_nc_total = False
    for tr in soup.find_all("tr"):
        tds = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if not tds:
            continue
        lbl = re.sub(r"\s+", "", tds[0])
        if not in_nc:
            if lbl == "非流動資產":
                in_nc = True
            continue
        if lbl in ("非流動資產合計", "非流動資產總計"):
            found_nc_total = True
            break
        if len(tds) <= max(col_map[curr_yq], col_map[prev_yq]):
            continue

        def _val_for(yq_k: str) -> float:
            idx = col_map[yq_k]
            v = parse_num(tds[idx]) if idx < len(tds) else None
            return float(v) if v is not None else 0.0

        if lbl.startswith("無形資產") or lbl == "無形資產合計":
            for yq_k in (curr_yq, prev_yq):
                out[yq_k]["bs_intangible"] = max(out[yq_k]["bs_intangible"], _val_for(yq_k))
                out[yq_k]["_has_intang"] = 1.0
        elif lbl == "商譽":
            for yq_k in (curr_yq, prev_yq):
                out[yq_k]["_gw_only"] += _val_for(yq_k)
        elif (
            "採用權益法之投資" in lbl
            or "透過損益按公允價值衡量之金融資產－非流動" in lbl
            or "透過損益按公允價值衡量之金融資產-非流動" in lbl
            or "透過其他綜合損益按公允價值衡量之金融資產－非流動" in lbl
            or "透過其他綜合損益按公允價值衡量之金融資產-非流動" in lbl
        ):
            for yq_k in (curr_yq, prev_yq):
                out[yq_k]["bs_lt_equity_inv"] += _val_for(yq_k)
        elif (
            "按攤銷後成本衡量之金融資產－非流動" in lbl
            or "按攤銷後成本衡量之金融資產-非流動" in lbl
        ):
            for yq_k in (curr_yq, prev_yq):
                out[yq_k]["bs_amortized_nc"] += _val_for(yq_k)

    if not in_nc or not found_nc_total:
        return {}
    res: Dict[str, Dict[str, float]] = {}
    for yq_k in (curr_yq, prev_yq):
        d = out[yq_k]
        intang = d["bs_intangible"] if d["_has_intang"] > 0 else d["_gw_only"]
        res[yq_k] = {
            "bs_intangible": round(intang, 2),
            "bs_lt_equity_inv": round(d["bs_lt_equity_inv"], 2),
            "bs_amortized_nc": round(d["bs_amortized_nc"], 2),
        }
    return res


def verify_ch22_candidates_in_db(db_path: str = DB_PATH) -> int:
    """
    Stage-2 official MOPS ajax_t164sb03 verification for Stage-1 Ch.22 INTANGIBLE_SURGE candidates.
    Updates quarterly_financials with exact intangible, equity-investment, and amortized-cost NC figures.
    """
    t0 = time.time()
    conn = sqlite3.connect(db_path)
    init_db(conn)
    conn.row_factory = sqlite3.Row
    row_max = conn.execute(
        "SELECT MAX(yq) AS myq FROM quarterly_financials WHERE noncurrent_assets IS NOT NULL"
    ).fetchone()
    if not row_max or not row_max["myq"]:
        conn.close()
        return 0
    curr_yq = str(row_max["myq"])
    curr_yr = int(curr_yq[:4])
    q_num = int(curr_yq[-1])
    prev_yq = f"{curr_yr - 1}Q{q_num}"
    roc_yr = curr_yr - 1911

    q_curr = {
        r["stock_id"]: dict(r)
        for r in conn.execute("SELECT * FROM quarterly_financials WHERE yq = ? AND noncurrent_assets IS NOT NULL", (curr_yq,)).fetchall()
    }
    q_prev = {
        r["stock_id"]: dict(r)
        for r in conn.execute("SELECT * FROM quarterly_financials WHERE yq = ? AND noncurrent_assets IS NOT NULL", (prev_yq,)).fetchall()
    }

    def _est_non_ppe(qr: Optional[dict]) -> Optional[float]:
        if not qr:
            return None
        nca, eq, lt_r = qr.get("noncurrent_assets"), qr.get("total_equity"), qr.get("lt_capital_ppe_ratio")
        ncl = qr.get("noncurrent_liab") or 0.0
        if nca is not None and eq is not None and lt_r and lt_r > 0:
            ppe = (eq + ncl) / (lt_r / 100.0)
            return max(0.0, nca - ppe)
        return None

    candidates = []
    for sid, r_now in sorted(q_curr.items()):
        r_old = q_prev.get(sid)
        if not r_old:
            continue
        if r_now.get("bs_detail_checked") == 1 and r_old.get("bs_detail_checked") == 1:
            continue
        cap_now = r_now.get("common_stock")
        n1, n0 = _est_non_ppe(r_now), _est_non_ppe(r_old)
        if n1 is not None and n0 and n0 > 0 and cap_now and cap_now > 0:
            if (n1 / cap_now >= 2.0) and ((n1 - n0) / n0 >= 0.40):
                candidates.append(sid)

    if not candidates:
        print(f"[Ch.22] No unchecked Stage-1 candidates for {curr_yq}/{prev_yq}.", flush=True)
        conn.close()
        return 0

    print(f"[Ch.22] Verifying {len(candidates)} Stage-1 candidates via official MOPS ajax_t164sb03 ({curr_yq} vs {prev_yq})...", flush=True)
    tl = threading.local()

    def _worker(sid: str):
        if not hasattr(tl, "sess"):
            tl.sess = make_session()
        return sid, fetch_mops_bs_detail_single(tl.sess, sid, roc_yr, q_num)

    updates = []
    ok_cnt = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for sid, res_map in ex.map(_worker, candidates):
            if res_map and curr_yq in res_map and prev_yq in res_map:
                ok_cnt += 1
                for yq_k in (curr_yq, prev_yq):
                    d = res_map[yq_k]
                    updates.append((
                        d["bs_intangible"],
                        d["bs_lt_equity_inv"],
                        d["bs_amortized_nc"],
                        1,
                        sid,
                        yq_k,
                    ))

    if updates:
        conn.executemany(
            """
            UPDATE quarterly_financials
            SET bs_intangible = ?, bs_lt_equity_inv = ?, bs_amortized_nc = ?, bs_detail_checked = ?
            WHERE stock_id = ? AND yq = ?
            """,
            updates,
        )
        conn.commit()
    conn.close()
    print(f"[Ch.22] Verified {ok_cnt}/{len(candidates)} candidates in {time.time() - t0:.1f}s.", flush=True)
    return ok_cnt


if __name__ == "__main__":
    if "--verify-ch22" in sys.argv:
        verify_ch22_candidates_in_db(DB_PATH)
    else:
        main()
