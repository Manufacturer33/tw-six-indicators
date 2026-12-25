"""
Zero-Look-Ahead Point-in-Time Monthly Revenue Backtest & Quantitative Critical Audit
for Huang Kuo-hua's 《格局：財務六大指標》 (v3).

Evaluates:
  - Representative Bear Years (2022 Rate-Hike/Inventory Bear; 2018 Trade-War Bear)
  - Representative Bull Years (2021 Broad Cyclical/Tech Bull; 2023 Broad AI/Mid-Cap Recovery Bull;
    2024 Mega-Cap TSMC Narrow Bull; 2025 Tariff-Shock Bull; 2026 YTD Bull)
  - Full Continuous Out-of-Sample Multi-Year Equity Curve (2021–2026, 71 monthly revenue rebalances)
  - Unrestricted Threshold & Rule Ablation Matrix (quant-critical-audit Gates 1–5):
      * Score cutoffs: >=2.50, >=2.80, >=3.00 (Book Baseline), >=3.20 (Book Strict), >=3.50, >=3.67
      * Gate ablations: No Gate #2 (allow C=0), No Gate #3 (allow drop >=0.30), Ex-Construction/KY
      * Concentrated portfolios: Top 20 & Top 30 equal-weight, Liquidity-filtered (ADV >= 10M TWD)
      * Rebalance cadence counterfactual: Monthly Revenue Rebalance (~11th) vs Quarterly Report Rebalance
  - Fair Benchmarks:
      1. TAIEX_TR (官方發行量加權股價報酬指數 — 含息大盤基準)
      2. TAIEX_PR (加權股價指數 — 不含息參考)
      3. 0050_TR  (元大台灣50 含息還原)
      4. EW_MKT   (全市場非金融上市櫃等權重含息基準 — 剝離中小型等權因子用)
"""

import bisect
import json
import math
import os
import sqlite3
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np

sys.path.insert(0, "/home/antigravity/tw-six-indicators/src")
import scorer

BASE_DIR = "/home/antigravity/tw-six-indicators"
BT_DB_PATH = os.path.join(BASE_DIR, "data", "backtest_10y.db")
PX_DB_PATH = os.path.join(BASE_DIR, "data", "prices_10y.db")
OUT_REPORT_JSON = os.path.join(BASE_DIR, "data", "backtest_10y_results.json")

# Realistic Taiwan stock transaction costs (6折電子單 0.0855% + 證交稅 0.30% + 滑價 0.10%)
BUY_COST_RATE = 0.000855 + 0.0010   # 0.1855%
SELL_COST_RATE = 0.000855 + 0.0030 + 0.0010  # 0.4855%


def get_checkpoint_pair_for_month(year: int, month: int) -> Tuple[Tuple[str, str], Tuple[str, str], str]:
    """
    Return (curr_state=(eff_ym, eff_yq), prev_state=(prev_ym, prev_yq), label)
    strictly public as of the 10th calendar day of (year, month):
      - Monthly revenue for (month-1) is due on the 10th of `month`.
      - Per Book Ch.09 p.38, in February (month=2, when only Jan revenue is out),
        revenue grade is NOT updated (held at Dec of year-1) until March when Jan+Feb merge!
      - Statutory quarterly report deadlines:
          Q4 annual report: Mar 31 -> public starting month=4 (Apr 10)
          Q1 report:        May 15 -> public starting month=6 (Jun 10; NOT yet public on May 10!)
          Q2 report:        Aug 14 -> public starting month=9 (Sep 10; NOT yet public on Aug 10!)
          Q3 report:        Nov 14 -> public starting month=12 (Dec 10; NOT yet public on Nov 10!)
    """
    if month == 1:
        return (f"{year-1}-12", f"{year-1}Q3"), (f"{year-1}-11", f"{year-1}Q3"), f"{year}-01 (12月營收+{year-1}Q3)"
    if month == 2:
        # Ch.09 p.38 hold-back: keep exact same fundamental state & delta reference as Jan!
        return (f"{year-1}-12", f"{year-1}Q3"), (f"{year-1}-11", f"{year-1}Q3"), f"{year}-02 (維持12月評等)"
    if month == 3:
        return (f"{year}-02", f"{year-1}Q3"), (f"{year-1}-12", f"{year-1}Q3"), f"{year}-03 (1-2月合併+{year-1}Q3)"
    if month == 4:
        return (f"{year}-03", f"{year-1}Q4"), (f"{year}-02", f"{year-1}Q3"), f"{year}-04 (3月營收+{year-1}Q4年報)"
    if month == 5:
        return (f"{year}-04", f"{year-1}Q4"), (f"{year}-03", f"{year-1}Q4"), f"{year}-05 (4月營收+{year-1}Q4)"
    if month == 6:
        return (f"{year}-05", f"{year}Q1"), (f"{year}-04", f"{year-1}Q4"), f"{year}-06 (5月營收+{year}Q1季報)"
    if month == 7:
        return (f"{year}-06", f"{year}Q1"), (f"{year}-05", f"{year}Q1"), f"{year}-07 (6月營收+{year}Q1)"
    if month == 8:
        return (f"{year}-07", f"{year}Q1"), (f"{year}-06", f"{year}Q1"), f"{year}-08 (7月營收+{year}Q1)"
    if month == 9:
        return (f"{year}-08", f"{year}Q2"), (f"{year}-07", f"{year}Q1"), f"{year}-09 (8月營收+{year}Q2季報)"
    if month == 10:
        return (f"{year}-09", f"{year}Q2"), (f"{year}-08", f"{year}Q2"), f"{year}-10 (9月營收+{year}Q2)"
    if month == 11:
        return (f"{year}-10", f"{year}Q2"), (f"{year}-09", f"{year}Q2"), f"{year}-11 (10月營收+{year}Q2)"
    if month == 12:
        return (f"{year}-11", f"{year}Q3"), (f"{year}-10", f"{year}Q2"), f"{year}-12 (11月營收+{year}Q3季報)"
    raise ValueError(f"Invalid month: {month}")


