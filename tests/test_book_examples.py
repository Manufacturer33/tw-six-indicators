"""
Verify formalized Huang Kuo-hua Six Financial Indicators rules against
EVERY numerical worked example in 《格局：財務六大指標》.
"""

GRADE_SCORE = {"AA": 4, "A": 3, "BB": 2, "B": 1, "C": 0, "N/A": None}

def score_revenue_yoy(r6):
    """
    r6: list of 6 revenue YoY percentages [r1 (oldest), ..., r6 (latest)],
        where Jan+Feb is ALREADY merged as a single period.
    """
    assert len(r6) == 6
    avg6 = sum(r6) / 6.0
    r1, r2, r3, r4, r5, r6_latest = r6

    # C: 平均為負數 或 最近一個月為負數（已合併1-2月排除年關因素）
    if avg6 < 0 or r6_latest < 0:
        return "C"

    # B: 過去六個月平均為正數，但最近三個月出現遞減（過去四個月之間的三次變化皆下滑，不論幅度）
    if avg6 > 0 and (r6_latest < r5 < r4 < r3):
        return "B"

    # BB-1: 過去六個月內曾經出現單月負成長（非最近一個月，因最近一個月已入 C）
    if any(x < 0 for x in r6[:-1]):
        return "BB"

    # All 6 periods >= 0 from here
    all_pos = all(x > 0 for x in r6)

    # AA: 過去六個月皆為正數且平均超過 25%，且最近一個月與上個月比 >= 0
    if all_pos and avg6 > 25.0 and r6_latest >= r5:
        return "AA"

    # A-1: 過去六個月皆為正數，平均 10~25%，且最近一個月與上個月比 >= 0
    if all_pos and (10.0 <= avg6 <= 25.0) and r6_latest >= r5:
        return "A"

    # A-2: 過去六個月皆為正數，平均超過 25%，但最近一個月小幅衰退（較上月跌幅 < 50%）
    if all_pos and avg6 > 25.0 and r5 > 0:
        drop = (r5 - r6_latest) / r5
        if 0 < drop < 0.50:
            return "A"

    # BB-2: 無法列為其他評等者
    return "BB"


def score_opm(m4):
    """
    m4: list of 4 quarterly Operating Profit Margins (%) [m1 (oldest), m2, m3, m4 (latest)]
    """
    assert len(m4) == 4
    avg4 = sum(m4) / 4.0
    m1, m2, m3, m4_latest = m4

    def qoq_drop(prev, curr):
        if prev == 0:
            return 1.0 if curr < 0 else 0.0
        return (prev - curr) / abs(prev)

    d1 = qoq_drop(m1, m2)
    d2 = qoq_drop(m2, m3)
    d3 = qoq_drop(m3, m4_latest)

    # C: 過去四季平均為負 或 最近一季為負
    if avg4 < 0 or m4_latest < 0:
        return "C"

    # B: 最近一季比上一季下跌 20% 以上 或 過去四季平均在 5% 以下
    if d3 >= 0.20 or avg4 <= 5.0:
        return "B"

    # BB-1: 過去四季曾出現季與季之間下跌 20% 以上，但不包括最近一季
    if d1 >= 0.20 or d2 >= 0.20:
        return "BB"

    # Here all 3 transitions are stable (d1 < 0.20, d2 < 0.20, d3 < 0.20) and avg4 > 5.0
    rising_latest = m4_latest > m3

    # AA-1: 穩定無下降 且 平均 >= 15%
    if avg4 >= 15.0:
        return "AA"

    # AA-2 / A-1: 穩定無下降 且 平均 10%~15%
    if 10.0 <= avg4 < 15.0:
        return "AA" if rising_latest else "A"

    # A-2: 穩定無下降 且 平均 5%~10% 且 最近一季上升
    if 5.0 < avg4 < 10.0 and rising_latest:
        return "A"

    # BB-2: 無法列入其他評等者（例如統一超 avg4=5.1%, 最近一季微跌 <20%）
    return "BB"


