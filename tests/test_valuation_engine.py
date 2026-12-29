"""
Unit & Integration Verification for Jiangxing (4528) Forward EPS & Historical P/E Band Valuation Engine.

Verifies:
1. PDF Page 13 outlier P/E trimming (`_compute_trimmed_pe_band` crossing out 2015 26.46x spike).
2. PDF Page 4, 11, 13 3-part full-year EPS splicing & High(-5%)/Low(+10%) fulfillment math.
3. Non-NT$10 par value (`5536` NT$5 par, `6415` NT$2.5 par) implied weighted-average shares accuracy.
4. Loss-making (`4528` in 2026) and construction (`is_construction`) guardrails & base Six-Indicator purity.
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from scorer import _compute_trimmed_pe_band, evaluate_valuation  # noqa: E402


def test_pdf_p13_pe_outlier_trimming() -> None:
    # Exact 2012-2016 data from Jiangxing 4528 PDF Page 13:
    # 2012: EPS 0.88, H 15.02 (17.07x), L 12.11 (13.76x)
    # 2013: EPS 1.49, H 24.60 (16.51x), L 13.70 (9.19x)
    # 2014: EPS 2.43, H 47.75 (19.65x), L 21.85 (8.99x)
    # 2015: EPS 2.46, H 65.10 (26.46x -> crossed out!), L 34.45 (14.00x)
    # 2016: EPS 3.31, H 61.80 (18.67x), L 37.80 (11.42x)
    rows = [
        {"year": 2012, "pe_high": 17.07, "pe_low": 13.76},
        {"year": 2013, "pe_high": 16.51, "pe_low": 9.19},
        {"year": 2014, "pe_high": 19.65, "pe_low": 8.99},
        {"year": 2015, "pe_high": 26.46, "pe_low": 14.00},
        {"year": 2016, "pe_high": 18.67, "pe_low": 11.42},
    ]
    pe_lo, pe_hi, trim_lo, trim_hi = _compute_trimmed_pe_band(rows, trim_outliers=True)
    assert 2015 in trim_hi, f"Expected 2015 26.46x spike to be trimmed, got {trim_hi}"
    assert trim_lo == set(), f"Expected no low PE trimmed, got {trim_lo}"
    assert abs(pe_hi - 17.98) <= 0.02, f"Expected trimmed PE_H ~17.98, got {pe_hi}"
    assert abs(pe_lo - 11.47) <= 0.02, f"Expected PE_L ~11.47, got {pe_lo}"


def test_pdf_p11_three_part_splicing_and_fulfillment() -> None:
    # Synthetic setup reproducing PDF May-2017 mid-year checkpoint:
    # Q1 known, Apr-May monthly revenue known, Jun-Dec remaining months projected by conservative YoY
    comp = {
        "stock_id": "9999",
        "name": "測試鍛造",
        "close_price": 57.10,
        "is_construction": False,
    }
    # 2016 monthly revenues (in NT$ thousand): Jan-Mar=550,000; Apr-May=380,000; Jun-Dec=1,328,000 (13.28 億)
    revs = {}
    for m, val in [
        (1, 180000), (2, 170000), (3, 200000),
        (4, 190000), (5, 190000),
        (6, 180000), (7, 185000), (8, 190000), (9, 195000), (10, 190000), (11, 193000), (12, 195000),
    ]:
        revs[f"2016-{m:02d}"] = {"rev_curr": val, "yoy_pct": 10.0}
    # 2017 Jan-May revenues (Apr+May = 655,000 thousand = 6.55 億)
    for m, val, yoy in [
        (1, 210000, 16.7), (2, 200000, 17.6), (3, 220000, 10.0),
        (4, 325000, 15.0), (5, 330000, 2.50),
    ]:
        revs[f"2017-{m:02d}"] = {"rev_curr": val, "yoy_pct": yoy}

    # 8 quarters ending 2017Q1 with stable ~12.0% net margin, positive FCF, capital 765,000 thousand (7.65 億, 76,500k shares)
    qs = []
    for yq in ["2015Q2", "2015Q3", "2015Q4", "2016Q1", "2016Q2", "2016Q3", "2016Q4"]:
        qs.append({
            "yq": yq,
            "revenue": 600000.0,
            "op_income": 90000.0,
            "op_margin": 15.0,
            "pretax_income": 90000.0,
            "non_op_income": 0.0,
            "net_income": 72000.0,  # 12.0% net margin
            "eps": round(72000.0 / 76500.0, 2),
            "common_stock": 765000.0,
            "fcf": 45000.0,
        })
    # 2017Q1 actual: NI = 83,000 thousand (0.83 億), revenue = 691,667, EPS = 1.08, NM = 12.0% on avg
    qs.append({
        "yq": "2017Q1",
        "revenue": 691667.0,
        "op_income": 103000.0,
        "op_margin": 14.9,
        "pretax_income": 103000.0,
        "non_op_income": 0.0,
        "net_income": 83000.0,  # 12.0%
        "eps": 1.08,
        "common_stock": 765000.0,
        "fcf": 50000.0,
    })

    curr_snap = {
        "ym": "2017-05",
        "yq": "2017Q1",
        "is_complete": True,
        "has_zero_item": False,
        "rev_periods_6": [
            {"label": "2016/11", "yoy": 20.0, "rev_m": 193.0},
            {"label": "2016/12", "yoy": 18.0, "rev_m": 195.0},
            {"label": "2017/01-02", "yoy": 17.1, "rev_m": 410.0},
            {"label": "2017/03", "yoy": 10.0, "rev_m": 220.0},
            {"label": "2017/04", "yoy": 15.0, "rev_m": 325.0},
            {"label": "2017/05", "yoy": 2.50, "rev_m": 330.0},
        ],
    }
    annual_rows = [
        {"year": 2012, "eps": 0.88, "high_price": 15.02, "low_price": 12.11, "is_ytd": 0},
        {"year": 2013, "eps": 1.49, "high_price": 24.60, "low_price": 13.70, "is_ytd": 0},
        {"year": 2014, "eps": 2.43, "high_price": 47.75, "low_price": 21.85, "is_ytd": 0},
        {"year": 2015, "eps": 2.46, "high_price": 65.10, "low_price": 34.45, "is_ytd": 0},
        {"year": 2016, "eps": 3.31, "high_price": 61.80, "low_price": 37.80, "is_ytd": 0},
        {"year": 2017, "eps": None, "high_price": 62.50, "low_price": 51.00, "is_ytd": 1},
    ]

    val = evaluate_valuation(
        comp=comp,
        revs=revs,
        qs=qs,
        annual_rows=annual_rows,
        curr_snap=curr_snap,
        avg_score=3.33,
        investable=True,
        aux_warnings=[],
    )
    assert val["available"] is True
    # Conservative Rev YoY = min(avg6=13.77%, latest=2.50%) = 2.50% (PDF Page 4!)
    assert abs(val["est_rev_yoy_pct"] - 2.50) < 0.05
    # Spliced NI = 83.0M + 655.0M*12% + (1328.0M * 1.025)*12% = 83.0 + 78.6 + 163.344 = 324.944M
    # EPS = 324,944k / 76,500k shares = 4.25 (PDF Page 11 exact 4.25!)
    ch = val["curr_horizon"]
    assert abs(ch["est_eps"] - 4.25) <= 0.03, f"Expected PDF p.11 EPS ~4.25, got {ch['est_eps']}"
    assert val["confidence"] == "HIGH"
    assert abs(val["high_fulfill_px"] - round(val["target_high"] / 1.05, 2)) <= 0.02
    assert abs(val["low_fulfill_px"] - round(val["target_low"] * 1.10, 2)) <= 0.02
    assert val["band_pos_pct"] < 50.0  # 57.10 is below midpoint of ~48.7..76.4 -> reward > risk!
    assert val["sweet_spot"] is True


def test_5340_pe_low_outlier_symmetry() -> None:
    # Exact 2021-2025 valid annual rows for 5340 建榮 (2023 EPS=0.13 excluded earlier)
    # 2021: EPS 0.27 -> PE_L 105.93x, PE_H 188.15x (micro-EPS spike must be trimmed on BOTH sides!)
    # 2022: EPS 0.43 -> PE_L 51.16x, PE_H 87.44x
    # 2024: EPS 0.78 -> PE_L 46.28x, PE_H 86.15x
    # 2025: EPS 1.19 -> PE_L 21.97x, PE_H 62.77x (normalized year must NOT be dropped!)
    rows = [
        {"year": 2021, "pe_low": 105.93, "pe_high": 188.15},
        {"year": 2022, "pe_low": 51.16, "pe_high": 87.44},
        {"year": 2024, "pe_low": 46.28, "pe_high": 86.15},
        {"year": 2025, "pe_low": 21.97, "pe_high": 62.77},
    ]
    pe_lo, pe_hi, trim_lo, trim_hi = _compute_trimmed_pe_band(rows, trim_outliers=True)
    assert 2021 in trim_hi and 2021 in trim_lo, f"Expected 2021 trimmed on both sides, got hi={trim_hi}, lo={trim_lo}"
    assert 2025 not in trim_lo, f"Expected normalized 2025 low PE to be preserved, got lo={trim_lo}"
    assert abs(pe_lo - 39.80) <= 0.05, f"Expected pe_lo ~39.80, got {pe_lo}"
    assert abs(pe_hi - 78.79) <= 0.05, f"Expected pe_hi ~78.79, got {pe_hi}"


def test_scored_market_payload_integrity() -> None:
    path = os.path.join(ROOT, "data", "scored_market.json")
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)

    sm = payload["summary"]
    by_id = {s["stock_id"]: s for s in payload["stocks"]}

    # Base Six-Indicator purity
    assert sm["scored_complete"] == 1872
    assert sm["investable_ge_30"] == 206
    assert sm["investable_strict_ge_32"] == 103
    actual_sweet = sum(1 for s in payload["stocks"] if (s.get("valuation") or {}).get("sweet_spot"))
    assert sm["sweet_spot_count"] == actual_sweet and actual_sweet > 0

    # Zero inverted 5Y PE bands (pe_low_5y >= pe_high_5y) across entire market
    inverted_pe = [
        (s["stock_id"], s["valuation"]["pe_low_5y"], s["valuation"]["pe_high_5y"])
        for s in payload["stocks"]
        if (s.get("valuation") or {}).get("pe_low_5y") is not None
        and (s.get("valuation") or {}).get("pe_high_5y") is not None
        and s["valuation"]["pe_low_5y"] >= s["valuation"]["pe_high_5y"]
    ]
    assert inverted_pe == [], f"Found inverted 5Y PE bands: {inverted_pe[:5]}"

    # 5340 建榮: symmetric trimming + EXTREME_LOW zone (dist_l < -20%) + never sweet_spot
    s5340 = by_id["5340"]
    v5340 = s5340["valuation"]
    assert abs(v5340["pe_low_5y"] - 39.80) <= 0.05, f"5340 pe_low_5y={v5340['pe_low_5y']} != ~39.80"
    assert v5340["dist_l_pct"] < -20.0, f"5340 dist_l_pct={v5340['dist_l_pct']} expected < -20%"
    assert v5340["zone"] == "EXTREME_LOW", f"5340 zone={v5340['zone']} != EXTREME_LOW"
    assert v5340["sweet_spot"] is False

    # 2207 和泰車: direct dist_L = -15.6% (NOT width-distorted -49.3%) -> BELOW_L
    s2207 = by_id["2207"]
    v2207 = s2207["valuation"]
    assert abs(v2207["dist_l_pct"] - (-15.6)) <= 0.3, f"2207 dist_l_pct={v2207['dist_l_pct']} != ~-15.6"
    assert abs(v2207["dist_h_pct"] - (-35.9)) <= 0.3, f"2207 dist_h_pct={v2207['dist_h_pct']} != ~-35.9"
    assert v2207["zone"] == "BELOW_L", f"2207 zone={v2207['zone']} != BELOW_L"

    # 6863 永道-KY: Ch.22 false positive cleared + dist_L = -8.7% -> BELOW_L (no longer false EXTREME_LOW from upside>=100)
    s6863 = by_id["6863"]
    w6863 = [w for w in (s6863.get("aux_warnings") or []) if w.get("code") == "INTANGIBLE_SURGE"]
    assert w6863 == [], f"6863 should not trigger INTANGIBLE_SURGE: {w6863}"
    v6863 = s6863["valuation"]
    assert abs(v6863["dist_l_pct"] - (-8.7)) <= 0.3, f"6863 dist_l_pct={v6863['dist_l_pct']} != ~-8.7"
    assert v6863["zone"] == "BELOW_L", f"6863 zone={v6863['zone']} != BELOW_L"

    # EXTREME_LOW stocks never enter sweet_spot; every sweet_spot must be BELOW_L or L_TO_MID
    ext_sweet = [
        s["stock_id"]
        for s in payload["stocks"]
        if (s.get("valuation") or {}).get("zone") == "EXTREME_LOW"
        and (s.get("valuation") or {}).get("sweet_spot")
    ]
    assert ext_sweet == [], f"EXTREME_LOW stocks must not be sweet_spot: {ext_sweet}"
    bad_sweet = [
        (s["stock_id"], (s.get("valuation") or {}).get("zone"))
        for s in payload["stocks"]
        if (s.get("valuation") or {}).get("sweet_spot")
        and (s.get("valuation") or {}).get("zone") not in ("BELOW_L", "L_TO_MID")
    ]
    assert bad_sweet == [], f"sweet_spot outside Z1+Z2: {bad_sweet[:5]}"

    # 2330 TSMC + 12-period val_history consistency
    tsmc = by_id["2330"]
    tv = tsmc["valuation"]
    assert tv["available"] is True and tv["confidence"] == "HIGH"
    assert tv["curr_horizon"]["est_eps"] > 80 and tv["pe_high_5y"] > tv["pe_low_5y"]
    assert tv["dist_l_pct"] is not None and tv["dist_h_pct"] is not None and tv["target_mid"] is not None
    vh = tv.get("val_history") or []
    assert len(vh) == 12, f"Expected 12 val_history checkpoints, got {len(vh)}"
    assert vh[-1]["eps"] == tv["curr_horizon"]["est_eps"]
    assert vh[-1]["tl"] == tv["target_low"] and vh[-1]["th"] == tv["target_high"]
    assert vh[-1]["px"] == tsmc["close_price"]
    assert vh[-1]["dist_l"] == tv["dist_l_pct"] and vh[-1]["dist_h"] == tv["dist_h_pct"]

    # Ensure zero 9.99x sentinel artifacts when price <= target_low
    below_low_rr = [
        s["stock_id"]
        for s in payload["stocks"]
        if (s.get("valuation") or {}).get("downside_pct") is not None
        and s["valuation"]["downside_pct"] >= 0
        and s["valuation"].get("reward_risk") == 9.99
    ]
    assert below_low_rr == [], f"Found 9.99x sentinel on below-low stocks: {below_low_rr[:5]}"

    # Non-NT$10 par stocks (5536 NT$5 par, 6415 NT$2.5 par)
    for sid, expected_par in [("5536", 5.0), ("6415", 2.5)]:
        if sid in by_id:
            sv = by_id[sid]["valuation"]
            assert abs(sv["implied_par"] - expected_par) <= 0.3, f"{sid} par={sv['implied_par']} != {expected_par}"

    # Loss-making 4528 Jiangxing in 2026: safely marked NA without negative P/E trap
    jx = by_id["4528"]
    jv = jx["valuation"]
    assert jv["confidence"] == "NA" and jv["zone"] == "NA"
    assert jv["target_low"] is None and jv["target_high"] is None
    assert len(jv.get("val_history") or []) == 12

    # Construction stocks never enter sweet_spot
    const_sweet = [
        s["stock_id"]
        for s in payload["stocks"]
        if s.get("is_construction") and (s.get("valuation") or {}).get("sweet_spot")
    ]
    assert const_sweet == [], f"Construction stocks must not be sweet_spot: {const_sweet}"


def test_year_rollover_incomplete_annual_excluded() -> None:
    comp = {"stock_id": "8888", "name": "跨年測試", "close_price": 100.0, "is_construction": False}
    revs = {}
    for yr in (2025, 2026):
        for m in range(1, 13):
            revs[f"{yr}-{m:02d}"] = {"rev_curr": 100000.0, "yoy_pct": 10.0}
    revs["2027-01"] = {"rev_curr": 110000.0, "yoy_pct": 10.0}
    revs["2027-02"] = {"rev_curr": 110000.0, "yoy_pct": 10.0}

    qs = []
    for yq in ("2025Q1", "2025Q2", "2025Q3", "2025Q4", "2026Q1", "2026Q2", "2026Q3"):
        qs.append({
            "yq": yq,
            "revenue": 300000.0,
            "op_income": 45000.0,
            "op_margin": 15.0,
            "pretax_income": 45000.0,
            "non_op_income": 0.0,
            "net_income": 36000.0,
            "eps": 1.80,
            "common_stock": 200000.0,
            "fcf": 20000.0,
        })

    # Simulate 2027-01-03 state: 2026 is is_ytd=0 with eps=None (2026Q4 due Mar 31), 2027 is is_ytd=1
    annual_rows = [
        {"year": 2021, "eps": 4.0, "high_price": 60.0, "low_price": 40.0, "is_ytd": 0},
        {"year": 2022, "eps": 4.5, "high_price": 67.5, "low_price": 45.0, "is_ytd": 0},
        {"year": 2023, "eps": 5.0, "high_price": 75.0, "low_price": 50.0, "is_ytd": 0},
        {"year": 2024, "eps": 5.5, "high_price": 82.5, "low_price": 55.0, "is_ytd": 0},
        {"year": 2025, "eps": 6.0, "high_price": 90.0, "low_price": 60.0, "is_ytd": 0},
        {"year": 2026, "eps": None, "high_price": 120.0, "low_price": 70.0, "is_ytd": 0},
        {"year": 2027, "eps": None, "high_price": 102.0, "low_price": 98.0, "is_ytd": 1},
    ]
    rev_p6 = [{"label": f"2026/{m:02d}", "yoy": 10.0, "rev_m": 100.0} for m in range(7, 13)]
    val_jan = evaluate_valuation(
        comp=comp,
        revs=revs,
        qs=qs,
        annual_rows=annual_rows,
        curr_snap={"ym": "2026-12", "yq": "2026Q3", "is_complete": True, "has_zero_item": False, "rev_periods_6": rev_p6},
        avg_score=3.5,
        investable=True,
        aux_warnings=[],
    )
    assert [r["year"] for r in val_jan["hist_years"]] == [2021, 2022, 2023, 2024, 2025], (
        f"Incomplete 2026 must not enter hist_years: {[r['year'] for r in val_jan['hist_years']]}"
    )
    assert val_jan["curr_horizon"]["year"] == 2026
    assert val_jan["next_horizon"]["year"] == 2027
    # 2026 H/L (70..120) preserved for 2026 fulfillment even though 2027 is is_ytd=1
    assert val_jan["curr_horizon"]["high_fulfilled"] is True
    assert val_jan["curr_horizon"]["low_fulfilled"] is True

    # Simulate 2027-03-11 state: 2027-02 merged revenue is active -> rolls to 2027E/2028E
    rev_p6_feb = rev_p6[1:] + [{"label": "2027/01-02", "yoy": 10.0, "rev_m": 220.0}]
    val_mar = evaluate_valuation(
        comp=comp,
        revs=revs,
        qs=qs,
        annual_rows=annual_rows,
        curr_snap={"ym": "2027-02", "yq": "2026Q3", "is_complete": True, "has_zero_item": False, "rev_periods_6": rev_p6_feb},
        avg_score=3.5,
        investable=True,
        aux_warnings=[],
    )
    assert val_mar["curr_horizon"]["year"] == 2027
    assert val_mar["next_horizon"]["year"] == 2028
    assert [r["year"] for r in val_mar["hist_years"]] == [2021, 2022, 2023, 2024, 2025]


def test_dual_horizon_market_screening() -> None:
    path = os.path.join(ROOT, "data", "scored_market.json")
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)

    sm = payload["summary"]
    by_id = {s["stock_id"]: s for s in payload["stocks"]}

    assert sm["curr_est_year"] == 2026, f"Expected curr_est_year=2026, got {sm.get('curr_est_year')}"
    assert sm["next_est_year"] == 2027, f"Expected next_est_year=2027, got {sm.get('next_est_year')}"
    assert sm["sweet_spot_count"] == 67, f"Expected sweet_spot_count=67, got {sm.get('sweet_spot_count')}"
    assert sm["sweet_spot_next_count"] == 65, f"Expected sweet_spot_next_count=65, got {sm.get('sweet_spot_next_count')}"

    actual_next_sweet = sum(
        1 for s in payload["stocks"]
        if s.get("status") == "SCORED"
        and not s.get("is_financial")
        and ((s.get("valuation") or {}).get("next_horizon") or {}).get("sweet_spot")
    )
    assert actual_next_sweet == sm["sweet_spot_next_count"]

    tv = by_id["2330"]["valuation"]
    ch, nh = tv["curr_horizon"], tv["next_horizon"]
    assert ch["zone"] == "MID_TO_H" and ch["sweet_spot"] is False
    assert nh["zone"] == "L_TO_MID" and nh["sweet_spot"] is True
    assert nh["year"] == 2027 and ch["year"] == 2026
    assert ch["dist_l_pct"] == tv["dist_l_pct"] and ch["dist_h_pct"] == tv["dist_h_pct"]


def test_freedom_books_enrichment_and_shim_parity() -> None:
    import subprocess
    import types
    sys.path.insert(0, os.path.join(ROOT, "src"))
    try:
        import ocr_extractor  # noqa: F401
    except ModuleNotFoundError:
        stub = types.ModuleType("ocr_extractor")
        stub.StockPhotoExtractor = lambda catalog: None
        stub.norm_tw_name = lambda s: (
            (s or "")
            .replace("臺", "台")
            .replace("－", "-")
            .replace("—", "-")
            .replace("–", "-")
            .replace("＊", "*")
            .replace(" ", "")
            .replace("\u3000", "")
            .upper()
        )
        sys.modules["ocr_extractor"] = stub
    import server as srv

    path = os.path.join(ROOT, "data", "scored_market.json")
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)

    sm = payload["summary"]
    assert sm["scored_complete"] == 1872
    assert sm["investable_ge_30"] == 206
    assert sm["investable_strict_ge_32"] == 103
    assert sm["sweet_spot_count"] == 67
    assert sm["sweet_spot_next_count"] == 65

    by_id = {s["stock_id"]: s for s in payload["stocks"]}

    # 6863 vs 2330 PE window identical hint flag
    assert by_id["6863"]["valuation"]["pe_5y_3y_identical"] is True
    assert by_id["6863"]["valuation"]["pe_valid_years_5y"] == 3
    assert by_id["2330"]["valuation"]["pe_5y_3y_identical"] is False
    assert by_id["2330"]["valuation"]["pe_valid_years_5y"] == 5

    # 2330 financial_health sanity
    tfh = by_id["2330"]["financial_health"]
    assert tfh["market_cap_yi"] is not None and tfh["market_cap_yi"] > 100000
    assert tfh["avg_vol_20d_lots"] is not None and tfh["avg_vol_20d_lots"] > 1000
    assert tfh["cash_m"] is not None and tfh["cash_m"] > 0
    assert tfh["fin_debt_m"] is not None and tfh["fin_debt_m"] >= 0
    assert tfh["ocf_to_ni_pct"] is not None and tfh["ocf_to_ni_pct"] > 80
    assert by_id["2330"]["quarters_6"][-1]["gross_margin"] > 50

    # New warning codes present & zero duplicate pairs
    counts = {}
    for s in payload["stocks"]:
        codes = {w["code"] for w in (s.get("aux_warnings") or [])}
        assert not ("CAPITAL_DILUTION" in codes and "CAPITAL_DILUTION_3Y" in codes), s["stock_id"]
        assert not ("PAPER_PROFIT_OCF" in codes and "CASH_DEPRECIATION_CHECK" in codes), s["stock_id"]
        for c in codes:
            counts[c] = counts.get(c, 0) + 1
    for code in ("CAPITAL_DILUTION_3Y", "AR_TURNOVER_SLUMP", "PAPER_PROFIT_OCF", "DEBT_FINANCED_BURN"):
        assert counts.get(code, 0) > 0, f"Expected >0 hits for {code}, got {counts.get(code, 0)}"

    # Python server.py vs static/api-shim.js 1:1 parity across 20 combos
    srv.load_data()
    combos = [
        {"page_size": "50"},
        {"investable_only": "true"},
        {"strict_only": "true"},
        {"sweet_spot_only": "true", "val_horizon": "curr"},
        {"sweet_spot_only": "true", "val_horizon": "next"},
        {"val_band": "below_mid"},
        {"min_mcap": "20"},
        {"min_mcap": "50"},
        {"min_mcap": "100"},
        {"min_vol20": "100"},
        {"min_vol20": "300"},
        {"min_vol20": "500"},
        {"no_3y_dilution": "true"},
        {"exclude_new_ipo": "true"},
        {"sweet_spot_only": "true", "no_3y_dilution": "true"},
        {"investable_only": "true", "min_mcap": "50", "min_vol20": "300"},
        {"sort": "market_cap_yi", "order": "desc", "page_size": "30"},
        {"sort": "avg_vol_20d_lots", "order": "desc", "page_size": "30"},
        {"sort": "market_cap_yi", "order": "asc", "page_size": "30"},
        {"exclude_ky": "true", "exclude_construction": "true", "no_3y_dilution": "true", "exclude_new_ipo": "true"},
    ]
    py_out = []
    for kw in combos:
        res = srv.api_market(
            q=kw.get("q", ""),
            industry=kw.get("industry", ""),
            min_score=None,
            min_upside=None,
            max_upside=None,
            min_mcap=float(kw["min_mcap"]) if kw.get("min_mcap") else None,
            min_vol20=float(kw["min_vol20"]) if kw.get("min_vol20") else None,
            val_band=kw.get("val_band", ""),
            val_horizon=kw.get("val_horizon", "curr"),
            investable_only=kw.get("investable_only", "false") == "true",
            strict_only=kw.get("strict_only", "false") == "true",
            sweet_spot_only=kw.get("sweet_spot_only", "false") == "true",
            exclude_construction=kw.get("exclude_construction", "false") == "true",
            exclude_ky=kw.get("exclude_ky", "false") == "true",
            exclude_exempt=kw.get("exclude_exempt", "false") == "true",
            no_3y_dilution=kw.get("no_3y_dilution", "false") == "true",
            exclude_new_ipo=kw.get("exclude_new_ipo", "false") == "true",
            include_partial=False,
            sort=kw.get("sort", "avg_score"),
            order=kw.get("order", "desc"),
            page=1,
            page_size=int(kw.get("page_size", "50")),
        )
        py_out.append({
            "total": res["total"],
            "ids": [r["stock_id"] for r in res["results"]],
        })

    node_script = r"""