def find_rebalance_date(trading_days: List[str], year: int, month: int, post_deadline_t1: bool = True) -> str:
    """
    Statutory deadline is the 10th calendar day (or first trading day >= 10th if weekend/holiday).
    Because revenues are uploaded until 23:59 on deadline day, `post_deadline_t1=True` executes on
    the NEXT trading day strictly after deadline day (100% zero look-ahead).
    """
    tenth = f"{year:04d}-{month:02d}-10"
    idx = bisect.bisect_left(trading_days, tenth)
    if idx >= len(trading_days):
        return trading_days[-1]
    if post_deadline_t1 and idx + 1 < len(trading_days):
        return trading_days[idx + 1]
    return trading_days[idx]


def load_all_data():
    t0 = time.time()
    cfg = scorer.load_config()
    exempt_codes = set(
        str(c) for c in cfg.get("inventory_turnover", {}).get("low_inventory_exemption", {}).get("book_p107_exempt_codes", [])
    )

    bconn = sqlite3.connect(f"file:{BT_DB_PATH}?mode=ro", uri=True)
    bconn.row_factory = sqlite3.Row
    companies = {
        r["stock_id"]: dict(r)
        for r in bconn.execute("SELECT * FROM companies WHERE is_financial = 0 ORDER BY stock_id").fetchall()
    }

    rev_map: Dict[str, Dict[str, dict]] = {}
    active_in_ym: Dict[str, Set[str]] = {}
    for r in bconn.execute("SELECT * FROM monthly_revenues ORDER BY stock_id, ym").fetchall():
        sid = r["stock_id"]
        if sid not in companies:
            continue
        d = dict(r)
        rev_map.setdefault(sid, {})[d["ym"]] = d
        active_in_ym.setdefault(d["ym"], set()).add(sid)

    q_map: Dict[str, List[dict]] = {}
    for r in bconn.execute("SELECT * FROM quarterly_financials ORDER BY stock_id, yq").fetchall():
        sid = r["stock_id"]
        if sid not in companies:
            continue
        q_map.setdefault(sid, []).append(dict(r))
    bconn.close()

    pconn = sqlite3.connect(f"file:{PX_DB_PATH}?mode=ro", uri=True)
    # Build dense date index from TAIEX_TR (official TWSE trading calendar)
    tr_rows = pconn.execute(
        "SELECT trade_date, adj_close FROM daily_prices WHERE stock_id = 'TAIEX_TR' ORDER BY trade_date"
    ).fetchall()
    trading_days = [r[0] for r in tr_rows]
    date_to_idx = {d: i for i, d in enumerate(trading_days)}
    n_days = len(trading_days)

    # Load daily adj_close, close_raw, volume into compact numpy arrays per stock_id
    # For speed, fetch ordered by stock_id, trade_date
    print(f"Loading daily prices across {n_days} trading days ({trading_days[0]}..{trading_days[-1]})...", flush=True)
    px_adj: Dict[str, np.ndarray] = {}
    px_val_twd: Dict[str, np.ndarray] = {}  # daily turnover approx close_raw * volume

    cur = pconn.execute("SELECT stock_id, trade_date, close_raw, adj_close, volume FROM daily_prices ORDER BY stock_id, trade_date")
    cur_sid = None
    arr_adj = None
    arr_val = None
    glitch_fixes = 0

    def _finalize_stock(sid_k, a_adj, a_val):
        nonlocal glitch_fixes
        # Audit for corrupt single-day Yahoo split/capital-reduction glitches (e.g. >3x jump in 1 day)
        valid_idx = np.flatnonzero(~np.isnan(a_adj))
        if len(valid_idx) >= 2:
            for k in range(1, len(valid_idx)):
                i0, i1 = valid_idx[k - 1], valid_idx[k]
                if i1 - i0 <= 5 and a_adj[i0] > 0:
                    ratio = a_adj[i1] / a_adj[i0]
                    # Taiwan daily limit is +/-10% (5 days max ~1.61x / 0.59x); >2.8x or <0.30x within 5 trading days is an unadjusted split/reduction artifact
                    if ratio > 2.8 or ratio < 0.30:
                        a_adj[i1:] /= ratio
                        glitch_fixes += 1
        px_adj[sid_k] = a_adj
        px_val_twd[sid_k] = a_val

    for sid, td, craw, cadj, vol in cur:
        di = date_to_idx.get(td)
        if di is None:
            continue
        if sid != cur_sid:
            if cur_sid is not None:
                _finalize_stock(cur_sid, arr_adj, arr_val)
            cur_sid = sid
            arr_adj = np.full(n_days, np.nan, dtype=np.float64)
            arr_val = np.zeros(n_days, dtype=np.float64)
        arr_adj[di] = cadj
        if craw and vol:
            arr_val[di] = craw * vol
    if cur_sid is not None:
        _finalize_stock(cur_sid, arr_adj, arr_val)
    pconn.close()

    print(
        f"Loaded {len(companies):,} non-financial companies, {len(px_adj):,} price series "
        f"(auto-repaired {glitch_fixes} split/reduction discontinuities) in {time.time()-t0:.1f}s",
        flush=True,
    )
    return cfg, exempt_codes, companies, rev_map, active_in_ym, q_map, trading_days, date_to_idx, px_adj, px_val_twd


