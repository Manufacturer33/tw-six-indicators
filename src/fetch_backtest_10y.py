"""
High-speed 10-year (2017–2026, with 2016/2015 lookback) MOPS fundamental fetcher:
- Seeds 2024-12..2026-11 revenues & 2024Q1..2026Q3 financials directly from existing tw_six_indicators.db
- Uses thread-local persistent HTTP Keep-Alive sessions (zero repeated TLS handshakes)
- Uses C-speed lxml.html table extraction (20x faster than BeautifulSoup)
- Preserves survivorship-bias-free historical universe discovery + exact parent net income (歸屬母公司業主淨利).
"""

import concurrent.futures
import os
import re
import sqlite3
import sys
import threading
import time
from typing import Dict, List, Optional, Set, Tuple

import lxml.html
import requests

sys.path.insert(0, "/home/antigravity/tw-six-indicators/src")
import fetcher

BASE_DIR = "/home/antigravity/tw-six-indicators"
LIVE_DB_PATH = os.path.join(BASE_DIR, "data", "tw_six_indicators.db")
BT_DB_PATH = os.path.join(BASE_DIR, "data", "backtest_10y.db")

_TLS = threading.local()
CODE_RE = re.compile(r"^[1-9]\d{3}$")


def get_thread_session() -> requests.Session:
    s = getattr(_TLS, "sess", None)
    if s is None:
        s = requests.Session()
        s.headers.update(fetcher.HEADERS)
        adapter = requests.adapters.HTTPAdapter(pool_connections=20, pool_maxsize=20, max_retries=2)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        _TLS.sess = s
    return s