const fs = require("fs");
const vm = require("vm");
const data = JSON.parse(fs.readFileSync(process.argv[1], "utf8"));
const combos = JSON.parse(process.argv[2]);
const shimCode = fs.readFileSync(process.argv[3], "utf8");
const sandbox = {
  console,
  URL,
  URLSearchParams,
  Response: class {
    constructor(body, init) { this._body = body; this.status = (init && init.status) || 200; this.ok = this.status >= 200 && this.status < 300; }
    async json() { return JSON.parse(this._body); }
  },
  location: { origin: "http://localhost", pathname: "/", href: "http://localhost/" },
  document: { currentScript: null, querySelector: () => null },
  window: null,
  fetch: async () => new sandbox.Response(JSON.stringify(data), { status: 200 }),
};
sandbox.window = sandbox;
vm.runInNewContext(shimCode, sandbox);
(async () => {
  const out = [];
  for (const kw of combos) {
    const qs = new URLSearchParams(kw).toString();
    const resp = await sandbox.window.fetch("/api/market?" + qs);
    const j = await resp.json();
    out.push({ total: j.total, ids: j.results.map(r => r.stock_id) });
  }
  process.stdout.write(JSON.stringify(out));
})();
"""
    proc = subprocess.run(
        ["node", "-e", node_script, path, json.dumps(combos), os.path.join(ROOT, "static", "api-shim.js")],
        capture_output=True,
        text=True,
        check=True,
    )
    js_out = json.loads(proc.stdout)
    for idx, (kw, p, j) in enumerate(zip(combos, py_out, js_out)):
        assert p["total"] == j["total"], f"Combo {idx} {kw}: py total={p['total']} != js total={j['total']}"
        assert p["ids"] == j["ids"], f"Combo {idx} {kw}: stock_id order mismatch"


if __name__ == "__main__":
    test_pdf_p13_pe_outlier_trimming()
    test_pdf_p11_three_part_splicing_and_fulfillment()
    test_5340_pe_low_outlier_symmetry()
    test_scored_market_payload_integrity()
    test_year_rollover_incomplete_annual_excluded()
    test_dual_horizon_market_screening()
    test_freedom_books_enrichment_and_shim_parity()
    print("Valuation Engine Verification: ALL TESTS PASSED (PDF math, 2207/5340/6863 direct L/M/H, Ch.22, par-value scaling, 12-period val_history, rollover, dual-horizon, Freedom Books + 20-combo JS/PY parity)")