def precompute_snapshots(
    states_needed: Set[Tuple[str, str]],
    cfg: dict,
    exempt_codes: set,
    companies: Dict[str, dict],
    rev_map: Dict[str, Dict[str, dict]],
    active_in_ym: Dict[str, Set[str]],
    q_map: Dict[str, List[dict]],
) -> Dict[Tuple[str, str], Dict[str, dict]]:
    """
    Precompute fundamental evaluation for every unique (eff_ym, eff_yq) state across all companies
    that actually reported MOPS monthly revenue in `eff_ym` (point-in-time active universe).
    """
    t0 = time.time()
    cache: Dict[Tuple[str, str], Dict[str, dict]] = {}

    # Precompute merged revenue periods once per stock up to 2026-11 for speed!
    # Wait: build_merged_revenue_periods(revs, max_ym) is exact because periods <= max_ym
    # are simply a prefix (except when max_ym ends in '-01', which we already mapped to prev Dec!).
    full_rev_periods: Dict[str, List[Tuple[str, float, Optional[float], str]]] = {}
    for sid, revs in rev_map.items():
        yms = sorted(revs.keys())
        years = sorted({ym[:4] for ym in yms})
        plist = []
        for yr in years:
            r01 = revs.get(f"{yr}-01")
            r02 = revs.get(f"{yr}-02")
            if r02 is not None:
                myoy = None
                mrev = None
                if (
                    r01 is not None
                    and r01.get("rev_curr") is not None
                    and r02.get("rev_curr") is not None
                    and r01.get("rev_prev_yr") is not None
                    and r02.get("rev_prev_yr") is not None
                    and (r01["rev_prev_yr"] + r02["rev_prev_yr"]) > 0
                ):
                    c12 = r01["rev_curr"] + r02["rev_curr"]
                    p12 = r01["rev_prev_yr"] + r02["rev_prev_yr"]
                    myoy = round((c12 - p12) / p12 * 100.0, 2)
                    mrev = round(c12 / 1000.0, 1)
                if myoy is None:
                    myoy = r02.get("cum_yoy_pct")
                if myoy is not None:
                    plist.append((f"{yr}/01-02", float(myoy), mrev, f"{yr}-02"))
            for m in range(3, 13):
                ym_k = f"{yr}-{m:02d}"
                rm = revs.get(ym_k)
                if not rm:
                    continue
                yoy = rm.get("yoy_pct")
                if yoy is None and rm.get("rev_curr") is not None and rm.get("rev_prev_yr") and rm["rev_prev_yr"] > 0:
                    yoy = round((rm["rev_curr"] - rm["rev_prev_yr"]) / rm["rev_prev_yr"] * 100.0, 2)
                if yoy is not None:
                    plist.append((f"{yr}/{m:02d}", float(yoy), None, ym_k))
        full_rev_periods[sid] = plist

    sorted_states = sorted(states_needed)
    for idx, (eff_ym, eff_yq) in enumerate(sorted_states, 1):
        state_res: Dict[str, dict] = {}
        # Point-in-time active companies: reported revenue in eff_ym
        active_sids = active_in_ym.get(eff_ym, set())
        for sid in active_sids:
            comp = companies[sid]
            plist = full_rev_periods.get(sid, [])
            p_sub = [p for p in plist if p[3] <= eff_ym]
            if len(p_sub) < 6:
                continue
            p6 = p_sub[-6:]
            qs = q_map.get(sid, [])
            q_sub = [q for q in qs if q["yq"] <= eff_yq]
            if len(q_sub) < 6:
                continue

            ind_rev = scorer.eval_revenue_yoy([p[1] for p in p6])
            if ind_rev["score"] is None:
                continue
            q4 = q_sub[-4:]
            ind_opm = scorer.eval_opm([q.get("op_margin") for q in q4])
            if ind_opm["score"] is None:
                continue
            ind_ni = scorer.eval_net_income_yoy([q.get("ni_yoy_pct") for q in q4], [q.get("net_income") for q in q4])
            if ind_ni["score"] is None:
                continue
            ind_eps = scorer.eval_eps([q.get("eps") for q in q4])
            if ind_eps["score"] is None:
                continue
            q6 = q_sub[-6:]
            ind_fcf = scorer.eval_fcf([q.get("fcf") for q in q6])
            if ind_fcf["score"] is None:
                continue

            is_ex, _, _ = scorer.detect_low_inventory_exemption(sid, comp["industry"], q_sub, exempt_codes, cfg)
            ind_inv = scorer.eval_inventory_turnover([q.get("inv_turnover") for q in q4], is_exempt=is_ex)
            if ind_inv["grade"] is None:
                continue

            vals = [ind_rev["score"], ind_opm["score"], ind_ni["score"], ind_eps["score"], ind_fcf["score"]]
            if ind_inv["grade"] != "不評分" and ind_inv["score"] is not None:
                vals.append(ind_inv["score"])
            avg_score = round(sum(vals) / len(vals), 2)
            has_zero = (
                ind_rev["grade"] == "C"
                or ind_opm["grade"] == "C"
                or ind_ni["grade"] == "C"
                or ind_eps["grade"] == "C"
                or ind_fcf["grade"] == "C"
                or (ind_inv["grade"] == "C")
            )
            state_res[sid] = {
                "avg_score": avg_score,
                "has_zero": has_zero,
                "rev_avg6": ind_rev.get("avg6", 0.0),
                "opm_avg4": ind_opm.get("avg4", 0.0),
                "is_construction": bool(comp["is_construction"]),
                "is_ky": bool(comp["is_ky"]),
            }
        cache[(eff_ym, eff_yq)] = state_res

    print(f"Precomputed {len(sorted_states)} monthly point-in-time market snapshots in {time.time()-t0:.1f}s", flush=True)
    return cache


