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
            PRIMARY KEY (stock_id, yq)
        );
        """
    )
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
    mf_data: Dict[str, Dict[Tuple[str, str], float]] = {}
    mops_ind_map: Dict[str, str] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        fut_map = {
            ex.submit(
                fetch_mopsfin_metric_all,
                make_session(),
                it,
                all_codes,
                start_yq,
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

    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    conn.executemany(
        "INSERT OR REPLACE INTO fetch_meta (source_key, fetched_at, record_count, notes) VALUES (?, ?, ?, ?)",
        [
            ("companies", now_iso, len(comp_rows), "TWSE + TPEx active 4-digit universe"),
            ("monthly_revenues", now_iso, len(rev_rows), f"MOPS t21sc03 {ym_start}..{ym_end}"),
            ("quarterly_financials", now_iso, len(q_rows), f"MOPS ajax_t163sb04/sb05 + mopsfin {start_yq}..{lat_yr}Q{lat_q}"),
        ],
    )
    conn.commit()
    conn.close()
    print(f"DONE in {time.time() - t0:.1f}s! Database ready at {DB_PATH}", flush=True)


if __name__ == "__main__":
    main()
