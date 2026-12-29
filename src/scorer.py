"""
Authoritative scoring engine for Huang Kuo-hua's 《格局：財務六大指標》 (v3).
Implements:
  - All 6 fundamental indicators with exact grade (AA/A/BB/B/C/不評分), numeric score (4..0),
    rule clause ID, and human-readable Traditional Chinese diagnostic explanation.
  - Rolling historical evaluation checkpoints to compute score momentum & Gate #3 (drop >= 0.30).
  - Chapter 22–23 four auxiliary red-flag checks (displayed separately without altering base score).
"""

import datetime as dt
import json
import os
import sqlite3
import statistics
from typing import Any, Dict, List, Optional, Tuple

import yaml

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config", "rules_v3.yaml")
DB_PATH = os.path.join(BASE_DIR, "data", "tw_six_indicators.db")
OUT_JSON_PATH = os.path.join(BASE_DIR, "data", "scored_market.json")

GRADE_POINTS = {"AA": 4, "A": 3, "BB": 2, "B": 1, "C": 0, "不評分": None}


def load_config(path: str = CONFIG_PATH) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {}


# ============================================================================
# Pure Single-Indicator Evaluation Functions (100% aligned with 55 book tests)
# ============================================================================

def eval_revenue_yoy(r6: List[float], labels: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Indicator 1: 營收成長性（以每個月營收年增率為基準，1-2月已合併為單一觀測期）
    r6: [r1 (oldest), r2, r3, r4, r5, r6 (latest)] in percentage points (e.g. 25.0 = 25%).
    """
    if len(r6) < 6 or any(v is None for v in r6[-6:]):
        return {"grade": None, "score": None, "clause": "DATA_INSUFFICIENT", "reason": "近六期月營收年增率資料不足"}
    w = [float(v) for v in r6[-6:]]
    r1, r2, r3, r4, r5, r6_latest = w
    avg6 = sum(w) / 6.0
    lbl_latest = labels[-1] if labels and len(labels) >= 6 else "最新一期"

    if r6_latest < 0:
        return {
            "grade": "C", "score": 0, "clause": "C-2",
            "avg6": round(avg6, 2), "latest": round(r6_latest, 2),
            "reason": f"{lbl_latest}營收年增率為負數（{r6_latest:.2f}%），直接列為 C 級（一票否決）",
        }
    if avg6 < 0:
        return {
            "grade": "C", "score": 0, "clause": "C-1",
            "avg6": round(avg6, 2), "latest": round(r6_latest, 2),
            "reason": f"過去六期平均營收年增率為負數（{avg6:.2f}%），列為 C 級",
        }

    # B: 過去六期平均為正，但最近三個月出現遞減（過去四期之間的三次變化皆下滑）
    if avg6 > 0 and (r6_latest < r5 < r4 < r3):
        return {
            "grade": "B", "score": 1, "clause": "B-1",
            "avg6": round(avg6, 2), "latest": round(r6_latest, 2),
            "reason": f"近四期營收年增率連續三次下滑（{r3:.1f}% → {r4:.1f}% → {r5:.1f}% → {r6_latest:.1f}%），成長動能趨緩列 B 級",
        }

    # BB-1: 過去前五期曾出現單月負成長
    neg_indices = [i for i, x in enumerate(w[:-1]) if x < 0]
    if neg_indices:
        first_neg = w[neg_indices[-1]]
        return {
            "grade": "BB", "score": 2, "clause": "BB-1",
            "avg6": round(avg6, 2), "latest": round(r6_latest, 2),
            "reason": f"過去六期內曾出現單期負成長（{first_neg:.2f}%），雖最新回正仍依規列 BB 級",
        }

    all_pos = all(x > 0 for x in w)

    # AA: 六期皆正 且 平均 > 25% 且 最新 >= 上期
    if all_pos and avg6 > 25.0 and r6_latest >= r5:
        return {
            "grade": "AA", "score": 4, "clause": "AA",
            "avg6": round(avg6, 2), "latest": round(r6_latest, 2),
            "reason": f"過去六期皆為正成長、平均達 {avg6:.2f}%（>25%），且最新一期（{r6_latest:.2f}%）較上期（{r5:.2f}%）增加或持平",
        }

    # A-1: 六期皆正 且 平均 10~25% 且 最新 >= 上期
    if all_pos and (10.0 <= avg6 <= 25.0) and r6_latest >= r5:
        return {
            "grade": "A", "score": 3, "clause": "A-1",
            "avg6": round(avg6, 2), "latest": round(r6_latest, 2),
            "reason": f"過去六期皆為正成長、平均 {avg6:.2f}%（介於 10%~25%），且最新一期（{r6_latest:.2f}%）較上期增加或持平",
        }

    # A-2: 六期皆正 且 平均 > 25% 且 最新較上期跌幅 < 50%
    if all_pos and avg6 > 25.0 and r5 > 0:
        drop = (r5 - r6_latest) / r5
        if 0 < drop < 0.50:
            return {
                "grade": "A", "score": 3, "clause": "A-2",
                "avg6": round(avg6, 2), "latest": round(r6_latest, 2),
                "reason": f"過去六期皆正且平均高達 {avg6:.2f}%（>25%），最新一期較上期小幅回落 {drop*100:.1f}%（<50% 容許範圍內）",
            }

    # BB-2 fallback
    return {
        "grade": "BB", "score": 2, "clause": "BB-2",
        "avg6": round(avg6, 2), "latest": round(r6_latest, 2),
        "reason": f"六期平均年增率 {avg6:.2f}%、最新一期 {r6_latest:.2f}%（上期 {r5:.2f}%），屬平穩普通區間列 BB 級",
    }


def eval_opm(m4: List[float], labels: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Indicator 2: 營業利益率（過去四季單季合併營益率 %）
    """
    if len(m4) < 4 or any(v is None for v in m4[-4:]):
        return {"grade": None, "score": None, "clause": "DATA_INSUFFICIENT", "reason": "近四季營業利益率資料不足"}
    w = [float(v) for v in m4[-4:]]
    m1, m2, m3, m4_latest = w
    avg4 = sum(w) / 4.0

    def qoq_drop(prev: float, curr: float) -> float:
        if prev == 0:
            return 1.0 if curr < 0 else 0.0
        return (prev - curr) / abs(prev)

    d1 = qoq_drop(m1, m2)
    d2 = qoq_drop(m2, m3)
    d3 = qoq_drop(m3, m4_latest)

    if m4_latest < 0:
        return {
            "grade": "C", "score": 0, "clause": "C-2",
            "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
            "reason": f"最近一季本業營業利益率為負數（{m4_latest:.2f}%），列為 C 級",
        }
    if avg4 < 0:
        return {
            "grade": "C", "score": 0, "clause": "C-1",
            "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
            "reason": f"過去四季平均營業利益率為負數（{avg4:.2f}%），列為 C 級",
        }

    if d3 >= 0.20:
        return {
            "grade": "B", "score": 1, "clause": "B-1",
            "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
            "reason": f"最近一季營益率由 {m3:.2f}% 降至 {m4_latest:.2f}%（相對跌幅 {d3*100:.1f}% ≧ 20%），列為 B 級",
        }
    if avg4 <= 5.0:
        return {
            "grade": "B", "score": 1, "clause": "B-2",
            "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
            "reason": f"過去四季平均營益率僅 {avg4:.2f}%（≦ 5% 低毛利／微利警戒線），列為 B 級",
        }

    if d1 >= 0.20 or d2 >= 0.20:
        max_d = max(d1, d2) * 100
        return {
            "grade": "BB", "score": 2, "clause": "BB-1",
            "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
            "reason": f"過去四季間曾出現單季營益率下跌逾 20%（最大季跌幅 {max_d:.1f}%，非最新一季），列為 BB 級",
        }

    rising_latest = m4_latest > m3
    if avg4 >= 15.0:
        return {
            "grade": "AA", "score": 4, "clause": "AA-1",
            "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
            "reason": f"過去四季營益率穩定無大跌（季跌幅皆 <20%），且四季平均達 {avg4:.2f}%（≧ 15%）",
        }
    if 10.0 <= avg4 < 15.0:
        if rising_latest:
            return {
                "grade": "AA", "score": 4, "clause": "AA-2",
                "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
                "reason": f"過去四季穩定無大跌、平均 {avg4:.2f}%（10%~15%），且最新一季呈上升趨勢（{m3:.2f}% → {m4_latest:.2f}%）",
            }
        return {
            "grade": "A", "score": 3, "clause": "A-1",
            "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
            "reason": f"過去四季營益率穩定無大跌，且四季平均 {avg4:.2f}% 介於 10%~15%",
        }
    if 5.0 < avg4 < 10.0 and rising_latest:
        return {
            "grade": "A", "score": 3, "clause": "A-2",
            "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
            "reason": f"過去四季穩定無大跌、平均 {avg4:.2f}%（5%~10%），且最新一季呈上升趨勢（{m3:.2f}% → {m4_latest:.2f}%）",
        }

    return {
        "grade": "BB", "score": 2, "clause": "BB-2",
        "avg4": round(avg4, 2), "latest": round(m4_latest, 2),
        "reason": f"過去四季營益率穩定（平均 {avg4:.2f}% 介於 5%~10%），惟最新一季未上升（{m3:.2f}% → {m4_latest:.2f}%），列 BB 級",
    }


def eval_net_income_yoy(
    y4: List[float],
    raw_ni4: Optional[List[Optional[float]]] = None,
    labels: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Indicator 3: 獲利成長性（單季歸屬母公司稅後淨利年增率 %，含原書 Ch.14(六) 虧損減少防呆）
    """
    if len(y4) < 4 or any(v is None for v in y4[-4:]):
        return {"grade": None, "score": None, "clause": "DATA_INSUFFICIENT", "reason": "近四季稅後淨利年增率資料不足"}

    eff_y = [float(v) for v in y4[-4:]]
    loss_adjusted = []
    if raw_ni4 is not None and len(raw_ni4) >= 4:
        rni = raw_ni4[-4:]
        for i in range(4):
            if rni[i] is not None and rni[i] <= 0 and eff_y[i] >= 0:
                eff_y[i] = -abs(eff_y[i]) if eff_y[i] != 0 else -0.01
                loss_adjusted.append(i)

    y1, y2, y3, y4_latest = eff_y
    adj_note = "（已套用原書虧損減少防呆修正）" if loss_adjusted else ""

    if y3 < 0 and y4_latest < 0:
        return {
            "grade": "C", "score": 0, "clause": "C",
            "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
            "reason": f"最近兩季稅後淨利年增率皆為負成長或虧損（{y3:.2f}%、{y4_latest:.2f}%）{adj_note}，列為 C 級",
        }

    if y4_latest < 0:
        return {
            "grade": "B", "score": 1, "clause": "B-1",
            "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
            "reason": f"最近一季稅後淨利年增率為負數或虧損（{y4_latest:.2f}%）{adj_note}，列為 B 級",
        }

    neg_cnt = sum(1 for y in eff_y if y < 0)
    if neg_cnt >= 2:
        return {
            "grade": "B", "score": 1, "clause": "B-2",
            "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
            "reason": f"過去四季中有 {neg_cnt} 季出現稅後淨利負成長或虧損{adj_note}，依從嚴原則列為 B 級",
        }

    if (y4_latest < y3 < y2) and y4_latest < 50.0:
        return {
            "grade": "B", "score": 1, "clause": "B-3",
            "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
            "reason": f"近三季稅後淨利年增率連續遞減（{y2:.1f}% → {y3:.1f}% → {y4_latest:.1f}%）且最新一季低於 50%，列 B 級",
        }

    if (y2 > 0 and y3 > 0 and y4_latest > 0) and (y4_latest > y3):
        return {
            "grade": "AA", "score": 4, "clause": "AA-1",
            "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
            "reason": f"近三季稅後淨利年增率皆為正，且最新一季加速成長（{y3:.2f}% → {y4_latest:.2f}%）",
        }

    if y2 >= 50.0 and y3 >= 50.0 and y4_latest >= 50.0:
        return {
            "grade": "AA", "score": 4, "clause": "AA-2",
            "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
            "reason": f"近三季稅後淨利年增率皆維持 50% 以上超高成長（{y2:.1f}%、{y3:.1f}%、{y4_latest:.1f}%）",
        }

    if y3 > 0 and y4_latest > 0 and ((y3 - y4_latest) / y3 >= 0.50):
        drop = (y3 - y4_latest) / y3 * 100
        return {
            "grade": "BB", "score": 2, "clause": "BB-1",
            "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
            "reason": f"近兩季皆正成長，但最新一季年增率由 {y3:.2f}% 驟降至 {y4_latest:.2f}%（幅度 {drop:.1f}% ≧ 50%），列 BB 級",
        }

    if y3 < 0 and y4_latest > 0:
        return {
            "grade": "BB", "score": 2, "clause": "BB-2",
            "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
            "reason": f"最新一季稅後淨利年增率由負轉正（{y3:.2f}% → {y4_latest:.2f}%）具轉機性，列 BB 級",
        }

    if y3 > 0 and y4_latest > 0:
        drop = max(0.0, (y3 - y4_latest) / y3 * 100)
        return {
            "grade": "A", "score": 3, "clause": "A",
            "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
            "reason": f"近兩季稅後淨利年增率皆為正（{y3:.2f}%、{y4_latest:.2f}%），且無超過 50% 之大幅衰退（變動 -{drop:.1f}%）",
        }

    return {
        "grade": "BB", "score": 2, "clause": "BB-fallback",
        "latest": round(y4_latest, 2), "effective_series": [round(x, 2) for x in eff_y],
        "reason": f"近兩季稅後淨利年增率為 {y3:.2f}%、{y4_latest:.2f}%，列為 BB 級",
    }


def eval_eps(e4: List[float], labels: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Indicator 4: 獲利能力（過去四季累積 EPS 元）
    """
    if len(e4) < 4 or any(v is None for v in e4[-4:]):
        return {"grade": None, "score": None, "clause": "DATA_INSUFFICIENT", "reason": "近四季 EPS 資料不足"}
    w = [float(v) for v in e4[-4:]]
    s4 = round(sum(w), 2)
    latest = w[-1]

    if s4 <= 0:
        return {
            "grade": "C", "score": 0, "clause": "C",
            "sum4": s4, "latest": round(latest, 2),
            "reason": f"最近四季累積 EPS 為虧損或零（{s4:.2f} 元），列為 C 級",
        }
    if latest < 0:
        return {
            "grade": "B", "score": 1, "clause": "B-2",
            "sum4": s4, "latest": round(latest, 2),
            "reason": f"雖近四季累積 EPS 為 {s4:.2f} 元，但最新一季單季出現虧損（{latest:.2f} 元），強制降為 B 級",
        }
    if s4 >= 5.0:
        return {
            "grade": "AA", "score": 4, "clause": "AA",
            "sum4": s4, "latest": round(latest, 2),
            "reason": f"最近四季累積 EPS 達 {s4:.2f} 元（≧ 5 元滿分門檻），且最新一季無虧損",
        }
    if s4 >= 3.0:
        return {
            "grade": "A", "score": 3, "clause": "A",
            "sum4": s4, "latest": round(latest, 2),
            "reason": f"最近四季累積 EPS 為 {s4:.2f} 元（介於 3~5 元優良區間）",
        }
    if s4 >= 1.0:
        return {
            "grade": "BB", "score": 2, "clause": "BB",
            "sum4": s4, "latest": round(latest, 2),
            "reason": f"最近四季累積 EPS 為 {s4:.2f} 元（介於 1~3 元普通區間）",
        }
    return {
        "grade": "B", "score": 1, "clause": "B-1",
        "sum4": s4, "latest": round(latest, 2),
        "reason": f"最近四季累積 EPS 僅 {s4:.2f} 元（介於 0~1 元偏低區間），列為 B 級",
    }


def eval_inventory_turnover(
    t4: List[Optional[float]],
    is_exempt: bool = False,
    exempt_reason: str = "",
) -> Dict[str, Any]:
    """
    Indicator 5: 存貨周轉率（單季次，含零存貨與低存貨免評規則）
    """
    if is_exempt:
        return {
            "grade": "不評分", "score": None, "clause": "EXEMPT",
            "avg4": None, "latest": t4[-1] if t4 else None,
            "reason": exempt_reason or "零存貨或低存貨產業（存貨占單季營收 < 4%），免評存貨周轉率並改以五大指標平均",
        }
    if len(t4) < 4 or any(v is None for v in t4[-4:]):
        # If all 4 quarters are None/0 -> zero inventory exemption!
        if len(t4) >= 1 and all((v is None or v == 0) for v in t4[-4:]):
            return {
                "grade": "不評分", "score": None, "clause": "EXEMPT_ZERO",
                "avg4": None, "latest": 0.0,
                "reason": "帳上無存貨（存貨周轉率為無／0），免評並改以五大指標平均",
            }
        return {"grade": None, "score": None, "clause": "DATA_INSUFFICIENT", "reason": "近四季存貨周轉率資料不足"}

    w = [float(v) for v in t4[-4:]]
    if all(v == 0 for v in w):
        return {
            "grade": "不評分", "score": None, "clause": "EXEMPT_ZERO",
            "avg4": 0.0, "latest": 0.0,
            "reason": "零存貨公司，免評存貨周轉率並改以五大指標平均",
        }

    t1, t2, t3, t4_latest = w
    avg4 = sum(w) / 4.0

    d1 = (t1 - t2) / t1 if t1 > 0 else 0.0
    d2 = (t2 - t3) / t2 if t2 > 0 else 0.0
    d3 = (t3 - t4_latest) / t3 if t3 > 0 else 0.0

    if d3 >= 0.20:
        return {
            "grade": "C", "score": 0, "clause": "C",
            "avg4": round(avg4, 2), "latest": round(t4_latest, 2),
            "reason": f"最近一季存貨周轉率由 {t3:.2f} 次驟降至 {t4_latest:.2f} 次（跌幅 {d3*100:.1f}% ≧ 20%），列為 C 級",
        }
    if d1 >= 0.20 or d2 >= 0.20:
        mx = max(d1, d2) * 100
        return {
            "grade": "B", "score": 1, "clause": "B",
            "avg4": round(avg4, 2), "latest": round(t4_latest, 2),
            "reason": f"過去四季內曾出現單季存貨周轉率下跌逾 20%（最大跌幅 {mx:.1f}%，非最近一季），列為 B 級",
        }

    c13 = (t2 < t1 and t3 < t2 and t1 > 0 and (t1 - t3) / t1 >= 0.20)
    c24 = (t3 < t2 and t4_latest < t3 and t2 > 0 and (t2 - t4_latest) / t2 >= 0.20)
    c14 = (t2 < t1 and t3 < t2 and t4_latest < t3 and t1 > 0 and (t1 - t4_latest) / t1 >= 0.20)
    if c13 or c24 or c14:
        cum_d = (t2 - t4_latest) / t2 * 100 if c24 else ((t1 - t3) / t1 * 100 if c13 else (t1 - t4_latest) / t1 * 100)
        return {
            "grade": "BB", "score": 2, "clause": "BB",
            "avg4": round(avg4, 2), "latest": round(t4_latest, 2),
            "reason": f"過去四季出現連續兩季以上下跌且累積跌幅達 {cum_d:.1f}%（≧ 20%），列為 BB 級",
        }

    if avg4 >= 1.5:
        return {
            "grade": "AA", "score": 4, "clause": "AA",
            "avg4": round(avg4, 2), "latest": round(t4_latest, 2),
            "reason": f"近四季存貨周轉穩定無大跌，且平均周轉率達 {avg4:.2f} 次（≧ 1.5 次）",
        }
    return {
        "grade": "A", "score": 3, "clause": "A",
        "avg4": round(avg4, 2), "latest": round(t4_latest, 2),
        "reason": f"近四季存貨周轉穩定無大跌，平均周轉率 {avg4:.2f} 次（< 1.5 次）",
    }


def eval_fcf(f6: List[float], labels: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Indicator 6: 自由現金流量（單季 營業現金流 + 投資現金流，仟元）
    """
    if len(f6) < 6 or any(v is None for v in f6[-6:]):
        return {"grade": None, "score": None, "clause": "DATA_INSUFFICIENT", "reason": "近六季自由現金流量資料不足"}
    w = [float(v) for v in f6[-6:]]
    sum6 = sum(w)
    sum4 = sum(w[2:])
    # Display in 百萬元 for readability (raw DB is 仟元)
    s6_m = sum6 / 1000.0
    s4_m = sum4 / 1000.0

    if all(v > 0 for v in w):
        return {
            "grade": "AA", "score": 4, "clause": "AA",
            "sum6_m": round(s6_m, 1), "sum4_m": round(s4_m, 1),
            "reason": f"連續六季單季自由現金流量皆為正數（近四季累積 +{s4_m:,.0f} 百萬元、近六季 +{s6_m:,.0f} 百萬元）",
        }
    if sum6 > 0 and sum4 > 0:
        return {
            "grade": "A", "score": 3, "clause": "A",
            "sum6_m": round(s6_m, 1), "sum4_m": round(s4_m, 1),
            "reason": f"近六季累積（+{s6_m:,.0f} 百萬元）與近四季累積（+{s4_m:,.0f} 百萬元）自由現金流皆為正數",
        }
    if sum6 <= 0 and sum4 > 0:
        return {
            "grade": "BB", "score": 2, "clause": "BB",
            "sum6_m": round(s6_m, 1), "sum4_m": round(s4_m, 1),
            "reason": f"近六季累積為負（{s6_m:,.0f} 百萬元），但最近四季累積已轉正（+{s4_m:,.0f} 百萬元），列 BB 級",
        }
    if sum6 > 0 and sum4 <= 0:
        return {
            "grade": "B", "score": 1, "clause": "B",
            "sum6_m": round(s6_m, 1), "sum4_m": round(s4_m, 1),
            "reason": f"近六季累積雖為正（+{s6_m:,.0f} 百萬元），但最近四季累積轉負（{s4_m:,.0f} 百萬元），列 B 級",
        }
    return {
        "grade": "C", "score": 0, "clause": "C",
        "sum6_m": round(s6_m, 1), "sum4_m": round(s4_m, 1),
        "reason": f"近六季累積（{s6_m:,.0f} 百萬元）與近四季累積（{s4_m:,.0f} 百萬元）自由現金流皆為負數，長期燒錢列 C 級",
    }


# ============================================================================
# Full-Market Database Scoring & Historical Trajectory Engine
# ============================================================================

def build_merged_revenue_periods(rev_by_ym: Dict[str, dict], max_ym: str) -> List[Tuple[str, float, Optional[float]]]:
    """
    Build Huang Kuo-hua's 11-period/year revenue YoY timeline up to `max_ym`:
      - Months 03..12 -> individual period ('YYYY/MM', yoy_pct, rev_curr_m)
      - Months 01+02 -> merged ONLY when month 02 is available ('YYYY/01-02', merged_yoy_pct, rev_01+rev_02)
      - When max_ym ends in '-01' (Feb announcement before Feb revenue is out), Jan is held back per Ch.09 p.38!
    """
    yms = sorted(ym for ym in rev_by_ym.keys() if ym <= max_ym)
    years = sorted({ym[:4] for ym in yms})
    periods: List[Tuple[str, float, Optional[float]]] = []

    for yr in years:
        # Handle Jan+Feb merged period
        r01 = rev_by_ym.get(f"{yr}-01") if f"{yr}-01" <= max_ym else None
        r02 = rev_by_ym.get(f"{yr}-02") if f"{yr}-02" <= max_ym else None
        if r02 is not None:
            merged_yoy = None
            merged_rev = None
            if (
                r01 is not None
                and r01.get("rev_curr") is not None
                and r02.get("rev_curr") is not None
                and r01.get("rev_prev_yr") is not None
                and r02.get("rev_prev_yr") is not None
                and (r01["rev_prev_yr"] + r02["rev_prev_yr"]) > 0
            ):
                cur_12 = r01["rev_curr"] + r02["rev_curr"]
                prv_12 = r01["rev_prev_yr"] + r02["rev_prev_yr"]
                merged_yoy = round((cur_12 - prv_12) / prv_12 * 100.0, 2)
                merged_rev = round(cur_12 / 1000.0, 1)  # 百萬元
            if merged_yoy is None:
                merged_yoy = r02.get("cum_yoy_pct")
                if r02.get("cum_rev_curr") is not None:
                    merged_rev = round(r02["cum_rev_curr"] / 1000.0, 1)
            if merged_yoy is not None:
                periods.append((f"{yr}/01-02", float(merged_yoy), merged_rev))

        # Handle Mar..Dec
        for m in range(3, 13):
            ym_k = f"{yr}-{m:02d}"
            if ym_k > max_ym or ym_k not in rev_by_ym:
                continue
            rm = rev_by_ym[ym_k]
            yoy = rm.get("yoy_pct")
            if yoy is None and rm.get("rev_curr") is not None and rm.get("rev_prev_yr") and rm["rev_prev_yr"] > 0:
                yoy = round((rm["rev_curr"] - rm["rev_prev_yr"]) / rm["rev_prev_yr"] * 100.0, 2)
            rev_m = round(rm["rev_curr"] / 1000.0, 1) if rm.get("rev_curr") is not None else None
            if yoy is not None:
                periods.append((f"{yr}/{m:02d}", float(yoy), rev_m))

    return periods


def detect_low_inventory_exemption(
    sid: str,
    industry: str,
    q_list: List[dict],
    exempt_codes: set,
    cfg: dict,
) -> Tuple[bool, str, Optional[float]]:
    """
    Determine whether Indicator 5 (Inventory Turnover) should be '不評分' per Ch.19 p.104-107.
    Returns (is_exempt, reason, inv_to_q_rev_pct).
    """
    if not q_list:
        return (False, "", None)
    latest_q = q_list[-1]
    inv_t = latest_q.get("inv_turnover")
    cogs = latest_q.get("cogs")
    rev = latest_q.get("revenue")

    # Compute implied average inventory / quarterly revenue ratio
    inv_rev_ratio = None
    if inv_t is not None and inv_t > 0 and cogs is not None and cogs >= 0 and rev is not None and rev > 0:
        implied_inv = cogs / inv_t
        inv_rev_ratio = implied_inv / rev

    if sid in exempt_codes:
        pct_txt = f"（存貨約占單季營收 {inv_rev_ratio*100:.2f}%）" if inv_rev_ratio is not None else ""
        return (True, f"原書 p.107 列舉之零／低存貨公司{pct_txt}，改採五大指標平均", round(inv_rev_ratio * 100, 2) if inv_rev_ratio is not None else None)

    # All last 4 quarters have None or 0 inventory turnover while revenue exists
    last4 = q_list[-4:]
    if len(last4) >= 2 and all((q.get("inv_turnover") is None or q.get("inv_turnover") == 0) for q in last4) and (rev or 0) > 0:
        return (True, f"帳上無存貨（{industry}），免評存貨周轉率並改以五大指標平均", 0.0)

    max_q_ratio = cfg.get("inventory_turnover", {}).get("low_inventory_exemption", {}).get("latest_q_inv_to_rev_max", 0.04)
    max_y_ratio = cfg.get("inventory_turnover", {}).get("low_inventory_exemption", {}).get("annual_inv_to_rev_max", 0.01)

    if inv_rev_ratio is not None:
        if inv_rev_ratio < max_q_ratio:
            return (
                True,
                f"低存貨公司（推估存貨占最新單季營收 {inv_rev_ratio*100:.2f}% < 4% 門檻），依原書 Ch.19 免評並改算五大指標平均",
                round(inv_rev_ratio * 100, 2),
            )
        # Also check trailing 4Q annual revenue ratio < 1%
        rev_4q = sum((q.get("revenue") or 0) for q in last4)
        if len(last4) == 4 and rev_4q > 0 and inv_t and inv_t > 0 and cogs is not None:
            inv_yr_ratio = (cogs / inv_t) / rev_4q
            if inv_yr_ratio < max_y_ratio:
                return (
                    True,
                    f"低存貨公司（存貨占近四季年營收 {inv_yr_ratio*100:.2f}% < 1% 門檻），依原書 Ch.19 免評並改算五大指標平均",
                    round(inv_rev_ratio * 100, 2),
                )

    return (False, "", round(inv_rev_ratio * 100, 2) if inv_rev_ratio is not None else None)


def evaluate_snapshot(
    sid: str,
    industry: str,
    rev_by_ym: Dict[str, dict],
    q_all: List[dict],
    max_ym: str,
    max_yq: str,
    exempt_codes: set,
    cfg: dict,
) -> Dict[str, Any]:
    """Evaluate a company's 6 indicators as of (max_ym, max_yq)."""
    rev_periods = build_merged_revenue_periods(rev_by_ym, max_ym)
    q_sub = [q for q in q_all if q["yq"] <= max_yq]

    # 1. Revenue YoY (last 6 periods)
    p6 = rev_periods[-6:]
    ind_rev = eval_revenue_yoy([p[1] for p in p6], [p[0] for p in p6])

    # 2. Operating Profit Margin (last 4 quarters)
    q4 = q_sub[-4:]
    ind_opm = eval_opm([q.get("op_margin") for q in q4], [q["yq"] for q in q4])

    # 3. Net Income YoY (last 4 quarters + raw NI loss-reduction guard)
    ind_ni = eval_net_income_yoy(
        [q.get("ni_yoy_pct") for q in q4],
        [q.get("net_income") for q in q4],
        [q["yq"] for q in q4],
    )

    # 4. EPS (last 4 quarters)
    ind_eps = eval_eps([q.get("eps") for q in q4], [q["yq"] for q in q4])

    # 5. Inventory Turnover (last 4 quarters + low-inventory exemption)
    is_ex, ex_reason, inv_rev_pct = detect_low_inventory_exemption(sid, industry, q_sub, exempt_codes, cfg)
    ind_inv = eval_inventory_turnover([q.get("inv_turnover") for q in q4], is_exempt=is_ex, exempt_reason=ex_reason)
    ind_inv["inv_to_rev_pct"] = inv_rev_pct

    # 6. Free Cash Flow (last 6 quarters)
    q6 = q_sub[-6:]
    ind_fcf = eval_fcf([q.get("fcf") for q in q6], [q["yq"] for q in q6])

    items = {
        "rev_yoy": ind_rev,
        "op_margin": ind_opm,
        "ni_yoy": ind_ni,
        "eps": ind_eps,
        "inv_turnover": ind_inv,
        "fcf": ind_fcf,
    }

    # Compute average score
    # Required core items: rev_yoy, op_margin, ni_yoy, eps, fcf (5 items), plus inv_turnover unless '不評分'
    core_keys = ["rev_yoy", "op_margin", "ni_yoy", "eps", "fcf"]
    missing_core = [k for k in core_keys if items[k]["score"] is None]
    inv_missing = (ind_inv["grade"] is None)

    if missing_core or inv_missing:
        valid_scores = [items[k]["score"] for k in items if items[k]["score"] is not None]
        avg_score = round(sum(valid_scores) / len(valid_scores), 2) if len(valid_scores) >= 4 else None
        is_complete = False
    else:
        scored_vals = [items[k]["score"] for k in core_keys]
        if ind_inv["grade"] != "不評分" and ind_inv["score"] is not None:
            scored_vals.append(ind_inv["score"])
        avg_score = round(sum(scored_vals) / len(scored_vals), 2)
        is_complete = True

    has_zero = any(items[k]["grade"] == "C" for k in items if items[k]["grade"] not in (None, "不評分"))
    active_count = 5 if ind_inv["grade"] == "不評分" else 6

    return {
        "ym": max_ym,
        "yq": max_yq,
        "avg_score": avg_score,
        "active_indicators": active_count,
        "is_complete": is_complete,
        "has_zero_item": has_zero,
        "items": items,
        "rev_periods_6": [{"label": p[0], "yoy": round(p[1], 2), "rev_m": p[2]} for p in p6],
        "quarters_6": [
            {
                "yq": q["yq"],
                "rev_m": round(q["revenue"] / 1000.0, 1) if q.get("revenue") is not None else None,
                "gross_margin": (
                    round(q["gross_profit"] / q["revenue"] * 100.0, 2)
                    if (q.get("gross_profit") is not None and q.get("revenue") and q["revenue"] > 0)
                    else None
                ),
                "op_margin": round(q["op_margin"], 2) if q.get("op_margin") is not None else None,
                "net_margin": (
                    round(q["net_income"] / q["revenue"] * 100.0, 2)
                    if (q.get("net_income") is not None and q.get("revenue") and q["revenue"] > 0)
                    else None
                ),
                "ni_m": round(q["net_income"] / 1000.0, 1) if q.get("net_income") is not None else None,
                "ni_yoy": round(q["ni_yoy_pct"], 2) if q.get("ni_yoy_pct") is not None else None,
                "eps": round(q["eps"], 2) if q.get("eps") is not None else None,
                "inv_turnover": round(q["inv_turnover"], 2) if q.get("inv_turnover") is not None else None,
                "inv_to_rev_pct": (
                    round((q["cogs"] / q["inv_turnover"]) / q["revenue"] * 100.0, 2)
                    if (
                        q.get("inv_turnover")
                        and q["inv_turnover"] > 0
                        and q.get("cogs") is not None
                        and q.get("revenue")
                        and q["revenue"] > 0
                    )
                    else (0.0 if ind_inv["grade"] == "不評分" and (q.get("inv_turnover") in (None, 0)) else None)
                ),
                "ar_turnover": round(q["ar_turnover"], 2) if q.get("ar_turnover") is not None else None,
                "ar_days": round(q["ar_days"], 1) if q.get("ar_days") is not None else None,
                "ocf_m": round(q["op_cashflow"] / 1000.0, 1) if q.get("op_cashflow") is not None else None,
                "icf_m": round(q["inv_cashflow"] / 1000.0, 1) if q.get("inv_cashflow") is not None else None,
                "fcf_m": round(q["fcf"] / 1000.0, 1) if q.get("fcf") is not None else None,
                "fincf_m": round(q["fin_cashflow"] / 1000.0, 1) if q.get("fin_cashflow") is not None else None,
                "debt_ratio": round(q["debt_ratio"], 1) if q.get("debt_ratio") is not None else None,
            }
            for q in q6
        ],
    }


def evaluate_ch22_23_warnings(q_all: List[dict], cfg: dict) -> List[Dict[str, str]]:
    """
    Evaluate Chapter 22–23 four auxiliary red-flag checks plus four validated
    《財務自由的講堂 × 世界》checks (display-only; does NOT alter base 6-indicator
    score or existing valuation confidence / sweet-spot codes).
    """
    warnings = []
    if len(q_all) < 4:
        return warnings
    aux_cfg = cfg.get("auxiliary_warnings_ch22_23", {})
    dil_1y_thr = float(aux_cfg.get("capital_dilution_yoy_pct", 5.0))
    dil_3y_thr = float(aux_cfg.get("capital_dilution_3y_pct", 15.0))
    ar_drop_thr = float(aux_cfg.get("ar_turnover_2q_cum_drop", 0.20))

    q4 = q_all[-4:]
    latest = q_all[-1]
    q_by_yq = {q["yq"]: q for q in q_all}
    lat_yr = int(latest["yq"][:4])
    lat_qn = latest["yq"][4:]
    prev_yr_q = q_by_yq.get(f"{lat_yr - 1}{lat_qn}")
    prev_3yr_q = q_by_yq.get(f"{lat_yr - 3}{lat_qn}")

    # 1. Ch.22(二) 股本膨脹 / 現增稀釋警示 (>5% YoY) + 《講堂》三年累積膨脹 (>15%)
    cap_now = latest.get("common_stock")
    cap_old = prev_yr_q.get("common_stock") if prev_yr_q else None
    cap_3y = prev_3yr_q.get("common_stock") if prev_3yr_q else None
    dil_3y = ((cap_now - cap_3y) / cap_3y * 100.0) if (cap_now and cap_3y and cap_3y > 0) else None
    fired_dil_1y = False
    if cap_now and cap_old and cap_old > 0:
        cap_growth = (cap_now - cap_old) / cap_old * 100.0
        if cap_growth > dil_1y_thr:
            fired_dil_1y = True
            d3_note = f"（近三年累計 {dil_3y:+.1f}%）" if dil_3y is not None else ""
            warnings.append({
                "code": "CAPITAL_DILUTION",
                "title": "股本膨脹警示（Ch.22 現增／稀釋）",
                "detail": f"最新股本較去年同期膨脹 +{cap_growth:.1f}%（>{dil_1y_thr:.0f}%）{d3_note}，留意現金增資、可轉債轉換或配股稀釋效應",
            })
    if not fired_dil_1y and dil_3y is not None and dil_3y > dil_3y_thr:
        warnings.append({
            "code": "CAPITAL_DILUTION_3Y",
            "title": "三年股本累積膨脹警示（《講堂》股本稀釋）",
            "detail": f"近一年股本增幅雖未逾 {dil_1y_thr:.0f}%，但近三年累計股本已膨脹 +{dil_3y:.1f}%（>{dil_3y_thr:.0f}%），留意可轉債分批轉換或多次增資對 EPS 的長期稀釋",
        })

    # 2. Ch.22(三) 業外收支占比過高警示
    non_ops = [q.get("non_op_income") for q in q4 if q.get("non_op_income") is not None]
    pretaxes = [q.get("pretax_income") for q in q4 if q.get("pretax_income") is not None]
    ops = [q.get("op_income") for q in q4 if q.get("op_income") is not None]
    nis = [q.get("net_income") for q in q4 if q.get("net_income") is not None]
    if len(non_ops) == 4 and len(pretaxes) == 4:
        sum_nonop = sum(non_ops)
        sum_pre = sum(pretaxes)
        if abs(sum_pre) > 0 and (abs(sum_nonop) / abs(sum_pre) > 0.40):
            ratio = abs(sum_nonop) / abs(sum_pre) * 100.0
            warnings.append({
                "code": "NON_OP_HEAVY",
                "title": "業外損益占比偏高（Ch.22 業外收支）",
                "detail": f"近四季累計業外收支占稅前淨利比重達 {ratio:.1f}%（>40%），獲利受轉投資或一次性業外影響較大",
            })
    elif len(ops) == 4 and len(nis) == 4 and sum(nis) > 0 and sum(ops) <= 0:
        warnings.append({
            "code": "NON_OP_HEAVY",
            "title": "本業虧損靠業外撐盤（Ch.22 業外收支）",
            "detail": "近四季稅後淨利為正，但本業營業利益合計為負或零，獲利主要來自業外",
        })

    # 3. Ch.22(一) 非廠房長期資產（無形／商譽／長投）暴增警示
    def est_non_ppe(q_obj):
        nca = q_obj.get("noncurrent_assets")
        eq = q_obj.get("total_equity")
        ncl = q_obj.get("noncurrent_liab") or 0.0
        lt_r = q_obj.get("lt_capital_ppe_ratio")
        if nca is not None and eq is not None and lt_r and lt_r > 0:
            ppe = (eq + ncl) / (lt_r / 100.0)
            return max(0.0, nca - ppe), ppe
        return None, None

    nppe_now, ppe_now = est_non_ppe(latest)
    nppe_old, _ = est_non_ppe(prev_yr_q) if prev_yr_q else (None, None)
    if (
        cap_now and cap_now > 0
        and latest.get("bs_detail_checked") == 1
        and prev_yr_q and prev_yr_q.get("bs_detail_checked") == 1
    ):
        i_now = float(latest.get("bs_intangible") or 0.0)
        i_old = float(prev_yr_q.get("bs_intangible") or 0.0)
        e_now = float(latest.get("bs_lt_equity_inv") or 0.0)
        e_old = float(prev_yr_q.get("bs_lt_equity_inv") or 0.0)
        risk_now = i_now + e_now
        risk_old = i_old + e_old

        intang_hit = (
            (i_now / cap_now >= 0.50)
            and ((i_now - i_old) / cap_now >= 0.25)
            and (i_old <= 0 or (i_now - i_old) / i_old >= 0.40)
        )
        eqinv_hit = (
            (e_now / cap_now >= 1.50)
            and e_old > 0
            and ((e_now - e_old) / e_old >= 0.40)
        )
        combo_hit = (
            (risk_now / cap_now >= 2.0)
            and risk_old > 0
            and ((risk_now - risk_old) / risk_old >= 0.40)
        )
        if intang_hit or eqinv_hit or combo_hit:
            parts = []
            if intang_hit or (i_now / cap_now >= 0.30 and i_now > i_old):
                yoy_txt = f"年增 +{(i_now - i_old) / i_old * 100:.1f}%" if i_old > 0 else "由零暴增"
                parts.append(f"無形資產（含商譽）達股本 {i_now / cap_now * 100:.0f}%（{yoy_txt}）")
            if eqinv_hit or (e_now / cap_now >= 0.50 and e_now > e_old):
                yoy_txt = f"年增 +{(e_now - e_old) / e_old * 100:.1f}%" if e_old > 0 else "由零暴增"
                parts.append(f"非流動權益投資達股本 {e_now / cap_now * 100:.0f}%（{yoy_txt}）")
            detail_msg = "、".join(parts) if parts else f"高風險長期資產合計達股本 {risk_now / cap_now * 100:.0f}%"
            warnings.append({
                "code": "INTANGIBLE_SURGE",
                "title": "無形資產／股權長投暴增（Ch.22 官方細項複核）",
                "detail": f"{detail_msg}；已排除按攤銷後成本衡量之金融資產（長天期定存／存單）、使用權資產與遞延所得稅資產，建議檢視併購商譽或轉投資明細",
            })
    elif nppe_now is not None and cap_now and cap_now > 0:
        cap_ratio = nppe_now / cap_now
        if cap_ratio >= 2.0 and nppe_old and nppe_old > 0 and ((nppe_now - nppe_old) / nppe_old >= 0.40):
            surge = (nppe_now - nppe_old) / nppe_old * 100.0
            warnings.append({
                "code": "INTANGIBLE_SURGE",
                "title": "非廠房長期資產暴增（Ch.22 無形資產／商譽檢視）",
                "detail": f"非廠房非流動資產（含商譽／無形資產／長投）達股本 {cap_ratio*100:.0f}% 且年增 +{surge:.1f}%，建議人工檢視併購商譽或長投明細",
            })

    # 4. 《世界》全產業盈餘含金量警示（帳面獲利但近四季 OCF <= 0）
    #    若已觸發此警示，則略過 Ch.23 重資產低含金量以避免重複提示
    ocfs = [q.get("op_cashflow") for q in q4 if q.get("op_cashflow") is not None]
    fired_paper_profit = False
    if len(ocfs) == 4 and len(nis) == 4 and sum(nis) > 0 and sum(ocfs) <= 0:
        fired_paper_profit = True
        warnings.append({
            "code": "PAPER_PROFIT_OCF",
            "title": "帳面獲利但營業現金流為負（《世界》盈餘含金量）",
            "detail": (
                f"近四季累計稅後淨利為正（+{sum(nis)/1000.0:,.1f} 百萬元），但近四季營業活動淨現金流為 "
                f"{sum(ocfs)/1000.0:,.1f} 百萬元（≦0），留意應收帳款或存貨積壓導致紙上富貴"
            ),
        })

    # 5. Ch.23 重資產但營業現金流低於淨利（折舊攤提與盈餘品質檢視）
    if (
        not fired_paper_profit
        and ppe_now and cap_now and cap_now > 0 and (ppe_now / cap_now >= 1.0)
        and len(ocfs) == 4 and len(nis) == 4
    ):
        sum_ni = sum(nis)
        sum_ocf = sum(ocfs)
        if sum_ni > 0 and (sum_ocf / sum_ni < 0.70):
            cf_ratio = sum_ocf / sum_ni * 100.0
            warnings.append({
                "code": "CASH_DEPRECIATION_CHECK",
                "title": "重資產盈餘含金量偏低（Ch.23 折舊年限／現金流檢視）",
                "detail": f"不動產廠房設備大於股本，但近四季營業現金流僅為稅後淨利的 {cf_ratio:.0f}%（<70%），建議檢視折舊攤提年限與應收帳款",
            })

    # 6. 《講堂》應收帳款週轉率連兩季下滑且累計跌幅 >= 20%（掠奪者之指標）
    ar2, ar3, ar4 = q4[-3].get("ar_turnover"), q4[-2].get("ar_turnover"), q4[-1].get("ar_turnover")
    if ar2 is not None and ar3 is not None and ar4 is not None and ar2 > 0:
        if ar4 < ar3 < ar2 and ((ar2 - ar4) / ar2 >= ar_drop_thr):
            drop_pct = (ar2 - ar4) / ar2 * 100.0
            d2, d4 = q4[-3].get("ar_days"), q4[-1].get("ar_days")
            days_note = f"，平均收現日數由 {d2:.1f} 日拉長至 {d4:.1f} 日" if (d2 is not None and d4 is not None) else ""
            warnings.append({
                "code": "AR_TURNOVER_SLUMP",
                "title": "應收帳款週轉連降警示（《講堂》掠奪者指標）",
                "detail": (
                    f"應收款項週轉率由 {q4[-3]['yq']} 的 {ar2:.2f} 次連續兩季下滑至 {q4[-1]['yq']} 的 {ar4:.2f} 次"
                    f"（累計 -{drop_pct:.1f}%{days_note}），留意塞貨或客戶付款轉差風險"
                ),
            })

    # 7. 《世界》自由現金流燒錢靠籌資輸血（現金來源三管道）
    fcfs = [q.get("fcf") for q in q4 if q.get("fcf") is not None]
    fincfs = [q.get("fin_cashflow") for q in q4 if q.get("fin_cashflow") is not None]
    if len(ocfs) == 4 and len(fcfs) == 4 and len(fincfs) == 4:
        if sum(ocfs) <= 0 and sum(fcfs) < 0 and sum(fincfs) > 0:
            bs_cash = latest.get("bs_cash")
            bs_debt = latest.get("bs_fin_debt")
            bs_note = ""
            if bs_cash is not None and bs_debt is not None:
                bs_note = f"（帳上現金 {bs_cash/1000.0:,.1f} vs 金融負債 {bs_debt/1000.0:,.1f} 百萬元）"
            warnings.append({
                "code": "DEBT_FINANCED_BURN",
                "title": "自由現金流燒錢靠籌資輸血（《世界》現金三管道）",
                "detail": (
                    f"近四季營業現金流 {sum(ocfs)/1000.0:,.1f}、自由現金流 {sum(fcfs)/1000.0:,.1f} 百萬元皆為流出，"
                    f"同時籌資現金流入 +{sum(fincfs)/1000.0:,.1f} 百萬元{bs_note}，須防靠舉債或現增撐現金假象"
                ),
            })

    return warnings


def build_checkpoints(latest_ym: str, latest_yq: str, count: int = 12) -> List[Tuple[str, str, str]]:
    """
    Generate rolling chronological evaluation checkpoints ending at (latest_ym, latest_yq).
    Defaults to 12 checkpoints (~1 year / 5 quarters).
    Taiwan statutory deadlines:
      - Q1 report out by May 15 -> used by May, Jun, Jul revenues
      - Q2 report out by Aug 14 -> used by Aug, Sep, Oct(early Nov) or Jul..Sep
      - Q3 report out by Nov 14 -> used by Oct(mid-Nov), Nov, Dec, Jan-Feb
      - Q4 report out by Mar 31 -> used by Mar, Apr
    """
    yr = int(latest_ym[:4])
    mo = int(latest_ym[5:7])

    def yq_available_after_rev_month(y: int, m: int) -> str:
        # When month m's revenue is announced around (y, m+1, 10):
        # m=1 (Feb 10) -> prev_yr Q3
        # m=2 (Mar 10) -> prev_yr Q3 (Q4 due Mar 31)
        # m=3 (Apr 10) -> prev_yr Q4
        # m=4 (May 10) -> prev_yr Q4 (or Q1 on May 15)
        # m=5,6,7 (Jun 10, Jul 10, Aug 10) -> y Q1 (Q2 due Aug 14)
        # m=8,9 (Sep 10, Oct 10) -> y Q2
        # m=10 (Nov 10/14) -> y Q3 (once Q3 out Nov 14)
        # m=11,12 (Dec 10, Jan 10) -> y Q3
        if m in (1, 2):
            q = f"{y-1}Q3"
        elif m in (3, 4):
            q = f"{y-1}Q4"
        elif m in (5, 6, 7):
            q = f"{y}Q1"
        elif m in (8, 9):
            q = f"{y}Q2"
        else:
            q = f"{y}Q3"
        return min(q, latest_yq)

    pts = []
    cy, cm = yr, mo
    while len(pts) < count:
        if cm == 1:
            # Remember Jan alone isn't an evaluation step; jump back to Dec
            cy -= 1
            cm = 12
            continue
        ym_s = f"{cy:04d}-{cm:02d}"
        yq_s = latest_yq if len(pts) == 0 else yq_available_after_rev_month(cy, cm)
        lbl = f"{cy}/{cm:02d}" if cm != 2 else f"{cy}/01-02"
        pts.append((lbl, ym_s, yq_s))
        cm -= 1
        if cm == 1:
            # Skip Jan standalone checkpoint
            cy -= 1
            cm = 12
        elif cm == 0:
            cy -= 1
            cm = 12

    pts.reverse()
    # Also ensure right before Q3 release we check (2026-09, 2026Q2) vs (2026-10, 2026Q3) -> already in pts!
    return pts


def _compute_trimmed_pe_band(valid_rows: List[dict], trim_outliers: bool = True) -> Tuple[Optional[float], Optional[float], set, set]:
    """
    Compute trimmed average PE_Low and PE_High from valid positive-EPS annual rows.
    Reproduces PDF p.13 where single-year extreme P/E spikes (e.g. 26.46x vs ~18.5x) are crossed out,
    and symmetrically trims extreme micro-EPS spikes on PE_Low while guarding against inverted bands.
    Returns (pe_low_avg, pe_high_avg, trimmed_low_years, trimmed_high_years).
    """
    if len(valid_rows) < 2:
        return None, None, set(), set()

    by_hi = sorted(valid_rows, key=lambda r: r["pe_high"])
    by_lo = sorted(valid_rows, key=lambda r: r["pe_low"])
    trim_hi_yrs: set = set()
    trim_lo_yrs: set = set()

    if trim_outliers:
        med_hi = float(statistics.median([r["pe_high"] for r in by_hi]))
        if len(by_hi) >= 4 and by_hi[-1]["pe_high"] > med_hi * 1.28:
            trim_hi_yrs.add(by_hi[-1]["year"])
        elif len(by_hi) == 3 and by_hi[-1]["pe_high"] > med_hi * 1.35:
            trim_hi_yrs.add(by_hi[-1]["year"])

        med_lo = float(statistics.median([r["pe_low"] for r in by_lo]))
        if len(by_lo) >= 4 and (
            by_lo[-1]["pe_low"] > med_lo * 1.35
            or (by_lo[-1]["year"] in trim_hi_yrs and by_lo[-1]["pe_low"] > med_lo * 1.30)
        ):
            trim_lo_yrs.add(by_lo[-1]["year"])
        elif len(by_lo) == 3 and by_lo[-1]["pe_low"] > med_lo * 1.45:
            trim_lo_yrs.add(by_lo[-1]["year"])

        if len(by_lo) - len(trim_lo_yrs) >= 4 and by_lo[0]["pe_low"] < by_lo[1]["pe_low"] * 0.65:
            trim_lo_yrs.add(by_lo[0]["year"])

    use_hi = [r["pe_high"] for r in by_hi if r["year"] not in trim_hi_yrs]
    use_lo = [r["pe_low"] for r in by_lo if r["year"] not in trim_lo_yrs]
    pe_lo_avg = round(sum(use_lo) / len(use_lo), 2)
    pe_hi_avg = round(sum(use_hi) / len(use_hi), 2)

    if pe_lo_avg >= pe_hi_avg:
        union_trim = trim_hi_yrs | trim_lo_yrs
        sym_rows = [r for r in valid_rows if r["year"] not in union_trim]
        if len(sym_rows) >= 2:
            sym_lo = round(sum(r["pe_low"] for r in sym_rows) / len(sym_rows), 2)
            sym_hi = round(sum(r["pe_high"] for r in sym_rows) / len(sym_rows), 2)
            if sym_lo < sym_hi:
                return sym_lo, sym_hi, union_trim, union_trim
        med_lo_f = round(float(statistics.median([r["pe_low"] for r in by_lo])), 2)
        med_hi_f = round(float(statistics.median([r["pe_high"] for r in by_hi])), 2)
        return med_lo_f, med_hi_f, trim_lo_yrs, trim_hi_yrs

    return pe_lo_avg, pe_hi_avg, trim_lo_yrs, trim_hi_yrs


def evaluate_valuation(
    comp: dict,
    revs: Dict[str, dict],
    qs: List[dict],
    annual_rows: List[dict],
    curr_snap: dict,
    avg_score: Optional[float],
    investable: bool,
    aux_warnings: List[Dict[str, str]],
    history_snaps: Optional[List[dict]] = None,
    cp_prices: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Programmatic valuation engine combining:
      1. Step-by-step Conservative Forward EPS Splicing (known Qs + known months + est months)
      2. 5-Year & 3-Year Trimmed Historical P/E High/Low Band, Reward/Risk, and High(-5%)/Low(+10%) Fulfillment
      3. Monthly Revenue & Quarterly Margin Beat / In-Line / Miss Expectation Tracking
      4. 10-Year Backtest Validated Confidence Prerequisites (Margin stability, 8Q FCF>0, Non-Construction, No Dilution)
      5. Rolling 12-Checkpoint Historical Fair-Value Band & Price Trajectory (zero look-ahead)
    Does NOT alter the base 6-indicator score or its 3 gates.
    """
    px = comp.get("close_price")
    is_const = bool(comp.get("is_construction"))
    latest_ym = curr_snap.get("ym") or ""
    latest_yq = curr_snap.get("yq") or ""
    rev_p6 = curr_snap.get("rev_periods_6") or []

    # 1. Historical annual table (up to 6 completed years for rolling lookback; display latest 5) & YTD High/Low
    max_comp_yr = (
        int(latest_yq[:4])
        if (latest_yq and latest_yq.endswith("Q4"))
        else (int(latest_yq[:4]) - 1 if latest_yq else None)
    )
    has_ytd_row = any(ar.get("is_ytd") for ar in annual_rows)
    hl_by_year: Dict[int, Tuple[Optional[float], Optional[float]]] = {}
    all_hist_years = []
    ytd_high = None
    ytd_low = None
    ytd_year = None
    for ar in sorted(annual_rows, key=lambda x: x["year"]):
        yr_v = int(ar["year"])
        hi_v = ar.get("high_price")
        lo_v = ar.get("low_price")
        eps_v = ar.get("eps")
        if ar.get("is_ytd"):
            ytd_year = yr_v
            ytd_high = hi_v
            ytd_low = lo_v
            if px is not None:
                ytd_high = round(max(ytd_high, px), 2) if ytd_high is not None else px
                ytd_low = round(min(ytd_low, px), 2) if ytd_low is not None else px
            hl_by_year[yr_v] = (ytd_low, ytd_high)
            continue
        if max_comp_yr is not None and yr_v > max_comp_yr:
            lo_use, hi_use = lo_v, hi_v
            if not has_ytd_row and px is not None and latest_ym and yr_v == int(latest_ym[:4]):
                hi_use = round(max(hi_use, px), 2) if hi_use is not None else px
                lo_use = round(min(lo_use, px), 2) if lo_use is not None else px
            if lo_use is not None or hi_use is not None:
                hl_by_year[yr_v] = (lo_use, hi_use)
            continue
        if lo_v is not None or hi_v is not None:
            hl_by_year[yr_v] = (lo_v, hi_v)
        pe_h = round(hi_v / eps_v, 2) if (hi_v and eps_v and eps_v > 0) else None
        pe_l = round(lo_v / eps_v, 2) if (lo_v and eps_v and eps_v > 0) else None
        valid_pe = bool(
            eps_v is not None
            and eps_v >= 0.20
            and pe_l is not None
            and pe_h is not None
            and 2.0 <= pe_l <= 120.0
            and 3.0 <= pe_h <= 200.0
            and pe_h >= pe_l
        )
        excl_note = None
        if not valid_pe:
            if eps_v is None or hi_v is None or lo_v is None:
                excl_note = "資料未齊"
            elif eps_v <= 0:
                excl_note = "虧損免計"
            elif eps_v < 0.20 or (pe_h and pe_h > 200.0):
                excl_note = "微利極端PE"
            else:
                excl_note = "極端異常"
        all_hist_years.append({
            "year": yr_v,
            "eps": round(eps_v, 2) if eps_v is not None else None,
            "high_price": round(hi_v, 2) if hi_v is not None else None,
            "low_price": round(lo_v, 2) if lo_v is not None else None,
            "pe_high": pe_h if valid_pe else None,
            "pe_low": pe_l if valid_pe else None,
            "valid": valid_pe,
            "exclude_note": excl_note,
            "trimmed_high": False,
            "trimmed_low": False,
        })

    # Keep most recent 5 completed years for current valuation table
    hist_years = [dict(r) for r in all_hist_years[-5:]]
    valid_5y = [r for r in hist_years if r["valid"]]
    pe_low_5y, pe_high_5y, trim_lo_5y, trim_hi_5y = _compute_trimmed_pe_band(valid_5y, trim_outliers=True)
    for r in hist_years:
        if r["year"] in trim_hi_5y:
            r["trimmed_high"] = True
        if r["year"] in trim_lo_5y:
            r["trimmed_low"] = True

    valid_3y = [r for r in hist_years[-3:] if r["valid"]]
    pe_low_3y, pe_high_3y, _, _ = _compute_trimmed_pe_band(valid_3y, trim_outliers=True)

    # Fallback if 5Y has <2 valid years
    if len(qs) < 4 or len(rev_p6) < 6 or not latest_ym or not latest_yq:
        return {
            "available": False,
            "confidence": "NA",
            "confidence_label": "資料不足",
            "reason": "財報未滿四季或營收未滿六期",
            "hist_years": hist_years,
        }

    # 2. Net Profit Margin (last 4 quarters) & Effective Shares (handles non-NT$10 par value * stocks!)
    q_sub = [q for q in qs if q["yq"] <= latest_yq]
    if len(q_sub) < 4:
        return {
            "available": False,
            "confidence": "NA",
            "confidence_label": "資料不足",
            "reason": "有效季報未滿四季",
            "hist_years": hist_years,
        }
    q4 = q_sub[-4:]
    q_margins_pct: List[float] = []
    q_opms_pct: List[float] = []
    share_samples: List[Tuple[float, Optional[float]]] = []
    for q in q4:
        rq = q.get("revenue")
        nq = q.get("net_income")
        eq = q.get("eps")
        oq = q.get("op_margin")
        cq = q.get("common_stock")
        if not rq or rq <= 0 or nq is None:
            return {
                "available": False,
                "confidence": "NA",
                "confidence_label": "不適用（無營收）",
                "reason": "近四季單季營收為零或缺值",
                "hist_years": hist_years,
            }
        q_margins_pct.append(nq / rq * 100.0)
        if oq is not None:
            q_opms_pct.append(float(oq))
        if eq is not None and abs(eq) >= 0.05 and (nq / eq) > 0:
            share_samples.append((nq / eq, cq))

    if not share_samples:
        # Fallback to latest common_stock / 10 if all 4 quarters had EPS ~ 0
        cap_latest = q4[-1].get("common_stock")
        if not cap_latest or cap_latest <= 0:
            return {
                "available": False,
                "confidence": "NA",
                "confidence_label": "資料不足",
                "reason": "無法推算有效股數",
                "hist_years": hist_years,
            }
        effective_shares_k = cap_latest / 10.0
    else:
        cap_latest = q4[-1].get("common_stock")
        adj_sh_list = []
        for sh_k, c_ref in share_samples:
            if cap_latest and c_ref and c_ref > 0:
                adj_sh_list.append(sh_k * (cap_latest / c_ref))
            else:
                adj_sh_list.append(sh_k)
        effective_shares_k = float(statistics.median(adj_sh_list))

    cap_latest = q4[-1].get("common_stock")
    implied_par = round(cap_latest / effective_shares_k, 1) if (cap_latest and effective_shares_k > 0) else 10.0
    capital_yi = round(cap_latest / 100000.0, 2) if cap_latest else round(effective_shares_k / 10000.0, 2)

    est_net_margin_pct = round(sum(q_margins_pct) / 4.0, 2)
    nm_std_pct = round(float(statistics.pstdev(q_margins_pct)), 2)
    margin_rising_streak = bool(
        q_margins_pct[0] < q_margins_pct[1] < q_margins_pct[2] < q_margins_pct[3]
    )

    # Quarterly margin expectation tracking (latest Q vs prior 3Q mean)
    prev3_nm = sum(q_margins_pct[:3]) / 3.0
    latest_nm = q_margins_pct[-1]
    if latest_nm >= prev3_nm + 0.8 and latest_nm > 0:
        margin_tracking = "BEAT"
        margin_tracking_label = f"超乎預期（{q4[-1]['yq']} 淨利率 {latest_nm:.2f}% 優於前三季均 {prev3_nm:.2f}%）"
    elif latest_nm <= prev3_nm - 0.8 or latest_nm <= 0:
        margin_tracking = "MISS"
        margin_tracking_label = f"不如預期（{q4[-1]['yq']} 淨利率 {latest_nm:.2f}% 低於前三季均 {prev3_nm:.2f}%）"
    else:
        margin_tracking = "INLINE"
        margin_tracking_label = f"符合預期（{q4[-1]['yq']} 淨利率 {latest_nm:.2f}% 近於前三季均 {prev3_nm:.2f}%）"

    # 3. Conservative Revenue YoY (PDF p.4-5: min(avg6, latest)) & Monthly tracking
    rev_yoy_avg6 = round(sum(p["yoy"] for p in rev_p6) / len(rev_p6), 2)
    rev_yoy_latest = round(rev_p6[-1]["yoy"], 2)
    raw_min_yoy = min(rev_yoy_avg6, rev_yoy_latest)
    est_rev_yoy_pct = round(max(-60.0, min(120.0, raw_min_yoy)), 2)

    if rev_yoy_latest >= rev_yoy_avg6 + 3.0 and rev_yoy_latest > 0:
        rev_tracking = "BEAT"
        rev_tracking_label = f"超乎預期（{rev_p6[-1]['label']} 年增 {rev_yoy_latest:+.1f}% 強於近六期均 {rev_yoy_avg6:+.1f}%）"
    elif rev_yoy_latest <= rev_yoy_avg6 - 5.0 or (rev_yoy_avg6 > 0 and rev_yoy_latest < 0):
        rev_tracking = "MISS"
        rev_tracking_label = f"不如預期（{rev_p6[-1]['label']} 年增 {rev_yoy_latest:+.1f}% 弱於近六期均 {rev_yoy_avg6:+.1f}%）"
    else:
        rev_tracking = "INLINE"
        rev_tracking_label = f"符合預期（{rev_p6[-1]['label']} 年增 {rev_yoy_latest:+.1f}% 與近六期均 {rev_yoy_avg6:+.1f}% 相當）"

    # 4. Spliced Full-Year Forward EPS for Current Year (e.g. 2026E) + Next Year Outlook (e.g. 2027E)
    curr_yr = int(latest_ym[:4])
    q_by_yq = {q["yq"]: q for q in q_sub}
    known_q_ni_k = 0.0
    known_q_rev_k = 0.0
    known_q_eps = 0.0
    known_qs_lbl: List[str] = []
    known_unrep_rev_k = 0.0
    known_unrep_months: List[str] = []
    rem_base_rev_k = 0.0
    rem_months: List[str] = []

    for qn in (1, 2, 3, 4):
        yq_s = f"{curr_yr}Q{qn}"
        if yq_s <= latest_yq and yq_s in q_by_yq and q_by_yq[yq_s].get("net_income") is not None:
            known_q_ni_k += q_by_yq[yq_s]["net_income"]
            known_q_rev_k += (q_by_yq[yq_s].get("revenue") or 0.0)
            known_q_eps += (q_by_yq[yq_s].get("eps") or 0.0)
            known_qs_lbl.append(f"Q{qn}")
        else:
            for m_i in (3 * qn - 2, 3 * qn - 1, 3 * qn):
                ym_s = f"{curr_yr:04d}-{m_i:02d}"
                if ym_s <= latest_ym and ym_s in revs and revs[ym_s].get("rev_curr") is not None:
                    known_unrep_rev_k += revs[ym_s]["rev_curr"]
                    known_unrep_months.append(f"{m_i}月")
                else:
                    prev_ym_s = f"{curr_yr - 1:04d}-{m_i:02d}"
                    base_m_k = (revs.get(prev_ym_s) or {}).get("rev_curr")
                    if base_m_k is None:
                        # Fallback to average monthly revenue of q4
                        base_m_k = sum((q.get("revenue") or 0.0) for q in q4) / 12.0
                    rem_base_rev_k += base_m_k
                    rem_months.append(f"{m_i}月")

    est_rem_rev_k = rem_base_rev_k * (1.0 + est_rev_yoy_pct / 100.0)
    nm_ratio = est_net_margin_pct / 100.0
    est_total_ni_curr_k = known_q_ni_k + (known_unrep_rev_k + est_rem_rev_k) * nm_ratio
    est_eps_curr = round(est_total_ni_curr_k / effective_shares_k, 2)
    est_full_rev_curr_k = known_q_rev_k + known_unrep_rev_k + est_rem_rev_k

    # Run-rate sanity check (PDF p.5: compare estimated remaining monthly avg vs latest month revenue)
    latest_m_rev_m = round((revs.get(latest_ym, {}).get("rev_curr") or 0.0) / 1000.0, 1)
    est_rem_monthly_avg_m = round((est_rem_rev_k / max(1, len(rem_months))) / 1000.0, 1) if rem_months else None
    runrate_conservative = bool(
        est_rem_monthly_avg_m is None
        or latest_m_rev_m <= 0
        or est_rem_monthly_avg_m <= latest_m_rev_m * 1.08
    )

    # Next-year outlook (e.g. 2027E)
    next_yr = curr_yr + 1
    next_yoy_pct = round(max(-35.0, min(50.0, est_rev_yoy_pct)), 2)
    est_full_rev_next_k = est_full_rev_curr_k * (1.0 + next_yoy_pct / 100.0)
    est_eps_next = round((est_full_rev_next_k * nm_ratio) / effective_shares_k, 2)

    # 5. Prerequisites & Confidence Level (10-Year Backtest Validated!)
    warn_codes = {w.get("code") for w in aux_warnings}
    has_zero = bool(curr_snap.get("has_zero_item"))
    geju_pass = bool(curr_snap.get("is_complete") and avg_score is not None and avg_score >= 3.0 and not has_zero)
    opm_gap_avg = (
        sum(abs(q_margins_pct[i] - q_opms_pct[i]) for i in range(4)) / 4.0
        if len(q_opms_pct) == 4
        else 3.0
    )
    margin_stable = bool(
        est_net_margin_pct >= 3.0
        and min(q_margins_pct) > 0
        and nm_std_pct <= max(2.5, 0.30 * abs(est_net_margin_pct))
        and "NON_OP_HEAVY" not in warn_codes
        and opm_gap_avg <= 7.0
    )
    q_fcf_vals = [q.get("fcf") or 0.0 for q in q_sub[-8:]]
    fcf_clean = bool(
        sum(q_fcf_vals) > 0
        and "CAPITAL_DILUTION" not in warn_codes
        and "INTANGIBLE_SURGE" not in warn_codes
    )
    industry_fit = not is_const

    prereqs = {
        "geju_ok": geju_pass,
        "margin_stable": margin_stable,
        "fcf_clean": fcf_clean,
        "industry_fit": industry_fit,
    }

    if pe_low_5y is None or pe_high_5y is None:
        base_conf_if_pos = "LOW"
        base_conf_label_if_pos = "歷史PE樣本不足"
    elif not industry_fit:
        base_conf_if_pos = "LOW"
        base_conf_label_if_pos = "低把握度（營建入帳波動大）"
    elif has_zero or (avg_score is not None and avg_score < 2.0) or est_net_margin_pct < 1.5:
        base_conf_if_pos = "LOW"
        base_conf_label_if_pos = "低把握度（基本面偏弱或微利）"
    elif geju_pass and margin_stable and fcf_clean:
        base_conf_if_pos = "HIGH"
        base_conf_label_if_pos = "高把握度（淨利率與現金流穩健）"
    else:
        base_conf_if_pos = "MEDIUM"
        base_conf_label_if_pos = "中把握度（留意淨利率或業外波動）"

    if est_eps_curr <= 0:
        confidence = "NA"
        confidence_label = "不適用本益比（預估虧損）"
    else:
        confidence = base_conf_if_pos
        confidence_label = base_conf_label_if_pos

    # 6. Compute horizon valuation metrics (Current Year & Next Year + 5Y Trimmed Band)
    def _compute_horizon_band(est_eps_h: float, hl_pair: Optional[Tuple[Optional[float], Optional[float]]]) -> Dict[str, Any]:
        h_conf = "NA" if (est_eps_h is None or est_eps_h <= 0) else base_conf_if_pos
        fpe_h = round(px / est_eps_h, 1) if (px and est_eps_h > 0) else None
        out: Dict[str, Any] = {
            "forward_pe": fpe_h,
            "target_low": None,
            "target_mid": None,
            "target_high": None,
            "low_fulfill_px": None,
            "high_fulfill_px": None,
            "low_fulfilled": None,
            "high_fulfilled": None,
            "dist_l_pct": None,
            "dist_m_pct": None,
            "dist_h_pct": None,
            "upside_pct": None,
            "downside_pct": None,
            "band_pos_pct": None,
            "reward_risk": None,
            "favorable_rr": False,
            "trough_pe_warning": False,
            "zone": "NA",
            "zone_label": "不適用",
            "confidence": h_conf,
            "sweet_spot": False,
        }
        if px and px > 0 and est_eps_h > 0 and pe_low_5y and pe_high_5y and pe_high_5y > pe_low_5y:
            tl = round(pe_low_5y * est_eps_h, 2)
            th = round(pe_high_5y * est_eps_h, 2)
            tm = round(0.5 * (tl + th), 2)
            h_fp = round(th / 1.05, 2)
            l_fp = round(tl * 1.10, 2)
            h_lo_hl, h_hi_hl = hl_pair if hl_pair else (None, None)
            hi_ful = bool(h_hi_hl >= h_fp) if h_hi_hl is not None else None
            lo_ful = bool(h_lo_hl <= l_fp) if h_lo_hl is not None else None

            dl = round((px / tl - 1.0) * 100.0, 1)
            dm = round((px / tm - 1.0) * 100.0, 1)
            dh = round((px / th - 1.0) * 100.0, 1)
            up = round((th / px - 1.0) * 100.0, 1)
            dn = round((tl / px - 1.0) * 100.0, 1)
            bpos = round((px - tl) / (th - tl) * 100.0, 1) if th > tl + 0.01 else 50.0

            risk_abs = abs(min(0.0, dn))
            if up > 0 and risk_abs >= 1.0:
                rr = round(up / risk_abs, 2)
            elif up > 0 and risk_abs < 1.0:
                rr = None
            else:
                rr = 0.0
            fav_rr = bool(up > risk_abs)

            trough_warn = bool(dl < -20.0)
            if trough_warn:
                z = "EXTREME_LOW"
                z_lbl = "遠低於 L（低基期失真）"
            elif px < tl:
                z = "BELOW_L"
                z_lbl = "低於低點 L（抗跌折價區）"
            elif px <= tm:
                z = "L_TO_MID"
                z_lbl = "L～中線（核心修復區）"
            elif px <= th:
                z = "MID_TO_H"
                z_lbl = "中線～H（穩健趨勢區）"
            else:
                z = "RERATING_OR_HOT"
                if investable and (rev_tracking == "BEAT" or margin_tracking == "BEAT"):
                    z_lbl = "超過高點 H（業績超預期）"
                else:
                    z_lbl = "超過高點 H（無驚喜追高風險）"

            sw = bool(
                investable
                and h_conf == "HIGH"
                and dl >= -20.0
                and px <= tm
                and not trough_warn
            )
            out.update({
                "target_low": tl,
                "target_mid": tm,
                "target_high": th,
                "low_fulfill_px": l_fp,
                "high_fulfill_px": h_fp,
                "low_fulfilled": lo_ful,
                "high_fulfilled": hi_ful,
                "dist_l_pct": dl,
                "dist_m_pct": dm,
                "dist_h_pct": dh,
                "upside_pct": up,
                "downside_pct": dn,
                "band_pos_pct": bpos,
                "reward_risk": rr,
                "favorable_rr": fav_rr,
                "trough_pe_warning": trough_warn,
                "zone": z,
                "zone_label": z_lbl,
                "sweet_spot": sw,
            })
        return out

    curr_band = _compute_horizon_band(est_eps_curr, hl_by_year.get(curr_yr))
    next_band = _compute_horizon_band(est_eps_next, hl_by_year.get(next_yr))

    forward_pe = curr_band["forward_pe"]
    forward_pe_next = next_band["forward_pe"]
    target_high = curr_band["target_high"]
    target_low = curr_band["target_low"]
    high_fulfill_px = curr_band["high_fulfill_px"]
    low_fulfill_px = curr_band["low_fulfill_px"]
    high_fulfilled = curr_band["high_fulfilled"]
    low_fulfilled = curr_band["low_fulfilled"]
    target_mid = curr_band["target_mid"]
    dist_l_pct = curr_band["dist_l_pct"]
    dist_m_pct = curr_band["dist_m_pct"]
    dist_h_pct = curr_band["dist_h_pct"]
    upside_pct = curr_band["upside_pct"]
    downside_pct = curr_band["downside_pct"]
    band_pos_pct = curr_band["band_pos_pct"]
    reward_risk = curr_band["reward_risk"]
    favorable_rr = curr_band["favorable_rr"]
    zone = curr_band["zone"]
    zone_label = curr_band["zone_label"]
    trough_pe_warning = curr_band["trough_pe_warning"]
    sweet_spot = curr_band["sweet_spot"]

    # 7. Rolling 12-Checkpoint Historical Fair-Value Band & Price Trajectory (Zero Look-Ahead)
    val_history: List[Dict[str, Any]] = []
    if history_snaps:
        cp_px_lookup = cp_prices or {}
        n_hs = len(history_snaps)
        for i_cp, h_item in enumerate(history_snaps):
            c_lbl = h_item["label"]
            c_ym = h_item["ym"]
            c_yq = h_item["yq"]
            if i_cp == n_hs - 1:
                val_history.append({
                    "label": c_lbl,
                    "ym": c_ym,
                    "yq": c_yq,
                    "yr": curr_yr,
                    "eps": est_eps_curr,
                    "revyoy": est_rev_yoy_pct,
                    "nm": est_net_margin_pct,
                    "pel": pe_low_5y,
                    "peh": pe_high_5y,
                    "tl": target_low,
                    "tm": target_mid,
                    "th": target_high,
                    "px": px,
                    "fpe": forward_pe,
                    "pos": band_pos_pct,
                    "dist_l": dist_l_pct,
                    "dist_h": dist_h_pct,
                    "zone": zone,
                })
                continue

            c_snap = h_item.get("_full") or {}
            rev_p6_cp = c_snap.get("rev_periods_6") or []
            q_sub_cp = [q for q in qs if q["yq"] <= c_yq]
            max_comp_yr = int(c_yq[:4]) if c_yq.endswith("Q4") else (int(c_yq[:4]) - 1)
            cp_hist_5y = [r for r in all_hist_years if r["year"] <= max_comp_yr][-5:]
            cp_pel, cp_peh, _, _ = _compute_trimmed_pe_band([r for r in cp_hist_5y if r["valid"]], trim_outliers=True)
            px_cp = cp_px_lookup.get(c_ym)

            if len(q_sub_cp) < 4 or len(rev_p6_cp) < 6 or not c_ym or not c_yq:
                val_history.append({
                    "label": c_lbl, "ym": c_ym, "yq": c_yq, "yr": int(c_ym[:4]) if c_ym else None,
                    "eps": None, "revyoy": None, "nm": None, "pel": cp_pel, "peh": cp_peh,
                    "tl": None, "tm": None, "th": None, "px": px_cp, "fpe": None, "pos": None,
                    "dist_l": None, "dist_h": None, "zone": "NA",
                })
                continue

            q4_cp = q_sub_cp[-4:]
            nms_cp: List[float] = []
            sh_samps_cp: List[Tuple[float, Optional[float]]] = []
            bad_cp = False
            for q in q4_cp:
                rq_c, nq_c, eq_c, cq_c = q.get("revenue"), q.get("net_income"), q.get("eps"), q.get("common_stock")
                if not rq_c or rq_c <= 0 or nq_c is None:
                    bad_cp = True
                    break
                nms_cp.append(nq_c / rq_c * 100.0)
                if eq_c is not None and abs(eq_c) >= 0.05 and (nq_c / eq_c) > 0:
                    sh_samps_cp.append((nq_c / eq_c, cq_c))
            if bad_cp:
                val_history.append({
                    "label": c_lbl, "ym": c_ym, "yq": c_yq, "yr": int(c_ym[:4]),
                    "eps": None, "revyoy": None, "nm": None, "pel": cp_pel, "peh": cp_peh,
                    "tl": None, "tm": None, "th": None, "px": px_cp, "fpe": None, "pos": None,
                    "dist_l": None, "dist_h": None, "zone": "NA",
                })
                continue

            cap_cp = q4_cp[-1].get("common_stock")
            if not sh_samps_cp:
                sh_cp_k = (cap_cp / 10.0) if (cap_cp and cap_cp > 0) else effective_shares_k
            else:
                adj_cp = [
                    (sh_k * (cap_cp / c_ref)) if (cap_cp and c_ref and c_ref > 0) else sh_k
                    for sh_k, c_ref in sh_samps_cp
                ]
                sh_cp_k = float(statistics.median(adj_cp))

            # Normalize big par/stock splits (>=1.65x) within last 12M to today's share basis
            if effective_shares_k > 0 and sh_cp_k > 0 and (
                (effective_shares_k / sh_cp_k) >= 1.65 or (effective_shares_k / sh_cp_k) <= 0.60
            ):
                sh_use_k = effective_shares_k
            else:
                sh_use_k = sh_cp_k

            nm_cp = round(sum(nms_cp) / 4.0, 2)
            avg6_cp = round(sum(p["yoy"] for p in rev_p6_cp) / len(rev_p6_cp), 2)
            lat_cp = round(rev_p6_cp[-1]["yoy"], 2)
            yoy_cp = round(max(-60.0, min(120.0, min(avg6_cp, lat_cp))), 2)

            yr_cp = int(c_ym[:4])
            q_by_yq_cp = {q["yq"]: q for q in q_sub_cp}
            k_ni_cp = 0.0
            k_unrep_cp = 0.0
            rem_base_cp = 0.0
            for qn in (1, 2, 3, 4):
                yq_s = f"{yr_cp}Q{qn}"
                if yq_s <= c_yq and yq_s in q_by_yq_cp and q_by_yq_cp[yq_s].get("net_income") is not None:
                    k_ni_cp += q_by_yq_cp[yq_s]["net_income"]
                else:
                    for m_i in (3 * qn - 2, 3 * qn - 1, 3 * qn):
                        ym_s = f"{yr_cp:04d}-{m_i:02d}"
                        if ym_s <= c_ym and ym_s in revs and revs[ym_s].get("rev_curr") is not None:
                            k_unrep_cp += revs[ym_s]["rev_curr"]
                        else:
                            bm = (revs.get(f"{yr_cp - 1:04d}-{m_i:02d}") or {}).get("rev_curr")
                            if bm is None:
                                bm = sum((q.get("revenue") or 0.0) for q in q4_cp) / 12.0
                            rem_base_cp += bm

            tot_ni_cp_k = k_ni_cp + (k_unrep_cp + rem_base_cp * (1.0 + yoy_cp / 100.0)) * (nm_cp / 100.0)
            eps_cp = round(tot_ni_cp_k / sh_use_k, 2) if sh_use_k > 0 else None
            fpe_cp = round(px_cp / eps_cp, 1) if (px_cp and px_cp > 0 and eps_cp and eps_cp > 0) else None
            tl_cp = tm_cp = th_cp = pos_cp = dist_l_cp = dist_h_cp = None
            zone_cp = "NA"
            if eps_cp and eps_cp > 0 and cp_pel and cp_peh and cp_peh > cp_pel:
                tl_cp = round(cp_pel * eps_cp, 2)
                th_cp = round(cp_peh * eps_cp, 2)
                tm_cp = round(0.5 * (tl_cp + th_cp), 2)
                if px_cp and px_cp > 0 and th_cp > tl_cp + 0.01:
                    pos_cp = round((px_cp - tl_cp) / (th_cp - tl_cp) * 100.0, 1)
                    dist_l_cp = round((px_cp / tl_cp - 1.0) * 100.0, 1)
                    dist_h_cp = round((px_cp / th_cp - 1.0) * 100.0, 1)
                    if dist_l_cp < -20.0:
                        zone_cp = "EXTREME_LOW"
                    elif px_cp < tl_cp:
                        zone_cp = "BELOW_L"
                    elif px_cp <= tm_cp:
                        zone_cp = "L_TO_MID"
                    elif px_cp <= th_cp:
                        zone_cp = "MID_TO_H"
                    else:
                        zone_cp = "RERATING_OR_HOT"

            val_history.append({
                "label": c_lbl,
                "ym": c_ym,
                "yq": c_yq,
                "yr": yr_cp,
                "eps": eps_cp,
                "revyoy": yoy_cp,
                "nm": nm_cp,
                "pel": cp_pel,
                "peh": cp_peh,
                "tl": tl_cp,
                "tm": tm_cp,
                "th": th_cp,
                "px": px_cp,
                "fpe": fpe_cp,
                "pos": pos_cp,
                "dist_l": dist_l_cp,
                "dist_h": dist_h_cp,
                "zone": zone_cp,
            })

    return {
        "available": True,
        "confidence": confidence,
        "confidence_label": confidence_label,
        "prereqs": prereqs,
        "sweet_spot": sweet_spot,
        "trough_pe_warning": trough_pe_warning,
        "implied_par": implied_par,
        "capital_yi": capital_yi,
        "effective_shares_k": round(effective_shares_k, 1),
        "rev_yoy_avg6": rev_yoy_avg6,
        "rev_yoy_latest": rev_yoy_latest,
        "est_rev_yoy_pct": est_rev_yoy_pct,
        "est_net_margin_pct": est_net_margin_pct,
        "nm_std_pct": nm_std_pct,
        "q_margins_4": [round(x, 2) for x in q_margins_pct],
        "margin_rising_streak": margin_rising_streak,
        "rev_tracking": rev_tracking,
        "rev_tracking_label": rev_tracking_label,
        "margin_tracking": margin_tracking,
        "margin_tracking_label": margin_tracking_label,
        "latest_m_rev_m": latest_m_rev_m,
        "est_rem_monthly_avg_m": est_rem_monthly_avg_m,
        "runrate_conservative": runrate_conservative,
        "curr_horizon": {
            "year": curr_yr,
            "est_eps": est_eps_curr,
            **curr_band,
            "known_qs": known_qs_lbl,
            "known_q_eps": round(known_q_eps, 2),
            "known_q_ni_m": round(known_q_ni_k / 1000.0, 2),
            "known_q_rev_m": round(known_q_rev_k / 1000.0, 1),
            "known_unrep_months": known_unrep_months,
            "known_unrep_rev_m": round(known_unrep_rev_k / 1000.0, 1),
            "rem_months": rem_months,
            "rem_base_rev_m": round(rem_base_rev_k / 1000.0, 1),
            "est_rem_rev_m": round(est_rem_rev_k / 1000.0, 1),
            "est_full_rev_m": round(est_full_rev_curr_k / 1000.0, 1),
        },
        "next_horizon": {
            "year": next_yr,
            "est_rev_yoy_pct": next_yoy_pct,
            "est_eps": est_eps_next,
            **next_band,
            "base_full_rev_m": round(est_full_rev_curr_k / 1000.0, 1),
            "est_full_rev_m": round(est_full_rev_next_k / 1000.0, 1),
        },
        "pe_low_5y": pe_low_5y,
        "pe_high_5y": pe_high_5y,
        "pe_low_3y": pe_low_3y,
        "pe_high_3y": pe_high_3y,
        "pe_valid_years_5y": len(valid_5y),
        "pe_5y_3y_identical": bool(
            pe_low_5y is not None
            and pe_low_3y is not None
            and len(valid_5y) == len(valid_3y)
            and pe_low_5y == pe_low_3y
            and pe_high_5y == pe_high_3y
        ),
        "ytd_year": ytd_year,
        "ytd_high": ytd_high,
        "ytd_low": ytd_low,
        "target_low": target_low,
        "target_mid": target_mid,
        "target_high": target_high,
        "low_fulfill_px": low_fulfill_px,
        "high_fulfill_px": high_fulfill_px,
        "low_fulfilled": low_fulfilled,
        "high_fulfilled": high_fulfilled,
        "dist_l_pct": dist_l_pct,
        "dist_m_pct": dist_m_pct,
        "dist_h_pct": dist_h_pct,
        "upside_pct": upside_pct,
        "downside_pct": downside_pct,
        "band_pos_pct": band_pos_pct,
        "reward_risk": reward_risk,
        "favorable_rr": favorable_rr,
        "zone": zone,
        "zone_label": zone_label,
        "hist_years": hist_years,
        "val_history": val_history,
    }


def evaluate_financial_health(
    comp: dict,
    revs: Dict[str, dict],
    qs: List[dict],
    valuation: dict,
    latest_ym: str,
) -> Dict[str, Any]:
    """
    Build supplementary 《財務自由的講堂 × 世界》financial quality, cash-source,
    financial-debt, dilution, market-cap, and liquidity summary (display-only;
    does NOT alter base 6-indicator score or valuation sweet-spot gates).
    """
    px = comp.get("close_price")
    latest_q = qs[-1] if qs else {}
    q4 = qs[-4:] if len(qs) >= 4 else qs
    q_by_yq = {q["yq"]: q for q in qs}

    eff_sh_k = (valuation or {}).get("effective_shares_k")
    if not eff_sh_k or eff_sh_k <= 0:
        cap_l = latest_q.get("common_stock")
        eff_sh_k = (cap_l / 10.0) if (cap_l and cap_l > 0) else None
    market_cap_yi = round(eff_sh_k * px / 100000.0, 2) if (eff_sh_k and px and px > 0) else None

    ftd = comp.get("first_trade_date")
    ref_date_str = comp.get("price_date") or (f"{latest_ym}-28" if latest_ym else None)
    listing_years = None
    if ftd and ref_date_str:
        try:
            d0 = dt.date.fromisoformat(str(ftd)[:10])
            d1 = dt.date.fromisoformat(str(ref_date_str)[:10])
            listing_years = round(max(0.0, (d1 - d0).days / 365.25), 1)
        except ValueError:
            listing_years = None

    cap_now = latest_q.get("common_stock")
    dil_1y_pct = None
    dil_3y_pct = None
    if cap_now and cap_now > 0 and latest_q.get("yq"):
        ly = int(latest_q["yq"][:4])
        lqn = latest_q["yq"][4:]
        q1y = q_by_yq.get(f"{ly - 1}{lqn}")
        q3y = q_by_yq.get(f"{ly - 3}{lqn}")
        if q1y and q1y.get("common_stock") and q1y["common_stock"] > 0:
            dil_1y_pct = round((cap_now - q1y["common_stock"]) / q1y["common_stock"] * 100.0, 2)
        if q3y and q3y.get("common_stock") and q3y["common_stock"] > 0:
            dil_3y_pct = round((cap_now - q3y["common_stock"]) / q3y["common_stock"] * 100.0, 2)

    ni_4q = [q.get("net_income") for q in q4 if q.get("net_income") is not None]
    ocf_4q = [q.get("op_cashflow") for q in q4 if q.get("op_cashflow") is not None]
    icf_4q = [q.get("inv_cashflow") for q in q4 if q.get("inv_cashflow") is not None]
    fcf_4q = [q.get("fcf") for q in q4 if q.get("fcf") is not None]
    fincf_4q = [q.get("fin_cashflow") for q in q4 if q.get("fin_cashflow") is not None]

    sum_ni4 = sum(ni_4q) if len(ni_4q) == 4 else None
    sum_ocf4 = sum(ocf_4q) if len(ocf_4q) == 4 else None
    sum_icf4 = sum(icf_4q) if len(icf_4q) == 4 else None
    sum_fcf4 = sum(fcf_4q) if len(fcf_4q) == 4 else None
    sum_fincf4 = sum(fincf_4q) if len(fincf_4q) == 4 else None
    ocf_to_ni_pct = round(sum_ocf4 / sum_ni4 * 100.0, 1) if (sum_ocf4 is not None and sum_ni4 is not None and sum_ni4 > 0) else None

    ar_latest = round(latest_q["ar_turnover"], 2) if latest_q.get("ar_turnover") is not None else None
    ar_days_latest = round(latest_q["ar_days"], 1) if latest_q.get("ar_days") is not None else None
    ar_2q_chg = None
    if len(q4) >= 3 and q4[-3].get("ar_turnover") and q4[-3]["ar_turnover"] > 0 and q4[-1].get("ar_turnover") is not None:
        ar_2q_chg = round((q4[-1]["ar_turnover"] - q4[-3]["ar_turnover"]) / q4[-3]["ar_turnover"] * 100.0, 1)

    bs_cash = latest_q.get("bs_cash")
    bs_fin_debt = latest_q.get("bs_fin_debt")
    bs_assets = latest_q.get("bs_total_assets")
    bs_liab = latest_q.get("bs_total_liab")
    cash_m = round(bs_cash / 1000.0, 1) if bs_cash is not None else None
    fin_debt_m = round(bs_fin_debt / 1000.0, 1) if bs_fin_debt is not None else None
    op_liab_m = round(max(0.0, bs_liab - bs_fin_debt) / 1000.0, 1) if (bs_liab is not None and bs_fin_debt is not None) else None
    net_cash_m = round((bs_cash - bs_fin_debt) / 1000.0, 1) if (bs_cash is not None and bs_fin_debt is not None) else None
    fin_debt_to_assets_pct = round(bs_fin_debt / bs_assets * 100.0, 1) if (bs_fin_debt is not None and bs_assets and bs_assets > 0) else None
    debt_ratio_pct = round(latest_q["debt_ratio"], 1) if latest_q.get("debt_ratio") is not None else None

    return {
        "market_cap_yi": market_cap_yi,
        "avg_vol_20d_lots": round(comp["avg_vol_20d_lots"], 1) if comp.get("avg_vol_20d_lots") is not None else None,
        "avg_turnover_20d_m": round(comp["avg_turnover_20d_m"], 1) if comp.get("avg_turnover_20d_m") is not None else None,
        "first_trade_date": ftd,
        "listing_years": listing_years,
        "dilution_1y_pct": dil_1y_pct,
        "dilution_3y_pct": dil_3y_pct,
        "ni_4q_m": round(sum_ni4 / 1000.0, 1) if sum_ni4 is not None else None,
        "ocf_4q_m": round(sum_ocf4 / 1000.0, 1) if sum_ocf4 is not None else None,
        "icf_4q_m": round(sum_icf4 / 1000.0, 1) if sum_icf4 is not None else None,
        "fcf_4q_m": round(sum_fcf4 / 1000.0, 1) if sum_fcf4 is not None else None,
        "fincf_4q_m": round(sum_fincf4 / 1000.0, 1) if sum_fincf4 is not None else None,
        "ocf_to_ni_pct": ocf_to_ni_pct,
        "ar_turnover_latest": ar_latest,
        "ar_days_latest": ar_days_latest,
        "ar_2q_change_pct": ar_2q_chg,
        "bs_yq": latest_q.get("yq"),
        "cash_m": cash_m,
        "fin_debt_m": fin_debt_m,
        "op_liab_m": op_liab_m,
        "net_cash_m": net_cash_m,
        "fin_debt_to_assets_pct": fin_debt_to_assets_pct,
        "debt_ratio_pct": debt_ratio_pct,
    }


def score_entire_market(db_path: str = DB_PATH, out_json: str = OUT_JSON_PATH) -> dict:
    cfg = load_config()
    exempt_codes = set(
        str(c) for c in cfg.get("inventory_turnover", {}).get("low_inventory_exemption", {}).get("book_p107_exempt_codes", [])
    )

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    companies = [dict(r) for r in conn.execute("SELECT * FROM companies ORDER BY stock_id").fetchall()]
    all_revs = conn.execute("SELECT * FROM monthly_revenues ORDER BY stock_id, ym").fetchall()
    all_qs = conn.execute("SELECT * FROM quarterly_financials ORDER BY stock_id, yq").fetchall()
    has_val_tbl = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='annual_valuation_history'"
    ).fetchone()
    all_annual_vals = (
        conn.execute("SELECT * FROM annual_valuation_history ORDER BY stock_id, year").fetchall()
        if has_val_tbl
        else []
    )
    has_cp_tbl = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='checkpoint_prices'"
    ).fetchone()
    all_cp_prices = (
        conn.execute("SELECT stock_id, ym, close_price FROM checkpoint_prices").fetchall()
        if has_cp_tbl
        else []
    )
    meta_rows = {r["source_key"]: dict(r) for r in conn.execute("SELECT * FROM fetch_meta").fetchall()}
    conn.close()

    annual_val_map: Dict[str, List[dict]] = {}
    for ar in all_annual_vals:
        ad = dict(ar)
        annual_val_map.setdefault(ad["stock_id"], []).append(ad)

    cp_price_map: Dict[str, Dict[str, float]] = {}
    for cr in all_cp_prices:
        if cr["close_price"] is not None:
            cp_price_map.setdefault(cr["stock_id"], {})[cr["ym"]] = float(cr["close_price"])

    nonfin_ids = {c["stock_id"] for c in companies if not c["is_financial"]}
    min_cov = max(1, int(len(nonfin_ids) * 0.5))

    rev_map: Dict[str, Dict[str, dict]] = {}
    ym_cov: Dict[str, set] = {}
    for r in all_revs:
        d = dict(r)
        rev_map.setdefault(d["stock_id"], {})[d["ym"]] = d
        if d["stock_id"] in nonfin_ids:
            ym_cov.setdefault(d["ym"], set()).add(d["stock_id"])
    qual_yms = [ym for ym in sorted(ym_cov.keys()) if len(ym_cov[ym]) >= min_cov]
    latest_ym_global = qual_yms[-1] if qual_yms else (max(r["ym"] for r in all_revs) if all_revs else "")

    q_map: Dict[str, List[dict]] = {}
    yq_cov: Dict[str, set] = {}
    for r in all_qs:
        d = dict(r)
        q_map.setdefault(d["stock_id"], []).append(d)
        if d["stock_id"] in nonfin_ids:
            yq_cov.setdefault(d["yq"], set()).add(d["stock_id"])
    qual_yqs = [yq for yq in sorted(yq_cov.keys()) if len(yq_cov[yq]) >= min_cov]
    latest_yq_global = qual_yqs[-1] if qual_yqs else (max(r["yq"] for r in all_qs) if all_qs else "")

    checkpoints = build_checkpoints(latest_ym_global, latest_yq_global)

    scored_stocks = []
    industry_buckets: Dict[str, List[dict]] = {}

    for comp in companies:
        sid = comp["stock_id"]
        is_fin = bool(comp["is_financial"])
        revs = rev_map.get(sid, {})
        qs = q_map.get(sid, [])

        if is_fin:
            scored_stocks.append({
                "stock_id": sid,
                "name": comp["name"],
                "market": comp["market"],
                "industry": comp["industry"],
                "is_financial": True,
                "is_construction": False,
                "is_ky": bool(comp["is_ky"]),
                "close_price": comp["close_price"],
                "price_date": comp["price_date"],
                "pe_ttm": comp["twse_pe"],
                "status": "EXCLUDED_FINANCIAL",
                "status_note": "原書 Ch.04 p.17 明定金融保險業財報結構特殊，不適用六大財務指標",
                "avg_score": None,
                "prev_score": None,
                "score_delta": None,
                "investable": False,
                "investable_strict": False,
            })
            continue

        # Evaluate across the 12 rolling checkpoints
        history = []
        for lbl, c_ym, c_yq in checkpoints:
            snap = evaluate_snapshot(sid, comp["industry"], revs, qs, c_ym, c_yq, exempt_codes, cfg)
            history.append({
                "label": lbl,
                "ym": c_ym,
                "yq": c_yq,
                "avg_score": snap["avg_score"],
                "has_zero_item": snap["has_zero_item"],
                "grades": {k: snap["items"][k]["grade"] for k in snap["items"]},
                "_full": snap,
            })

        curr_snap = history[-1]["_full"]
        prev_snap = history[-2]["_full"] if len(history) >= 2 else None
        # Also compute prior-quarter snapshot (latest_ym with previous quarter) for visibility
        prev_q_entry = next((h for h in reversed(history[:-1]) if h["yq"] < curr_snap["yq"]), None)

        curr_score = curr_snap["avg_score"]
        prev_score = prev_snap["avg_score"] if prev_snap else None
        prev_q_score = prev_q_entry["avg_score"] if prev_q_entry else None

        score_delta = round(curr_score - prev_score, 2) if (curr_score is not None and prev_score is not None) else None
        qoq_delta = round(curr_score - prev_q_score, 2) if (curr_score is not None and prev_q_score is not None) else None

        # Gate #3: 不能比上次評分退步 0.3（含）分以上 (check immediately preceding checkpoint)
        dropped_03 = bool(score_delta is not None and score_delta <= -0.2999)
        has_zero = curr_snap["has_zero_item"]
        is_complete = curr_snap["is_complete"]

        gate_score_30 = bool(is_complete and curr_score is not None and curr_score >= 3.00)
        gate_score_32 = bool(is_complete and curr_score is not None and curr_score >= 3.20)
        gate_no_zero = bool(is_complete and not has_zero)
        gate_no_drop = bool(is_complete and not dropped_03)

        investable = bool(gate_score_30 and gate_no_zero and gate_no_drop)
        investable_strict = bool(gate_score_32 and gate_no_zero and gate_no_drop)
        in_review_band = bool(curr_score is not None and 2.80 <= curr_score <= 3.20)

        # Compute TTM P/E from close_price / sum4(EPS) (fallback to twse_pe)
        eps_sum4 = curr_snap["items"]["eps"].get("sum4")
        px = comp["close_price"]
        pe_ttm = None
        if px is not None and eps_sum4 is not None and eps_sum4 > 0:
            pe_ttm = round(px / eps_sum4, 1)
        elif comp["twse_pe"] is not None:
            pe_ttm = round(comp["twse_pe"], 1)

        aux_warnings = evaluate_ch22_23_warnings(qs, cfg)
        valuation = evaluate_valuation(
            comp=comp,
            revs=revs,
            qs=qs,
            annual_rows=annual_val_map.get(sid, []),
            curr_snap=curr_snap,
            avg_score=curr_score,
            investable=investable,
            aux_warnings=aux_warnings,
            history_snaps=history,
            cp_prices=cp_price_map.get(sid, {}),
        )
        financial_health = evaluate_financial_health(comp, revs, qs, valuation, latest_ym_global)

        # Clean history (drop _full)
        clean_hist = [
            {
                "label": h["label"],
                "ym": h["ym"],
                "yq": h["yq"],
                "avg_score": h["avg_score"],
                "has_zero_item": h["has_zero_item"],
                "grades": h["grades"],
            }
            for h in history
        ]

        rec = {
            "stock_id": sid,
            "name": comp["name"],
            "market": comp["market"],
            "industry": comp["industry"],
            "is_financial": False,
            "is_construction": bool(comp["is_construction"]),
            "is_ky": bool(comp["is_ky"]),
            "close_price": px,
            "price_date": comp["price_date"],
            "pe_ttm": pe_ttm,
            "eps_ttm": eps_sum4,
            "status": "SCORED" if is_complete else "PARTIAL",
            "ym": curr_snap["ym"],
            "yq": curr_snap["yq"],
            "avg_score": curr_score,
            "prev_score": prev_score,
            "prev_q_score": prev_q_score,
            "score_delta": score_delta,
            "qoq_delta": qoq_delta,
            "active_indicators": curr_snap["active_indicators"],
            "gates": {
                "score_ge_30": gate_score_30,
                "score_ge_32": gate_score_32,
                "no_zero_item": gate_no_zero,
                "no_drop_03": gate_no_drop,
            },
            "investable": investable,
            "investable_strict": investable_strict,
            "in_review_band": in_review_band,
            "items": curr_snap["items"],
            "rev_periods_6": curr_snap["rev_periods_6"],
            "quarters_6": curr_snap["quarters_6"],
            "history": clean_hist,
            "aux_warnings": aux_warnings,
            "valuation": valuation,
            "financial_health": financial_health,
        }
        scored_stocks.append(rec)
        if is_complete and curr_score is not None:
            industry_buckets.setdefault(comp["industry"], []).append(rec)

    # Industry summary (Chapter 27 sub-industry analysis!)
    industry_summary = []
    for ind_name, members in industry_buckets.items():
        if not members:
            continue
        n = len(members)
        inv_cnt = sum(1 for m in members if m["investable"])
        avg_total = round(sum(m["avg_score"] for m in members) / n, 2)
        item_avgs = {}
        for ik in ("rev_yoy", "op_margin", "ni_yoy", "eps", "inv_turnover", "fcf"):
            vals = [m["items"][ik]["score"] for m in members if m["items"][ik]["score"] is not None]
            item_avgs[ik] = round(sum(vals) / len(vals), 2) if vals else None
        industry_summary.append({
            "industry": ind_name,
            "count": n,
            "investable_count": inv_cnt,
            "investable_pct": round(inv_cnt / n * 100.0, 1),
            "avg_score": avg_total,
            "item_avgs": item_avgs,
        })
    industry_summary.sort(key=lambda x: (-x["avg_score"], -x["investable_count"]))

    complete_nonfin = [s for s in scored_stocks if s["status"] == "SCORED"]
    investable_all = [s for s in complete_nonfin if s["investable"]]
    strict_all = [s for s in complete_nonfin if s["investable_strict"]]
    sweet_all = [s for s in complete_nonfin if (s.get("valuation") or {}).get("sweet_spot")]
    sweet_next_all = [
        s for s in complete_nonfin
        if ((s.get("valuation") or {}).get("next_horizon") or {}).get("sweet_spot")
    ]
    curr_est_year = int(checkpoints[-1][1][:4]) if checkpoints else int(latest_ym_global[:4])
    next_est_year = curr_est_year + 1

    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "rule_version": cfg.get("version", "3.0-geju-book"),
        "latest_ym": latest_ym_global,
        "latest_yq": latest_yq_global,
        "fetch_meta": meta_rows,
        "summary": {
            "total_companies": len(scored_stocks),
            "excluded_financials": sum(1 for s in scored_stocks if s["is_financial"]),
            "scored_complete": len(complete_nonfin),
            "partial_data": sum(1 for s in scored_stocks if s["status"] == "PARTIAL"),
            "investable_ge_30": len(investable_all),
            "investable_strict_ge_32": len(strict_all),
            "curr_est_year": curr_est_year,
            "next_est_year": next_est_year,
            "sweet_spot_count": len(sweet_all),
            "sweet_spot_next_count": len(sweet_next_all),
            "market_mean_score": round(sum(s["avg_score"] for s in complete_nonfin) / max(1, len(complete_nonfin)), 2),
        },
        "industries": industry_summary,
        "stocks": scored_stocks,
    }

    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)

    print(
        f"Scored {len(complete_nonfin)} complete non-financial companies "
        f"(investable >=3.0: {len(investable_all)}, strict >=3.2: {len(strict_all)}, "
        f"market mean: {payload['summary']['market_mean_score']}) -> {out_json}",
        flush=True,
    )
    return payload


if __name__ == "__main__":
    score_entire_market()