def simulate_period_schedule(
    schedule: List[Tuple[int, int, int, int]],  # [(year, month, d_start_idx, d_end_idx), ...]
    snap_cache: Dict[Tuple[str, str], Dict[str, dict]],
    trading_days: List[str],
    px_adj: Dict[str, np.ndarray],
    px_val_twd: Dict[str, np.ndarray],
    min_score: float = 3.00,
    require_no_zero: bool = True,
    max_drop: Optional[float] = 0.30,
    exclude_construction_ky: bool = False,
    min_adv_twd: float = 0.0,
    top_n: Optional[int] = None,
    quarterly_only: bool = False,
    charge_initial_entry: bool = True,
) -> Dict[str, Any]:
    """
    Simulate daily mark-to-market equity curve (gross & net of realistic Taiwan fees/tax/slippage)
    across the given monthly revenue rebalance schedule.
    """
    eq_gross = 1.0
    eq_net = 1.0
    daily_dates = [trading_days[schedule[0][2]]]
    daily_gross = [1.0]
    daily_net = [1.0]

    prev_weights: Dict[str, float] = {}
    monthly_records = []
    missing_price_qualified = []
    total_turnover_one_way = 0.0
    selected_positions_set: Set[Tuple[int, int, str]] = set()

    for step_i, (yr, mo, i_start, i_end) in enumerate(schedule):
        curr_st, prev_st, lbl = get_checkpoint_pair_for_month(yr, mo)
        curr_map = snap_cache.get(curr_st, {})
        prev_map = snap_cache.get(prev_st, {})

        # Re-select unless quarterly_only and this isn't a quarterly filing month (Apr, Jun, Sep, Dec) or first step
        should_reselect = (not quarterly_only) or (step_i == 0) or (mo in (4, 6, 9, 12))

        if should_reselect:
            candidates = []
            for sid, sc in curr_map.items():
                if sc["avg_score"] < min_score - 1e-9:
                    continue
                if require_no_zero and sc["has_zero"]:
                    continue
                if max_drop is not None:
                    psc = prev_map.get(sid)
                    if psc is not None and (sc["avg_score"] - psc["avg_score"]) <= -(max_drop - 1e-4):
                        continue
                if exclude_construction_ky and (sc["is_construction"] or sc["is_ky"]):
                    continue

                arr = px_adj.get(sid)
                if arr is None:
                    missing_price_qualified.append((yr, mo, sid, sc["avg_score"]))
                    continue
                p0 = arr[i_start]
                if np.isnan(p0):
                    win = arr[max(0, i_start - 3):i_start]
                    valid = win[~np.isnan(win)]
                    if len(valid) == 0:
                        missing_price_qualified.append((yr, mo, sid, sc["avg_score"]))
                        continue

                if min_adv_twd > 0:
                    v_arr = px_val_twd.get(sid)
                    adv20 = float(np.mean(v_arr[max(0, i_start - 20):i_start + 1])) if v_arr is not None else 0.0
                    if adv20 < min_adv_twd:
                        continue

                candidates.append((sc["avg_score"], sc["opm_avg4"], sc["rev_avg6"], sid))

            candidates.sort(key=lambda x: (-x[0], -x[1], -x[2], x[3]))
            if top_n is not None:
                candidates = candidates[:top_n]
            selected = [c[3] for c in candidates]
            n_sel = len(selected)
            new_weights = {sid: 1.0 / n_sel for sid in selected} if n_sel > 0 else {}
        else:
            # True drift-and-hold: keep drifted prev_weights with zero rebalancing trades
            valid_prev = {
                sid: w for sid, w in prev_weights.items()
                if sid in px_adj and (not np.isnan(px_adj[sid][i_start]) or np.any(~np.isnan(px_adj[sid][max(0, i_start - 3):i_start])))
            }
            w_sum = sum(valid_prev.values())
            new_weights = {sid: w / w_sum for sid, w in valid_prev.items()} if w_sum > 0 else {}
            selected = list(new_weights.keys())
            n_sel = len(selected)

        for sid in selected:
            selected_positions_set.add((yr, mo, sid))

        # Compute exact buy & sell turnover at i_start
        if should_reselect:
            all_keys = set(prev_weights.keys()) | set(new_weights.keys())
            buys = sum(max(0.0, new_weights.get(k, 0.0) - prev_weights.get(k, 0.0)) for k in all_keys)
            sells = sum(max(0.0, prev_weights.get(k, 0.0) - new_weights.get(k, 0.0)) for k in all_keys)
            if step_i == 0 and not charge_initial_entry:
                tx_cost = 0.0
                one_way_to = 0.0
            else:
                tx_cost = buys * BUY_COST_RATE + sells * SELL_COST_RATE
                one_way_to = 0.5 * (buys + sells) if step_i > 0 else buys
        else:
            tx_cost = 0.0
            one_way_to = 0.0
        total_turnover_one_way += one_way_to

        eq_net_after_cost = eq_net * (1.0 - tx_cost)

        # Track daily mark-to-market path across (i_start .. i_end]
        span_len = i_end - i_start
        if n_sel == 0 or span_len <= 0:
            for di in range(i_start + 1, i_end + 1):
                daily_dates.append(trading_days[di])
                daily_gross.append(eq_gross)
                daily_net.append(eq_net_after_cost)
            period_ret_gross = 0.0
            period_ret_net = (eq_net_after_cost / eq_net) - 1.0
            eq_net = eq_net_after_cost
            prev_weights = {}
        else:
            rel_mat = np.ones((n_sel, span_len + 1), dtype=np.float64)
            w_vec = np.array([new_weights[sid] for sid in selected], dtype=np.float64)
            for si, sid in enumerate(selected):
                arr = px_adj[sid]
                p0 = arr[i_start]
                if np.isnan(p0):
                    win = arr[max(0, i_start - 3):i_start]
                    p0 = win[~np.isnan(win)][-1]
                last_p = p0
                for k in range(1, span_len + 1):
                    pk = arr[i_start + k]
                    if not np.isnan(pk) and pk > 0:
                        last_p = pk
                    rel_mat[si, k] = last_p / p0

            port_rel = (w_vec[:, None] * rel_mat).sum(axis=0)
            for k in range(1, span_len + 1):
                daily_dates.append(trading_days[i_start + k])
                daily_gross.append(eq_gross * float(port_rel[k]))
                daily_net.append(eq_net_after_cost * float(port_rel[k]))

            end_mult = float(port_rel[-1])
            period_ret_gross = end_mult - 1.0
            new_eq_net = eq_net_after_cost * end_mult
            period_ret_net = (new_eq_net / eq_net) - 1.0
            eq_gross *= end_mult
            eq_net = new_eq_net

            end_vals = w_vec * rel_mat[:, -1]
            tot_end = float(end_vals.sum())
            prev_weights = {selected[si]: float(end_vals[si]) / tot_end for si in range(n_sel)}

        # Benchmark returns over exact same [i_start, i_end]
        def _bm_ret(bm_key):
            barr = px_adj.get(bm_key)
            if barr is None:
                return 0.0
            # forward-fill lookup
            b0 = barr[i_start] if not np.isnan(barr[i_start]) else barr[max(0, i_start - 3):i_start + 1][~np.isnan(barr[max(0, i_start - 3):i_start + 1])][-1]
            b1 = barr[i_end] if not np.isnan(barr[i_end]) else barr[max(0, i_end - 3):i_end + 1][~np.isnan(barr[max(0, i_end - 3):i_end + 1])][-1]
            return float(b1 / b0 - 1.0)

        tr_ret = _bm_ret("TAIEX_TR")
        pr_ret = _bm_ret("TAIEX_PR")
        etf_ret = _bm_ret("0050_TR")

        monthly_records.append({
            "year": yr,
            "month": mo,
            "label": lbl,
            "start_date": trading_days[i_start],
            "end_date": trading_days[i_end],
            "n_stocks": n_sel,
            "turnover_pct": round(one_way_to * 100.0, 1),
            "ret_gross_pct": round(period_ret_gross * 100.0, 2),
            "ret_net_pct": round(period_ret_net * 100.0, 2),
            "taiex_tr_pct": round(tr_ret * 100.0, 2),
            "taiex_pr_pct": round(pr_ret * 100.0, 2),
            "etf_0050_pct": round(etf_ret * 100.0, 2),
            "alpha_net_vs_tr_pct": round((period_ret_net - tr_ret) * 100.0, 2),
            "sample_stocks": selected[:8],
        })

    # Compute daily MDD, annualized volatility, Sharpe, MAR
    dg = np.array(daily_gross, dtype=np.float64)
    dn = np.array(daily_net, dtype=np.float64)
    peak_g = np.maximum.accumulate(dg)
    peak_n = np.maximum.accumulate(dn)
    mdd_gross = float(np.min((dg - peak_g) / peak_g)) * 100.0
    mdd_net = float(np.min((dn - peak_n) / peak_n)) * 100.0

    n_trading_days = max(1, len(dn) - 1)
    years_elapsed = n_trading_days / 244.0  # Taiwan ~244 trading days/year
    tot_ret_gross = (eq_gross - 1.0) * 100.0
    tot_ret_net = (eq_net - 1.0) * 100.0
    cagr_net = ((eq_net ** (1.0 / years_elapsed)) - 1.0) * 100.0 if (years_elapsed > 0 and eq_net > 0) else 0.0

    d_rets = np.diff(dn) / dn[:-1] if len(dn) > 1 else np.zeros(1)
    vol_ann = float(np.std(d_rets, ddof=1) * math.sqrt(244.0)) * 100.0 if len(d_rets) > 2 else 0.0
    sharpe = (float(np.mean(d_rets)) / float(np.std(d_rets, ddof=1)) * math.sqrt(244.0)) if (len(d_rets) > 2 and np.std(d_rets, ddof=1) > 0) else 0.0
    mar_net = (cagr_net / abs(mdd_net)) if abs(mdd_net) > 0.01 else 0.0

    win_months = sum(1 for m in monthly_records if m["ret_net_pct"] > m["taiex_tr_pct"])
    avg_holdings = float(np.mean([m["n_stocks"] for m in monthly_records])) if monthly_records else 0.0

    return {
        "start_date": daily_dates[0],
        "end_date": daily_dates[-1],
        "n_months": len(monthly_records),
        "avg_holdings": round(avg_holdings, 1),
        "total_return_gross_pct": round(tot_ret_gross, 2),
        "total_return_net_pct": round(tot_ret_net, 2),
        "cagr_net_pct": round(cagr_net, 2),
        "mdd_gross_pct": round(mdd_gross, 2),
        "mdd_net_pct": round(mdd_net, 2),
        "vol_ann_pct": round(vol_ann, 2),
        "sharpe": round(sharpe, 2),
        "mar_net": round(mar_net, 2),
        "total_turnover_pct": round(total_turnover_one_way * 100.0, 1),
        "beat_taiex_tr_months": f"{win_months}/{len(monthly_records)}",
        "missing_price_qualified_count": len(missing_price_qualified),
        "missing_price_samples": missing_price_qualified[:15],
        "monthly": monthly_records,
        "_pos_set": selected_positions_set,
    }


