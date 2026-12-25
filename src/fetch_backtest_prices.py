"""
Fetch 10-year (2016-12 .. 2026-12) daily benchmark total-return indices and
dividend/split-adjusted stock closes into data/prices_10y.db so it can run
100% in parallel with fetch_backtest_10y.py without SQLite write locks!

Can also be re-run after fetch_backtest_10y.py finishes to top-up any newly
discovered historical/delisted stock IDs in seconds.
"""

import concurrent.futures
import datetime as dt
import os
import re
import sqlite3
import time
from typing import Dict, List, Optional, Tuple

import requests

BASE_DIR = "/home/antigravity/tw-six-indicators"
LIVE_DB_PATH = os.path.join(BASE_DIR, "data", "tw_six_indicators.db")
BT_DB_PATH = os.path.join(BASE_DIR, "data", "backtest_10y.db")
PX_DB_PATH = os.path.join(BASE_DIR, "data", "prices_10y.db")

PERIOD1 = int(dt.datetime(2016, 12, 1, tzinfo=dt.timezone.utc).timestamp())
PERIOD2 = int(dt.datetime(2026, 12, 31, tzinfo=dt.timezone.utc).timestamp())


def make_sess() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0"})
    adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16, max_retries=2)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


def parse_num(v) -> Optional[float]:
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if not s or s in ("-", "--", "null", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def fetch_twse_total_return_index(s: requests.Session) -> List[Tuple[str, str, float, float, float]]:
    """Fetch official TWSE 發行量加權股價報酬指數 (MFI94U) from 2016-12 to 2026-12."""
    months = [(2016, 12)] + [(y, m) for y in range(2017, 2027) for m in range(1, 13)]
    rows_out: Dict[str, float] = {}

    def _one_month(ym_tup):
        y, m = ym_tup
        d_param = f"{y:04d}{m:02d}01"
        for att in range(3):
            try:
                r = s.get(
                    "https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U",
                    params={"date": d_param, "response": "json"},
                    timeout=15,
                )
                if r.status_code != 200:
                    time.sleep(0.4)
                    continue
                j = r.json()
                out = []
                for item in j.get("data", []):
                    if len(item) >= 2:
                        parts = str(item[0]).strip().split("/")
                        if len(parts) == 3:
                            wy = int(parts[0]) + 1911
                            dt_iso = f"{wy:04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
                            val = parse_num(item[1])
                            if val is not None:
                                out.append((dt_iso, val))
                return out
            except Exception:
                time.sleep(0.5 * (att + 1))
        return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for chunk in ex.map(_one_month, months):
            for dt_iso, val in chunk:
                rows_out[dt_iso] = val

    return [("TAIEX_TR", d, v, v, 0.0) for d, v in sorted(rows_out.items())]


def fetch_yahoo_series(s: requests.Session, symbol: str, store_id: str, host_idx: int = 0) -> List[Tuple[str, str, float, float, float]]:
    params = {"range": "11y", "interval": "1d"}
    for att in range(3):
        host = "query1.finance.yahoo.com" if ((host_idx + att) % 2 == 0) else "query2.finance.yahoo.com"
        url = f"https://{host}/v8/finance/chart/{symbol}"
        try:
            r = s.get(url, params=params, timeout=12)
            if r.status_code == 404:
                return []
            if r.status_code == 429:
                time.sleep(1.2 * (att + 1))
                continue
            if r.status_code != 200:
                return []
            res = r.json().get("chart", {}).get("result")
            if not res:
                return []
            blk = res[0]
            ts_list = blk.get("timestamp") or []
            if not ts_list:
                return []
            quote = (blk.get("indicators", {}).get("quote") or [{}])[0]
            closes = quote.get("close") or []
            vols = quote.get("volume") or []
            adj_blk = blk.get("indicators", {}).get("adjclose")
            adjs = adj_blk[0].get("adjclose") if (adj_blk and adj_blk[0].get("adjclose")) else closes

            tz_tpe = dt.timezone(dt.timedelta(hours=8))
            out_by_date: Dict[str, Tuple[float, float, float]] = {}
            last_factor = 1.0
            for i, ts in enumerate(ts_list):
                c = closes[i] if i < len(closes) else None
                if c is None or c <= 0:
                    continue
                a = adjs[i] if (adjs and i < len(adjs)) else None
                if a is not None and a > 0:
                    last_factor = a / c
                else:
                    a = c * last_factor
                v = float(vols[i]) if (i < len(vols) and vols[i] is not None) else 0.0
                d_str = dt.datetime.fromtimestamp(ts, tz_tpe).strftime("%Y-%m-%d")
                out_by_date[d_str] = (float(c), float(a), v)

            return [(store_id, d, c, a, v) for d, (c, a, v) in sorted(out_by_date.items())]
        except Exception:
            time.sleep(0.4 * (att + 1))
    return []


def collect_target_stocks(s: requests.Session) -> Dict[str, str]:
    """Collect (stock_id -> 'twse'|'tpex') from FinMind TaiwanStockInfo (includes historical!) + live DB + bt DB."""
    targets: Dict[str, str] = {}
    try:
        r = s.get("https://api.finmindtrade.com/api/v4/data", params={"dataset": "TaiwanStockInfo"}, timeout=20)
        for row in r.json().get("data", []):
            sid = str(row.get("stock_id", "")).strip()
            tp = str(row.get("type", "")).strip()
            cat = str(row.get("industry_category", "")).strip()
            if re.fullmatch(r"[1-9]\d{3}", sid) and tp in ("twse", "tpex"):
                if "金融" in cat:
                    continue
                targets[sid] = tp
    except Exception:
        pass

    for dbp, mkt_col in ((LIVE_DB_PATH, "market"), (BT_DB_PATH, "latest_market")):
        if os.path.exists(dbp):
            try:
                c = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True)
                for sid, mkt in c.execute(f"SELECT stock_id, {mkt_col} FROM companies WHERE is_financial = 0").fetchall():
                    targets[sid] = mkt
                c.close()
            except Exception:
                pass
    return targets