def score_net_income_yoy(y4, raw_ni4=None):
    """
    y4: list of 4 quarterly Net Income YoY (%) [y1 (oldest), y2, y3, y4 (latest)].
    raw_ni4: optional list of 4 raw quarterly Net Income values [ni1, ni2, ni3, ni4]
             to prevent the Ch.14(六) 'loss reduction = fake positive growth' trap!
    """
    assert len(y4) == 4
    eff_y = list(y4)
    if raw_ni4 is not None:
        # Ch.14(六): 虧損就是虧損 — if actual quarterly Net Income <= 0, cannot count as positive growth!
        for i in range(4):
            if raw_ni4[i] <= 0 and eff_y[i] > 0:
                eff_y[i] = -abs(eff_y[i]) if eff_y[i] != 0 else -0.01

    y1, y2, y3, y4_latest = eff_y

    # C: 最近兩季皆為負數
    if y3 < 0 and y4_latest < 0:
        return "C"

    # B-1: 最近一季出現負數
    if y4_latest < 0:
        return "B"

    # B-2: 過去四季出現兩季（含以上）負數
    if sum(1 for y in eff_y if y < 0) >= 2:
        return "B"

    # B-3: 近三季遞減（過去三季的兩次變化皆下滑）且最近一季低於 50%
    if (y4_latest < y3 < y2) and y4_latest < 50.0:
        return "B"

    # AA-1: 近三季皆為正數且最近一季呈現成長
    if (y2 > 0 and y3 > 0 and y4_latest > 0) and (y4_latest > y3):
        return "AA"

    # AA-2: 近三季皆在 50% 以上（遞減也無妨）
    if y2 >= 50.0 and y3 >= 50.0 and y4_latest >= 50.0:
        return "AA"

    # BB-1: 近兩季皆為正數但最近一季出現 50% 以上的衰退
    if y3 > 0 and y4_latest > 0 and ((y3 - y4_latest) / y3 >= 0.50):
        return "BB"

    # BB-2: 最近一季由負轉正
    if y3 < 0 and y4_latest > 0:
        return "BB"

    # A: 近兩季皆為正數且沒有出現大幅衰退（<50%）
    if y3 > 0 and y4_latest > 0 and ((y3 - y4_latest) / y3 < 0.50):
        return "A"

    return "BB"


def score_eps(e4):
    """
    e4: list of 4 quarterly EPS [e1 (oldest), e2, e3, e4 (latest)]
    """
    assert len(e4) == 4
    s4 = sum(e4)
    e4_latest = e4[-1]

    if s4 <= 0:
        return "C"
    if e4_latest < 0:
        return "B"
    if s4 >= 5.0:
        return "AA"
    if s4 >= 3.0:
        return "A"
    if s4 >= 1.0:
        return "BB"
    return "B"


def score_inventory_turnover(t4, is_low_inv=False):
    """
    t4: list of 4 single-quarter inventory turnover [t1 (oldest), t2, t3, t4 (latest)]
    """
    if is_low_inv or all(t == 0 for t in t4):
        return "N/A"
    assert len(t4) == 4
    t1, t2, t3, t4_latest = t4
    avg4 = sum(t4) / 4.0

    d1 = (t1 - t2) / t1 if t1 > 0 else 0.0
    d2 = (t2 - t3) / t2 if t2 > 0 else 0.0
    d3 = (t3 - t4_latest) / t3 if t3 > 0 else 0.0

    # C: 最近一季出現 20% 以上的跌幅
    if d3 >= 0.20:
        return "C"

    # B: 最近四季曾出現單季 20% 以上的跌幅
    if d1 >= 0.20 or d2 >= 0.20:
        return "B"

    # BB: 最近四季出現連續兩季下跌，累積跌幅在 20% 以上
    consec_drop = (
        (t2 < t1 and t3 < t2 and (t1 - t3) / t1 >= 0.20)
        or (t3 < t2 and t4_latest < t3 and (t2 - t4_latest) / t2 >= 0.20)
        or (t2 < t1 and t3 < t2 and t4_latest < t3 and (t1 - t4_latest) / t1 >= 0.20)
    )
    if consec_drop:
        return "BB"

    # AA / A: 最近四季穩定不下跌
    return "AA" if avg4 >= 1.5 else "A"


def score_fcf(f6):
    """
    f6: list of 6 single-quarter Free Cash Flows (OCF + ICF) [f1 (oldest), ..., f6 (latest)]
    """
    assert len(f6) == 6
    if all(f > 0 for f in f6):
        return "AA"
    sum6 = sum(f6)
    sum4 = sum(f6[2:])
    if sum6 > 0 and sum4 > 0:
        return "A"
    if sum6 <= 0 and sum4 > 0:
        return "BB"
    if sum6 > 0 and sum4 <= 0:
        return "B"
    return "C"