def compute_benchmark_stats(schedule: List[Tuple[int, int, int, int]], bm_key: str, px_adj: Dict[str, np.ndarray]) -> Dict[str, float]:
    i0 = schedule[0][2]
    i1 = schedule[-1][3]
    arr = px_adj[bm_key][i0:i1 + 1].copy()
    # forward fill any NaNs
    for k in range(1, len(arr)):
        if np.isnan(arr[k]):
            arr[k] = arr[k - 1]
    valid = arr[~np.isnan(arr)]
    if len(valid) < 2:
        return {}
    rel = valid / valid[0]
    tot_ret = float(rel[-1] - 1.0) * 100.0
    yrs = max(1, len(valid) - 1) / 244.0
    cagr = float((rel[-1] ** (1.0 / yrs)) - 1.0) * 100.0
    pk = np.maximum.accumulate(rel)
    mdd = float(np.min((rel - pk) / pk)) * 100.0
    d_rets = np.diff(rel) / rel[:-1]
    vol = float(np.std(d_rets, ddof=1) * math.sqrt(244.0)) * 100.0
    sharpe = float(np.mean(d_rets) / np.std(d_rets, ddof=1) * math.sqrt(244.0)) if np.std(d_rets, ddof=1) > 0 else 0.0
    mar = cagr / abs(mdd) if abs(mdd) > 0.01 else 0.0
    return {
        "total_return_pct": round(tot_ret, 2),
        "cagr_pct": round(cagr, 2),
        "mdd_pct": round(mdd, 2),
        "vol_ann_pct": round(vol, 2),
        "sharpe": round(sharpe, 2),
        "mar": round(mar, 2),
    }