def main():
    t0 = time.time()
    conn = sqlite3.connect(PX_DB_PATH)
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        CREATE TABLE IF NOT EXISTS daily_prices (
            stock_id TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            close_raw REAL,
            adj_close REAL,
            volume REAL,
            PRIMARY KEY (stock_id, trade_date)
        );
        CREATE TABLE IF NOT EXISTS attempted_stocks (
            stock_id TEXT PRIMARY KEY,
            row_count INTEGER NOT NULL
        );
        """
    )
    conn.commit()

    already = {r[0] for r in conn.execute("SELECT stock_id FROM attempted_stocks WHERE row_count > 0").fetchall()}
    s = make_sess()

    for bm_sym, bm_id in (("^TWII", "TAIEX_PR"), ("0050.TW", "0050_TR")):
        if bm_id not in already:
            b_rows = fetch_yahoo_series(s, bm_sym, bm_id)
            conn.executemany("INSERT OR REPLACE INTO daily_prices VALUES (?, ?, ?, ?, ?)", b_rows)
            conn.execute("INSERT OR REPLACE INTO attempted_stocks VALUES (?, ?)", (bm_id, len(b_rows)))
            conn.commit()
            print(f"   Benchmark {bm_id}: {len(b_rows)} rows", flush=True)

    if "TAIEX_TR" not in already:
        print("[1/3] Fetching official TWSE Total Return Index (TAIEX_TR)...", flush=True)
        tr_rows = fetch_twse_total_return_index(s)
        conn.executemany("INSERT OR REPLACE INTO daily_prices VALUES (?, ?, ?, ?, ?)", tr_rows)
        conn.execute("INSERT OR REPLACE INTO attempted_stocks VALUES (?, ?)", ("TAIEX_TR", len(tr_rows)))
        conn.commit()
        print(f"   Benchmark TAIEX_TR: {len(tr_rows)} rows ({time.time()-t0:.1f}s)", flush=True)

    targets = collect_target_stocks(s)
    todo = sorted((sid, mkt) for sid, mkt in targets.items() if sid not in already)
    print(f"[2/3] Fetching 10-year adjusted daily prices for {len(todo):,} stocks (total universe={len(targets):,})...", flush=True)

    def _fetch_stock(idx_row):
        h_idx, (sid, mkt) = idx_row
        prim = f"{sid}.TW" if mkt == "twse" else f"{sid}.TWO"
        alt = f"{sid}.TWO" if mkt == "twse" else f"{sid}.TW"
        pts = fetch_yahoo_series(s, prim, sid, h_idx)
        if len(pts) < 60:
            pts_alt = fetch_yahoo_series(s, alt, sid, h_idx + 1)
            if len(pts_alt) > len(pts):
                pts = pts_alt
        return sid, pts

    fetched_ok = 0
    missing = []
    buf = []
    att_buf = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for idx, (sid, pts) in enumerate(ex.map(_fetch_stock, enumerate(todo)), 1):
            att_buf.append((sid, len(pts)))
            if pts:
                fetched_ok += 1
                buf.extend(pts)
            else:
                missing.append(sid)
            if len(buf) >= 250000:
                conn.executemany("INSERT OR REPLACE INTO daily_prices VALUES (?, ?, ?, ?, ?)", buf)
                conn.executemany("INSERT OR REPLACE INTO attempted_stocks VALUES (?, ?)", att_buf)
                conn.commit()
                buf.clear()
                att_buf.clear()
            if idx % 300 == 0:
                print(f"   prices: {idx}/{len(todo)} (ok={fetched_ok}, missing={len(missing)}, {time.time()-t0:.1f}s)", flush=True)

    if buf or att_buf:
        if buf:
            conn.executemany("INSERT OR REPLACE INTO daily_prices VALUES (?, ?, ?, ?, ?)", buf)
        if att_buf:
            conn.executemany("INSERT OR REPLACE INTO attempted_stocks VALUES (?, ?)", att_buf)
        conn.commit()

    conn.execute("CREATE INDEX IF NOT EXISTS idx_px_date ON daily_prices(trade_date)")
    conn.commit()
    tot = conn.execute("SELECT COUNT(*) FROM daily_prices").fetchone()[0]
    conn.close()
    print(f"[3/3] PRICES DONE in {time.time()-t0:.1f}s! Newly fetched ok={fetched_ok}/{len(todo)} (missing={len(missing)}), total rows={tot:,}", flush=True)


if __name__ == "__main__":
    main()