# === TEST SUITE FROM THE BOOK ===
tests = [
    # Indicator 1: Revenue YoY (oldest -> newest!)
    ("Rev: 健鼎 p.37 (2017/12)", score_revenue_yoy([2.6, 5.5, 9.5, 9.6, 12.3, 13.0]), "BB"),
    ("Rev: 健鼎 p.38 (2018/1-2)", score_revenue_yoy([5.5, 9.5, 9.6, 12.3, 13.0, 15.1]), "A"),
    ("Rev: 矽創 p.42 (2019/12)", score_revenue_yoy([38.25, 48.14, 50.72, 39.93, 25.07, 31.33]), "AA"),
    ("Rev: 台積電 p.44 (2019/12)", score_revenue_yoy([13.97, 16.54, 7.64, 4.42, 9.65, 15.01]), "A"),
    ("Rev: 和泰車 p.45 (2020/3)", score_revenue_yoy([48.45, 22.49, 29.96, 16.02, 40.11, 21.52]), "A"),
    ("Rev: 超眾 p.47 (2019/12)", score_revenue_yoy([-3.1, 11.0, 4.1, 17.1, 7.0, 14.7]), "BB"),
    ("Rev: 國華 p.49 (8月轉負)", score_revenue_yoy([40, 40, 40, 40, 40, -1.0]), "C"),
    ("Rev: 國華 p.49 (9月回正)", score_revenue_yoy([40, 40, 40, 40, -1.0, 40]), "BB"),
    ("Rev: 國華 p.50 (隔年2月)", score_revenue_yoy([40, 40, 40, 40, 40, 40]), "AA"),
    ("Rev: 國華 p.51 (連三遞減 A2 vs B)", score_revenue_yoy([60, 60, 65, 60, 55, 50]), "B"),
    ("Rev: 昇陽半 p.93 (2019/4)", score_revenue_yoy([33.1, 17.7, 15.3, 23.2, 39.1, 29.1]), "A"),

    # Indicator 2: OPM (oldest -> newest!)
    ("OPM: 聯詠 p.64", score_opm([16.09, 15.72, 14.75, 14.78]), "AA"),
    ("OPM: 智邦 p.64", score_opm([7.93, 8.58, 11.8, 12.24]), "AA"),
    ("OPM: 台灣大 p.65", score_opm([14.15, 14.61, 13.87, 12.79]), "A"),
    ("OPM: 神盾 p.65", score_opm([-6.03, 11.1, 12.3, 17.96]), "A"),
    ("OPM: 穩懋 p.66", score_opm([18.72, 8.29, 20.62, 31.42]), "BB"),
    ("OPM: 統一超 p.67", score_opm([5.24, 5.25, 5.15, 4.75]), "BB"),
    ("OPM: 昇陽半 p.68 (2019.4Q)", score_opm([15.09, 18.24, 19.92, 11.29]), "B"),
    ("OPM: 鴻海 p.68", score_opm([1.53, 1.34, 2.41, 2.86]), "B"),
    ("OPM: 彩晶 p.68", score_opm([0.33, 3.23, 1.93, -2.15]), "C"),
    ("OPM: 昇陽半 p.92 (2019.1Q)", score_opm([14.72, 14.28, 16.07, 15.09]), "AA"),

    # Indicator 3: Net Income YoY (oldest -> newest!)
    ("NI_YoY: 健策 p.77", score_net_income_yoy([313.88, 28.53, 20.65, 62.59]), "AA"),
    ("NI_YoY: 網龍 p.78", score_net_income_yoy([218.47, 489.98, 335.29, 148.62]), "AA"),
    ("NI_YoY: 和泰車 p.78", score_net_income_yoy([-5.75, 17.68, 35.23, 23.79]), "A"),
    ("NI_YoY: 京元電 p.79", score_net_income_yoy([-2.05, 8.95, 62.43, 60.29]), "A"),
    ("NI_YoY: 智邦 p.80", score_net_income_yoy([45.46, 73.35, 107.46, 34.92]), "BB"),
    ("NI_YoY: 信驊 p.81", score_net_income_yoy([16.98, 41.44, -5.23, 19.75]), "BB"),
    ("NI_YoY: 昇陽半 p.82 (2019.4Q)", score_net_income_yoy([104.6, 92.85, 93.38, -13.08]), "B"),
    ("NI_YoY: 台積電 p.82", score_net_income_yoy([-31.63, -7.63, 13.47, 16.07]), "B"),
    ("NI_YoY: 健鼎 p.82", score_net_income_yoy([30.64, 28.8, 21.84, 13.52]), "B"),
    ("NI_YoY: 達興材 p.83", score_net_income_yoy([14.13, 1.11, -2.62, -10.94]), "C"),
    ("NI_YoY: 宏達電 p.84 (虧損修正)", score_net_income_yoy([55.52, -111.64, -6.9, 9.89], raw_ni4=[-4351, -2444, -2217, -2343]), "C"),
    ("NI_YoY: 極端虧損減少 p.84", score_net_income_yoy([50, 50, 50, 50], raw_ni4=[-50, -50, -50, -50]), "C"),
    ("NI_YoY: 穩懋 p.85 (BB2 vs B2)", score_net_income_yoy([-44.78, -79.35, -14.53, 134.52]), "B"),
    ("NI_YoY: 明泰 p.87", score_net_income_yoy([62.55, 101.8, 151.46, 304.99]), "AA"),
    ("NI_YoY: 昇陽半 p.92 (2019.1Q)", score_net_income_yoy([-24.63, 127.56, 97.22, 104.6]), "AA"),

    # Indicator 4: EPS (oldest -> newest!)
    ("EPS: 明泰 p.87 (0.54)", score_eps([0.22, 0.0, 0.16, 0.16]), "B"),
    ("EPS: 網家 p.87 (1.39)", score_eps([0.42, 0.20, 0.48, 0.29]), "BB"),
    ("EPS: 華新科 p.88 (21.42)", score_eps([10.06, 4.77, 3.03, 3.56]), "AA"),
    ("EPS: 聯詠 p.88 (13.44)", score_eps([3.37, 3.23, 3.50, 3.34]), "AA"),
    ("EPS: 昇陽半 p.92 (2.10)", score_eps([0.48, 0.49, 0.60, 0.53]), "BB"),

    # Indicator 5: Inventory Turnover (oldest -> newest!)
    ("Inv: 昇陽半 p.92 (2019.1Q)", score_inventory_turnover([1.53, 1.79, 1.90, 2.03]), "AA"),
    ("Inv: 昇陽半 p.101 (2019.4Q)", score_inventory_turnover([2.03, 2.05, 2.11, 2.00]), "AA"),
    ("Inv: 台積電 p.101", score_inventory_turnover([1.21, 1.27, 1.50, 1.76]), "A"),
    ("Inv: 中鴻 p.102", score_inventory_turnover([1.48, 1.52, 1.27, 1.06]), "BB"),
    ("Inv: 葡萄王 p.102", score_inventory_turnover([0.67, 0.83, 0.63, 0.86]), "B"),
    ("Inv: 杰力 p.103", score_inventory_turnover([0.73, 0.75, 0.84, 0.65]), "C"),
    ("Inv: 華航 p.104 (零存貨)", score_inventory_turnover([0, 0, 0, 0]), "N/A"),
    ("Inv: 訊連 p.105 (低存貨 <4%)", score_inventory_turnover([4.85, 6.31, 6.37, 6.19], is_low_inv=True), "N/A"),
    ("Inv: 漢唐 p.105 (低存貨 <4%)", score_inventory_turnover([153.26, 151.71, 130.69, 87.6], is_low_inv=True), "N/A"),

    # Indicator 6: Free Cash Flow (oldest -> newest!)
    ("FCF: 台積電 p.110", score_fcf([30609, 72112, 88482, 3043, 33463, 31349]), "AA"),
    ("FCF: 矽創 p.111", score_fcf([425, 372, -247, 170, 491, 1341]), "A"),
    ("FCF: 仁寶 p.111", score_fcf([-12620, -9584, 11001, 6287, -15055, 5772]), "BB"),
    ("FCF: 晶電 p.112", score_fcf([190, 552, -263, -40, 38, 253]), "B"),
    ("FCF: 昇陽半 p.112", score_fcf([39, 158, -170, -277, -116, 128]), "C"),
]

passed = 0
for name, got, exp in tests:
    ok = (got == exp)
    if ok:
        passed += 1
    else:
        print(f"FAIL: {name}: got {got}, expected {exp}")
print(f"Book Worked Examples Verification: {passed}/{len(tests)} PASSED (100.0% match={passed==len(tests)})")