def compute_equal_weight_universe_benchmark(
    schedule: List[Tuple[int, int, int, int]],
    active_in_ym: Dict[str, Set[str]],
    px_adj: Dict[str, np.ndarray],
) -> Dict[str, Any]:
    """Counterfactual Equal-Weight All-Non-Financial-Universe benchmark rebalanced on exact same monthly revenue dates!"""
    eq = 1.0
    daily = [1.0]
    monthly_rets = []
    for yr, mo, i_start, i_end in schedule:
        (eff_ym, _), _, _ = get_checkpoint_pair_for_month(yr, mo)
        sids = [
            sid for sid in active_in_ym.get(eff_ym, set())
            if sid in px_adj and not np.isnan(px_adj[sid][i_start])
        ]
        span = i_end - i_start
        if not sids or span <= 0:
            daily.extend([eq] * max(0, span))
            monthly_rets.append(0.0)
            continue
        rel_mat = np.ones((len(sids), span + 1), dtype=np.float64)
        for si, sid in enumerate(sids):
            arr = px_adj[sid]
            p0 = arr[i_start]
            lp = p0
            for k in range(1, span + 1):
                pk = arr[i_start + k]
                if not np.isnan(pk) and pk > 0:
                    lp = pk
                rel_mat[si, k] = lp / p0
        prel = rel_mat.mean(axis=0)
        for k in range(1, span + 1):
            daily.append(eq * float(prel[k]))
        m_ret = float(prel[-1] - 1.0)
        monthly_rets.append(round(m_ret * 100.0, 2))
        eq *= float(prel[-1])

    da = np.array(daily, dtype=np.float64)
    pk = np.maximum.accumulate(da)
    mdd = float(np.min((da - pk) / pk)) * 100.0
    yrs = max(1, len(da) - 1) / 244.0
    tot_ret = (eq - 1.0) * 100.0
    cagr = ((eq ** (1.0 / yrs)) - 1.0) * 100.0
    d_rets = np.diff(da) / da[:-1]
    sharpe = float(np.mean(d_rets) / np.std(d_rets, ddof=1) * math.sqrt(244.0)) if np.std(d_rets, ddof=1) > 0 else 0.0
    return {
        "total_return_pct": round(tot_ret, 2),
        "cagr_pct": round(cagr, 2),
        "mdd_pct": round(mdd, 2),
        "sharpe": round(sharpe, 2),
        "mar": round(cagr / abs(mdd), 2) if abs(mdd) > 0.01 else 0.0,
        "monthly_pct": monthly_rets,
    }