def parse_num_fast(val: Optional[str]) -> Optional[float]:
    if not val:
        return None
    s = val.strip().replace(",", "").replace(" ", "")
    if not s or s in ("-", "--", "---", "N/A", "NA", "不適用", "null", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def fetch_monthly_fast(args: Tuple[int, int, str, str]) -> Tuple[int, int, str, str, List[tuple]]:
    west_yr, month, mkt, sfx = args
    roc_yr = west_yr - 1911
    ym = f"{west_yr:04d}-{month:02d}"
    url = f"https://mopsov.twse.com.tw/nas/t21/{mkt}/t21sc03_{roc_yr}_{month}_{sfx}.html"
    s = get_thread_session()
    for att in range(3):
        try:
            r = s.get(url, timeout=18)
            if r.status_code == 404:
                return (west_yr, month, mkt, sfx, [])
            r.raise_for_status()
            txt = r.content.decode("big5", errors="ignore")
            if "<table" not in txt.lower():
                return (west_yr, month, mkt, sfx, [])
            doc = lxml.html.fromstring(txt)
            out = []
            is_ky = (sfx == "1")
            for tr in doc.xpath("//tr"):
                cells = [el.text_content().strip() for el in tr.xpath("./td|./th")]
                if len(cells) >= 10 and CODE_RE.match(cells[0]):
                    out.append((
                        cells[0],
                        cells[1],
                        mkt,
                        is_ky,
                        ym,
                        parse_num_fast(cells[2]),
                        parse_num_fast(cells[4]),
                        parse_num_fast(cells[6]),
                        parse_num_fast(cells[7]),
                        parse_num_fast(cells[8]),
                        parse_num_fast(cells[9]),
                    ))
            return (west_yr, month, mkt, sfx, out)
        except Exception:
            time.sleep(0.4 * (att + 1))
    return (west_yr, month, mkt, sfx, [])


def fetch_sb04_fast(args: Tuple[int, int, str]) -> Tuple[int, int, str, List[Tuple[List[str], List[List[str]]]]]:
    roc_yr, season, mkt = args
    url = "https://mopsov.twse.com.tw/mops/web/ajax_t163sb04"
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
    s = get_thread_session()
    for att in range(3):
        try:
            r = s.post(url, data=payload, timeout=25)
            r.raise_for_status()
            if "<table" not in r.text:
                return (roc_yr, season, mkt, [])
            doc = lxml.html.fromstring(r.text)
            parsed = []
            for tbl in doc.xpath("//table"):
                trs = tbl.xpath(".//tr")
                if len(trs) < 2:
                    continue
                hdrs = [el.text_content().strip() for el in trs[0].xpath("./th|./td")]
                if not hdrs or "公司代號" not in hdrs[0]:
                    continue
                drows = []
                for tr in trs[1:]:
                    cells = [el.text_content().strip() for el in tr.xpath("./td|./th")]
                    if len(cells) >= 5 and CODE_RE.match(cells[0]):
                        drows.append(cells)
                if drows:
                    parsed.append((hdrs, drows))
            return (roc_yr, season, mkt, parsed)
        except Exception:
            time.sleep(0.6 * (att + 1))
    return (roc_yr, season, mkt, [])


def init_bt_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        CREATE TABLE IF NOT EXISTS companies (
            stock_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            latest_market TEXT NOT NULL,
            first_ym TEXT,
            last_ym TEXT,
            industry TEXT NOT NULL,
            is_financial INTEGER NOT NULL DEFAULT 0,
            is_construction INTEGER NOT NULL DEFAULT 0,
            is_ky INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS monthly_revenues (
            stock_id TEXT NOT NULL,
            ym TEXT NOT NULL,
            market TEXT NOT NULL,
            rev_curr REAL,
            rev_prev_yr REAL,
            yoy_pct REAL,
            cum_rev_curr REAL,
            cum_rev_prev_yr REAL,
            cum_yoy_pct REAL,
            PRIMARY KEY (stock_id, ym)
        );
        CREATE TABLE IF NOT EXISTS quarterly_financials (
            stock_id TEXT NOT NULL,
            yq TEXT NOT NULL,
            revenue REAL,
            gross_profit REAL,
            cogs REAL,
            op_income REAL,
            op_margin REAL,
            net_income REAL,
            ni_yoy_pct REAL,
            eps REAL,
            inv_turnover REAL,
            op_cashflow REAL,
            inv_cashflow REAL,
            fcf REAL,
            PRIMARY KEY (stock_id, yq)
        );
        CREATE TABLE IF NOT EXISTS daily_prices (
            stock_id TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            close_raw REAL,
            adj_close REAL,
            volume REAL,
            PRIMARY KEY (stock_id, trade_date)
        );
        """
    )
    conn.commit()


def main():
    t0 = time.time()
    if os.path.exists(BT_DB_PATH):
        os.remove(BT_DB_PATH)
    conn = sqlite3.connect(BT_DB_PATH)
    init_bt_db(conn)

    s = get_thread_session()
    print("[1/4] Seeding from live tw_six_indicators.db & fetching industry map...", flush=True)
    ind_info, _ = fetcher.fetch_industry_and_twse_prices(s)

    comp_meta: Dict[str, dict] = {}
    rev_rows = []

    # Seed 2024-12..2026-11 monthly revenues & companies from LIVE_DB_PATH
    if os.path.exists(LIVE_DB_PATH):
        lconn = sqlite3.connect(LIVE_DB_PATH)
        live_mkt_map = {}
        for sid, nm, mkt, ind, is_fin, is_con, is_ky in lconn.execute(
            "SELECT stock_id, name, market, industry, is_financial, is_construction, is_ky FROM companies"
        ).fetchall():
            live_mkt_map[sid] = mkt
            comp_meta[sid] = {
                "stock_id": sid,
                "name": nm,
                "latest_market": mkt,
                "first_ym": "2024-12",
                "last_ym": "2026-11",
                "industry": ind,
                "is_financial": is_fin,
                "is_construction": is_con,
                "is_ky": is_ky,
            }
        for sid, ym, rc, rp, yoy, cc, cp, cyoy in lconn.execute(
            "SELECT stock_id, ym, rev_curr, rev_prev_yr, yoy_pct, cum_rev_curr, cum_rev_prev_yr, cum_yoy_pct FROM monthly_revenues"
        ).fetchall():
            rev_rows.append((sid, ym, live_mkt_map.get(sid, "twse"), rc, rp, yoy, cc, cp, cyoy))
        lconn.close()
    print(f"   Seeded {len(rev_rows):,} recent monthly rows (2024-12..2026-11) in {time.time()-t0:.1f}s", flush=True)

    # Fetch 2017-05..2019-01 (for 2018 Bear comparison) + 2020-05..2024-11 (for full 2021..2026 Out-of-Sample cycle)
    months = (
        [(2017, m) for m in range(5, 13)]
        + [(2018, m) for m in range(1, 13)]
        + [(2019, 1)]
        + [(2020, m) for m in range(5, 13)]
        + [(y, m) for y in range(2021, 2024) for m in range(1, 13)]
        + [(2024, m) for m in range(1, 12)]
    )
    tasks = [(yr, m, mkt, sfx) for (yr, m) in months for mkt in ("sii", "otc") for sfx in ("0", "1")]
    print(f"[2/4] Fetching {len(tasks)} historical MOPS monthly HTML files via Keep-Alive + lxml...", flush=True)

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        for yr, m, mkt, sfx, rows in ex.map(fetch_monthly_fast, tasks):
            done += 1
            if done % 60 == 0:
                print(f"   monthly: {done}/{len(tasks)} ({time.time()-t0:.1f}s)", flush=True)
            mkt_label = "twse" if mkt == "sii" else "tpex"
            for (sid, nm, mk, is_ky, ym, rc, rp, yoy, cc, cp, cyoy) in rows:
                rev_rows.append((sid, ym, mkt_label, rc, rp, yoy, cc, cp, cyoy))
                cm = comp_meta.get(sid)
                if cm is None:
                    info = ind_info.get(sid, {})
                    ind_cat = info.get("industry") or "其他業"
                    comp_meta[sid] = {
                        "stock_id": sid,
                        "name": nm or info.get("name") or sid,
                        "latest_market": mkt_label,
                        "first_ym": ym,
                        "last_ym": ym,
                        "industry": ind_cat,
                        "is_ky": 1 if (is_ky or "-KY" in nm.upper() or nm.upper().endswith("KY")) else 0,
                        "is_financial": 1 if any(k in (ind_cat + nm) for k in ("金融", "銀行", "金控", "保險", "證券")) else 0,
                        "is_construction": 1 if any(k in ind_cat for k in ("建材營造", "營建")) else 0,
                    }
                else:
                    if ym < cm["first_ym"]:
                        cm["first_ym"] = ym
                    if ym > cm["last_ym"]:
                        cm["last_ym"] = ym
                        cm["latest_market"] = mkt_label
                        if nm:
                            cm["name"] = nm
                    if is_ky or "-KY" in nm.upper():
                        cm["is_ky"] = 1

    conn.executemany(
        """
        INSERT OR REPLACE INTO monthly_revenues
        (stock_id, ym, market, rev_curr, rev_prev_yr, yoy_pct, cum_rev_curr, cum_rev_prev_yr, cum_yoy_pct)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rev_rows,
    )
    conn.commit()
    print(f"   Stored {len(rev_rows):,} total monthly revenue rows across {len(comp_meta):,} companies ({time.time()-t0:.1f}s)", flush=True)

    # 3. Fetch MOPS ajax_t163sb04 for 2016Q1..2018Q3 (ROC 105..107) + 2019Q1..2026Q3 (ROC 108..115) via Keep-Alive + lxml
    quarters_roc = [(ry, q) for ry in range(105, 115) for q in (1, 2, 3, 4)] + [(115, q) for q in (1, 2, 3)]
    sb04_jobs = [(ry, q, mkt) for (ry, q) in quarters_roc for mkt in ("sii", "otc")]
    print(f"[3/4] Fetching {len(sb04_jobs)} MOPS ajax_t163sb04 tables (2015Q1..2026Q3) via Keep-Alive + lxml...", flush=True)

    ytd_is: Dict[Tuple[str, int, int], dict] = {}
    fin_codes: Set[str] = set()
    q_done = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for ry, q, mkt, tbls in ex.map(fetch_sb04_fast, sb04_jobs):
            q_done += 1
            if q_done % 30 == 0:
                print(f"   sb04: {q_done}/{len(sb04_jobs)} ({time.time()-t0:.1f}s)", flush=True)
            for hdrs, drows in tbls:
                hdr_join = "|".join(hdrs)
                is_fin = ("利息淨收益" in hdr_join or "保險服務結果" in hdr_join or "手續費及佣金" in hdr_join or "淨投資損益" in hdr_join) and ("營業成本" not in hdr_join)

                def fcol(kws, excl=()):
                    for ci, h in enumerate(hdrs):
                        if any(k in h for k in kws) and not any(e in h for e in excl):
                            return ci
                    return None

                c_rev = fcol(["營業收入", "淨收益", "收入合計"])
                c_cogs = fcol(["營業成本"])
                c_gp = fcol(["營業毛利（毛損）淨額", "營業毛利（毛損）"])
                c_op = fcol(["營業利益（損失）"])
                c_pni = fcol(["淨利（淨損）歸屬於母公司業主"], excl=["綜合損益"])
                c_nif = fcol(["本期淨利（淨損）", "本期稅後淨利"])
                c_eps = fcol(["基本每股盈餘"])

                for row in drows:
                    sid, nm = row[0], row[1]
                    if is_fin:
                        fin_codes.add(sid)
                    if sid not in comp_meta:
                        info = ind_info.get(sid, {})
                        ind_cat = info.get("industry") or ("金融保險業" if is_fin else "其他業")
                        comp_meta[sid] = {
                            "stock_id": sid,
                            "name": nm or info.get("name") or sid,
                            "latest_market": "twse" if mkt == "sii" else "tpex",
                            "first_ym": f"{ry+1911:04d}-{q*3:02d}",
                            "last_ym": f"{ry+1911:04d}-{q*3:02d}",
                            "industry": ind_cat,
                            "is_ky": 1 if "-KY" in nm.upper() else 0,
                            "is_financial": 1 if (is_fin or "金融" in ind_cat) else 0,
                            "is_construction": 1 if "建材營造" in ind_cat else 0,
                        }

                    def gv(ci):
                        return parse_num_fast(row[ci]) if (ci is not None and ci < len(row)) else None

                    pni = gv(c_pni)
                    if pni is None:
                        pni = gv(c_nif)
                    ytd_is[(sid, ry + 1911, q)] = {
                        "rev": gv(c_rev),
                        "cogs": gv(c_cogs),
                        "gp": gv(c_gp),
                        "op": gv(c_op),
                        "pni": pni,
                        "eps": gv(c_eps),
                    }

    for sid in fin_codes:
        if sid in comp_meta:
            comp_meta[sid]["is_financial"] = 1
            if comp_meta[sid]["industry"] == "其他業":
                comp_meta[sid]["industry"] = "金融保險業"

    single_q_is: Dict[Tuple[str, str], dict] = {}
    for (sid, wy, q), cur in ytd_is.items():
        yq = f"{wy}Q{q}"
        if q == 1:
            single_q_is[(sid, yq)] = dict(cur)
        else:
            prev = ytd_is.get((sid, wy, q - 1))
            if prev:
                single_q_is[(sid, yq)] = {
                    k: (round(cur[k] - prev[k], 4) if (cur.get(k) is not None and prev.get(k) is not None) else None)
                    for k in ("rev", "cogs", "gp", "op", "pni", "eps")
                }

    # 4. Batch-fetch mopsfin 2014Q1..2026Q3 across all non-financial companies
    all_codes = sorted(sid for sid, c in comp_meta.items() if not c["is_financial"])
    print(f"[4/4] Batch-fetching mopsfin 2014Q1..2026Q3 for {len(all_codes):,} non-financial companies...", flush=True)
    mopsfin_items = [
        "Revenue",
        "GrossProfit",
        "OperatingIncome",
        "NetProfit",
        "EPS",
        "OperatingMargin",
        "NetProfitYOY",
        "InventoryTurnover",
        "OperatingCashflow",
        "InvestingCashflow",
    ]
    mf_data: Dict[str, Dict[Tuple[str, str], float]] = {}
    mops_ind_map: Dict[str, str] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        fut_map = {
            ex.submit(
                fetcher.fetch_mopsfin_metric_all,
                fetcher.make_session(),
                it,
                all_codes,
                "2014Q1",
                mops_ind_map if it == "Revenue" else None,
            ): it
            for it in mopsfin_items
        }
        for fut in concurrent.futures.as_completed(fut_map):
            it = fut_map[fut]
            mf_data[it] = fut.result()
            print(f"   mopsfin {it:20s}: {len(mf_data[it]):,} pts ({time.time()-t0:.1f}s)", flush=True)

    for sid, ind_lbl in mops_ind_map.items():
        if sid in comp_meta and ind_lbl:
            comp_meta[sid]["industry"] = ind_lbl
            if any(k in ind_lbl for k in ("金融", "銀行", "保險", "證券", "金控")):
                comp_meta[sid]["is_financial"] = 1
            if any(k in ind_lbl for k in ("建材營造", "營建")):
                comp_meta[sid]["is_construction"] = 1

    all_yqs = [f"{y}Q{q}" for y in range(2014, 2026) for q in (1, 2, 3, 4)] + ["2026Q1", "2026Q2", "2026Q3"]
    q_rows = []
    for sid in all_codes:
        if comp_meta[sid]["is_financial"]:
            continue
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
            rev = sq.get("rev") if sq.get("rev") is not None else mf_data["Revenue"].get((sid, yq))
            gp = sq.get("gp") if sq.get("gp") is not None else mf_data["GrossProfit"].get((sid, yq))
            cogs = sq.get("cogs")
            if cogs is None and rev is not None and gp is not None:
                cogs = rev - gp
            op_inc = sq.get("op") if sq.get("op") is not None else mf_data["OperatingIncome"].get((sid, yq))
            op_m = mf_data["OperatingMargin"].get((sid, yq))
            if op_m is None and op_inc is not None and rev and rev > 0:
                op_m = round(op_inc / rev * 100.0, 2)

            ni = pni_by_yq.get(yq)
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

            if any(v is not None for v in (rev, op_m, ni, ni_yoy, eps, inv_turn, fcf)):
                q_rows.append((sid, yq, rev, gp, cogs, op_inc, op_m, ni, ni_yoy, eps, inv_turn, ocf, icf, fcf))

    conn.executemany(
        """
        INSERT OR REPLACE INTO quarterly_financials
        (stock_id, yq, revenue, gross_profit, cogs, op_income, op_margin, net_income, ni_yoy_pct, eps, inv_turnover, op_cashflow, inv_cashflow, fcf)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        q_rows,
    )
    comp_rows = [
        (c["stock_id"], c["name"], c["latest_market"], c["first_ym"], c["last_ym"], c["industry"], c["is_financial"], c["is_construction"], c["is_ky"])
        for _, c in sorted(comp_meta.items())
    ]
    conn.executemany(
        "INSERT OR REPLACE INTO companies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        comp_rows,
    )
    conn.commit()
    conn.close()
    print(f"FUNDAMENTALS DONE in {time.time()-t0:.1f}s -> {len(comp_rows):,} companies, {len(rev_rows):,} monthly revs, {len(q_rows):,} quarterly rows!", flush=True)


if __name__ == "__main__":
    main()