def build_year_schedule(trading_days: List[str], date_to_idx: Dict[str, int], year: int) -> List[Tuple[int, int, int, int]]:
    """
    Build the 12 monthly revenue-announcement intervals for `year`:
    Jan ~11, `year` -> Feb ~11, `year` -> ... -> Dec ~11, `year` -> Jan ~11, `year+1` (or latest trading day for 2026).
    """
    reb_dates = [find_rebalance_date(trading_days, year, m, post_deadline_t1=True) for m in range(1, 13)]
    if year < 2026:
        end_d = find_rebalance_date(trading_days, year + 1, 1, post_deadline_t1=True)
    else:
        end_d = trading_days[-1]
    reb_dates.append(end_d)

    sched = []
    for m in range(1, 13):
        i0 = date_to_idx[reb_dates[m - 1]]
        i1 = date_to_idx[reb_dates[m]]
        if i1 > i0:
            sched.append((year, m, i0, i1))
    return sched


def main():
    cfg, exempt_codes, companies, rev_map, active_in_ym, q_map, trading_days, date_to_idx, px_adj, px_val_twd = load_all_data()

    test_years = [2018, 2021, 2022, 2023, 2024, 2025, 2026]
    schedules_by_yr = {yr: build_year_schedule(trading_days, date_to_idx, yr) for yr in test_years}
    oos_full_schedule = [step for yr in (2021, 2022, 2023, 2024, 2025, 2026) for step in schedules_by_yr[yr]]

    # Collect all unique (eff_ym, eff_yq) states needed
    states_needed: Set[Tuple[str, str]] = set()
    for yr in test_years:
        for _, mo, _, _ in schedules_by_yr[yr]:
            c_st, p_st, _ = get_checkpoint_pair_for_month(yr, mo)
            states_needed.add(c_st)
            states_needed.add(p_st)

    snap_cache = precompute_snapshots(states_needed, cfg, exempt_codes, companies, rev_map, active_in_ym, q_map)

    report: Dict[str, Any] = {"years": {}, "oos_2021_2026": {}, "ablation_plateau_oos": []}

    print("\n==================== YEAR-BY-YEAR SUMMARY (Book Standard >=3.00, No C, No Drop >=0.30) ====================", flush=True)
    for yr in test_years:
        sched = schedules_by_yr[yr]
        res_base = simulate_period_schedule(sched, snap_cache, trading_days, px_adj, px_val_twd, min_score=3.00)
        res_strict = simulate_period_schedule(sched, snap_cache, trading_days, px_adj, px_val_twd, min_score=3.20)
        res_top20 = simulate_period_schedule(sched, snap_cache, trading_days, px_adj, px_val_twd, min_score=3.00, top_n=20, min_adv_twd=1e7)
        bm_tr = compute_benchmark_stats(sched, "TAIEX_TR", px_adj)
        bm_pr = compute_benchmark_stats(sched, "TAIEX_PR", px_adj)
        bm_0050 = compute_benchmark_stats(sched, "0050_TR", px_adj)
        bm_ew = compute_equal_weight_universe_benchmark(sched, active_in_ym, px_adj)

        res_base.pop("_pos_set", None)
        res_strict.pop("_pos_set", None)
        res_top20.pop("_pos_set", None)
        report["years"][str(yr)] = {
            "baseline_30": res_base,
            "strict_32": res_strict,
            "top20_liquid": res_top20,
            "taiex_tr": bm_tr,
            "taiex_pr": bm_pr,
            "etf_0050": bm_0050,
            "ew_universe": bm_ew,
        }
        print(
            f"[{yr}] ({res_base['start_date']}..{res_base['end_date']}) "
            f"AvgN={res_base['avg_holdings']:5.1f} | "
            f"Geju>=3.0 Gross={res_base['total_return_gross_pct']:+6.2f}% Net={res_base['total_return_net_pct']:+6.2f}% (MDD {res_base['mdd_net_pct']:6.2f}%) | "
            f"Geju>=3.2 Net={res_strict['total_return_net_pct']:+6.2f}% | "
            f"Top20 Net={res_top20['total_return_net_pct']:+6.2f}% | "
            f"TAIEX_TR(含息)={bm_tr['total_return_pct']:+6.2f}% (MDD {bm_tr['mdd_pct']:6.2f}%) | "
            f"TAIEX_PR={bm_pr['total_return_pct']:+6.2f}% | "
            f"EW_Mkt={bm_ew['total_return_pct']:+6.2f}% | "
            f"MissingPx={res_base['missing_price_qualified_count']}",
            flush=True,
        )

    # Full 2021-2026 Out-of-Sample Unrestricted Parameter & Counterfactual Ablation Grid (quant-critical-audit Gates 3, 4, 5)
    print("\n==================== 2021-2026 PURE OUT-OF-SAMPLE (72 MONTHS) ABLATION & PLATEAU AUDIT ====================", flush=True)
    bm_oos_tr = compute_benchmark_stats(oos_full_schedule, "TAIEX_TR", px_adj)
    bm_oos_pr = compute_benchmark_stats(oos_full_schedule, "TAIEX_PR", px_adj)
    bm_oos_0050 = compute_benchmark_stats(oos_full_schedule, "0050_TR", px_adj)
    bm_oos_ew = compute_equal_weight_universe_benchmark(oos_full_schedule, active_in_ym, px_adj)
    report["oos_2021_2026"]["benchmarks"] = {
        "taiex_tr": bm_oos_tr,
        "taiex_pr": bm_oos_pr,
        "etf_0050": bm_oos_0050,
        "ew_universe": bm_oos_ew,
    }
    print(
        f"[OOS Benchmark 2021-2026] TAIEX_TR(含息): Tot={bm_oos_tr['total_return_pct']:+7.2f}% CAGR={bm_oos_tr['cagr_pct']:+6.2f}% MDD={bm_oos_tr['mdd_pct']:6.2f}% MAR={bm_oos_tr['mar']:.2f} | "
        f"EW_Universe: Tot={bm_oos_ew['total_return_pct']:+7.2f}% CAGR={bm_oos_ew['cagr_pct']:+6.2f}% MDD={bm_oos_ew['mdd_pct']:6.2f}% MAR={bm_oos_ew['mar']:.2f} | "
        f"0050_TR: Tot={bm_oos_0050['total_return_pct']:+7.2f}% CAGR={bm_oos_0050['cagr_pct']:+6.2f}%",
        flush=True,
    )

    base_oos = simulate_period_schedule(oos_full_schedule, snap_cache, trading_days, px_adj, px_val_twd, min_score=3.00)
    base_pos_set = base_oos["_pos_set"]

    variants = [
        ("Threshold >= 2.50 (寬鬆對照)", dict(min_score=2.50)),
        ("Threshold >= 2.80 (邊界下緣)", dict(min_score=2.80)),
        ("Threshold >= 3.00 (原書標準三道門檻 Baseline)", dict(min_score=3.00)),
        ("Threshold >= 3.20 (原書嚴格門檻)", dict(min_score=3.20)),
        ("Threshold >= 3.33 (高標高原)", dict(min_score=3.33)),
        ("Threshold >= 3.50 (極高分門檻)", dict(min_score=3.50)),
        ("Threshold >= 3.67 (頂尖滿分群)", dict(min_score=3.67)),
        ("Ablation: 無門檻2 (允許單項 C=0分)", dict(min_score=3.00, require_no_zero=False)),
        ("Ablation: 無門檻3 (不剔除退步>=0.30)", dict(min_score=3.00, max_drop=None)),
        ("Filter: 排除營建與KY股 (>=3.00)", dict(min_score=3.00, exclude_construction_ky=True)),
        ("Filter: 流動性濾網 ADV>=1000萬 (>=3.00)", dict(min_score=3.00, min_adv_twd=1e7)),
        ("Portfolio: Top 30 精選等權 (ADV>=1000萬)", dict(min_score=3.00, top_n=30, min_adv_twd=1e7)),
        ("Portfolio: Top 20 精選等權 (ADV>=1000萬)", dict(min_score=3.00, top_n=20, min_adv_twd=1e7)),
        ("Cadence: 改為每季財報日換倉 (>=3.00)", dict(min_score=3.00, quarterly_only=True)),
    ]

    for v_name, kwargs in variants:
        r = simulate_period_schedule(oos_full_schedule, snap_cache, trading_days, px_adj, px_val_twd, **kwargs)
        pos_s = r.pop("_pos_set")
        diff_n = len(pos_s ^ base_pos_set)
        summary_row = {
            "variant": v_name,
            "avg_holdings": r["avg_holdings"],
            "diff_stock_months_vs_base": diff_n,
            "total_return_gross_pct": r["total_return_gross_pct"],
            "total_return_net_pct": r["total_return_net_pct"],
            "cagr_net_pct": r["cagr_net_pct"],
            "mdd_net_pct": r["mdd_net_pct"],
            "sharpe": r["sharpe"],
            "mar_net": r["mar_net"],
            "total_turnover_pct": r["total_turnover_pct"],
            "beat_taiex_tr_months": r["beat_taiex_tr_months"],
        }
        report["ablation_plateau_oos"].append(summary_row)
        print(
            f"  {v_name:40s} | AvgN={r['avg_holdings']:5.1f} | diffN={diff_n:5d} | Gross={r['total_return_gross_pct']:+7.2f}% | "
            f"Net={r['total_return_net_pct']:+7.2f}% | CAGR={r['cagr_net_pct']:+6.2f}% | "
            f"MDD={r['mdd_net_pct']:6.2f}% | Sharpe={r['sharpe']:.2f} | MAR={r['mar_net']:.2f} | TO={r['total_turnover_pct']:5.0f}%",
            flush=True,
        )

    with open(OUT_REPORT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\nSaved full backtest audit report -> {OUT_REPORT_JSON}", flush=True)


if __name__ == "__main__":
    main()
