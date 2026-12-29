"""
FastAPI local web server for 《格局：財務六大指標》台股基本面健診與 PK 平台.
Provides:
  - Instant search, single-stock health check, multi-stock PK comparison (Ch.27 group stats)
  - Full-market filterable explorer (1,872 scored non-financial companies)
  - Photo/screenshot OCR stock extraction (RapidOCR + OpenCC + price/date suppression)
  - Free-text batch ticker/name parsing
  - Serves responsive Vanilla HTML/CSS/JS web app from static/
"""

import json
import os
import re
import time
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ocr_extractor import StockPhotoExtractor, norm_tw_name

BASE_DIR = "/home/antigravity/tw-six-indicators"
DATA_PATH = os.path.join(BASE_DIR, "data", "scored_market.json")
STATIC_DIR = os.path.join(BASE_DIR, "static")

app = FastAPI(title="格局：財務六大指標｜台股基本面健診與 PK 平台", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory store
STATE: Dict[str, Any] = {
    "payload": None,
    "by_id": {},
    "industries_by_name": {},
    "extractor": None,
    "catalog": [],
}


def load_data() -> None:
    with open(DATA_PATH, encoding="utf-8") as f:
        payload = json.load(f)
    stocks = payload.get("stocks", [])
    by_id = {s["stock_id"]: s for s in stocks}
    ind_map = {x["industry"]: x for x in payload.get("industries", [])}
    catalog = [
        {
            "stock_id": s["stock_id"],
            "name": s["name"],
            "industry": s["industry"],
            "market": s["market"],
            "is_financial": s.get("is_financial", False),
        }
        for s in stocks
    ]
    STATE["payload"] = payload
    STATE["by_id"] = by_id
    STATE["industries_by_name"] = ind_map
    STATE["catalog"] = catalog
    STATE["extractor"] = StockPhotoExtractor(catalog)


load_data()


def get_val_view(s: Dict[str, Any], val_horizon: str = "curr") -> Dict[str, Any]:
    val = s.get("valuation") or {}
    hz_key = "next_horizon" if val_horizon == "next" else "curr_horizon"
    hd = val.get(hz_key) or {}
    if val_horizon == "next":
        return {
            "est_eps": hd.get("est_eps"),
            "est_year": hd.get("year"),
            "forward_pe": hd.get("forward_pe"),
            "band_pos_pct": hd.get("band_pos_pct"),
            "dist_l_pct": hd.get("dist_l_pct"),
            "dist_m_pct": hd.get("dist_m_pct"),
            "dist_h_pct": hd.get("dist_h_pct"),
            "upside_pct": hd.get("upside_pct"),
            "zone": hd.get("zone", "NA"),
            "zone_label": hd.get("zone_label", "—"),
            "confidence": hd.get("confidence", "NA"),
            "sweet_spot": bool(hd.get("sweet_spot", False)),
        }
    return {
        "est_eps": hd.get("est_eps"),
        "est_year": hd.get("year"),
        "forward_pe": hd.get("forward_pe"),
        "band_pos_pct": hd.get("band_pos_pct") if "band_pos_pct" in hd else val.get("band_pos_pct"),
        "dist_l_pct": hd.get("dist_l_pct") if "dist_l_pct" in hd else val.get("dist_l_pct"),
        "dist_m_pct": hd.get("dist_m_pct") if "dist_m_pct" in hd else val.get("dist_m_pct"),
        "dist_h_pct": hd.get("dist_h_pct") if "dist_h_pct" in hd else val.get("dist_h_pct"),
        "upside_pct": hd.get("upside_pct") if "upside_pct" in hd else val.get("upside_pct"),
        "zone": hd.get("zone", val.get("zone", "NA")),
        "zone_label": hd.get("zone_label", val.get("zone_label", "—")),
        "confidence": hd.get("confidence", val.get("confidence", "NA")),
        "sweet_spot": bool(hd.get("sweet_spot", val.get("sweet_spot", False))),
    }


def compact_stock(s: Dict[str, Any], val_horizon: str = "curr") -> Dict[str, Any]:
    items = s.get("items", {})
    vv = get_val_view(s, val_horizon)
    fh = s.get("financial_health") or {}
    return {
        "stock_id": s["stock_id"],
        "name": s["name"],
        "market": s["market"],
        "industry": s["industry"],
        "is_financial": s.get("is_financial", False),
        "is_construction": s.get("is_construction", False),
        "is_ky": s.get("is_ky", False),
        "status": s.get("status"),
        "close_price": s.get("close_price"),
        "pe_ttm": s.get("pe_ttm"),
        "eps_ttm": s.get("eps_ttm"),
        "est_eps": vv["est_eps"],
        "est_year": vv["est_year"],
        "forward_pe": vv["forward_pe"],
        "val_pos_pct": vv["band_pos_pct"],
        "val_dist_l_pct": vv["dist_l_pct"],
        "val_dist_m_pct": vv["dist_m_pct"],
        "val_dist_h_pct": vv["dist_h_pct"],
        "val_upside_pct": vv["upside_pct"],
        "val_zone": vv["zone"],
        "val_zone_label": vv["zone_label"],
        "val_conf": vv["confidence"],
        "val_sweet_spot": vv["sweet_spot"],
        "avg_score": s.get("avg_score"),
        "prev_score": s.get("prev_score"),
        "score_delta": s.get("score_delta"),
        "active_indicators": s.get("active_indicators"),
        "investable": s.get("investable", False),
        "investable_strict": s.get("investable_strict", False),
        "in_review_band": s.get("in_review_band", False),
        "gates": s.get("gates", {}),
        "grades": {k: items[k]["grade"] for k in items} if items else {},
        "scores": {k: items[k]["score"] for k in items} if items else {},
        "warning_count": len(s.get("aux_warnings", [])),
        "market_cap_yi": fh.get("market_cap_yi"),
        "avg_vol_20d_lots": fh.get("avg_vol_20d_lots"),
        "avg_turnover_20d_m": fh.get("avg_turnover_20d_m"),
        "listing_years": fh.get("listing_years"),
        "dilution_3y_pct": fh.get("dilution_3y_pct"),
        "ocf_to_ni_pct": fh.get("ocf_to_ni_pct"),
    }


def enrich_stock(s: Dict[str, Any]) -> Dict[str, Any]:
    res = dict(s)
    res["industry_benchmark"] = STATE["industries_by_name"].get(s["industry"])
    return res


@app.get("/api/health")
def api_health():
    p = STATE["payload"]
    return {
        "ok": True,
        "latest_ym": p["latest_ym"],
        "latest_yq": p["latest_yq"],
        "total_companies": p["summary"]["total_companies"],
        "scored_complete": p["summary"]["scored_complete"],
    }


@app.get("/api/meta")
def api_meta():
    p = STATE["payload"]
    return {
        "generated_at": p["generated_at"],
        "rule_version": p["rule_version"],
        "latest_ym": p["latest_ym"],
        "latest_yq": p["latest_yq"],
        "fetch_meta": p["fetch_meta"],
        "summary": p["summary"],
        "industries": p["industries"],
    }


@app.get("/api/search")
def api_search(q: str = Query("", max_length=40), limit: int = Query(15, ge=1, le=50)):
    q_raw = q.strip()
    if not q_raw:
        # Return popular/top investable stocks for quick pick
        defaults = ["2330", "2383", "2404", "3017", "3653", "2454", "2317", "3034"]
        out = [compact_stock(STATE["by_id"][sid]) for sid in defaults if sid in STATE["by_id"]]
        return {"results": out[:limit]}

    q_norm = norm_tw_name(q_raw)
    exact_id, prefix_id, name_hits = [], [], []
    for s in STATE["payload"]["stocks"]:
        sid = s["stock_id"]
        nm_norm = norm_tw_name(s["name"])
        if sid == q_raw:
            exact_id.append(s)
        elif sid.startswith(q_raw):
            prefix_id.append(s)
        elif q_norm in nm_norm:
            name_hits.append(s)

    combined = exact_id + prefix_id + name_hits
    return {"results": [compact_stock(x) for x in combined[:limit]]}


@app.get("/api/stock/{stock_id}")
def api_stock(stock_id: str):
    sid = stock_id.strip()
    s = STATE["by_id"].get(sid)
    if not s:
        raise HTTPException(status_code=404, detail=f"找不到股票代號 {sid}")
    return enrich_stock(s)


class CompareRequest(BaseModel):
    stock_ids: List[str]


@app.post("/api/compare")
def api_compare(req: CompareRequest):
    seen = set()
    ordered_ids = []
    for raw in req.stock_ids:
        sid = str(raw).strip()
        if sid and sid not in seen and sid in STATE["by_id"]:
            seen.add(sid)
            ordered_ids.append(sid)

    records = [enrich_stock(STATE["by_id"][sid]) for sid in ordered_ids]

    # Sort: investable scored first, then avg_score desc, then score_delta desc, then partial, then financial
    def sort_key(r):
        if r.get("status") == "SCORED" and r.get("avg_score") is not None:
            return (0, -(1 if r.get("investable") else 0), -r["avg_score"], -(r.get("score_delta") or 0), r["stock_id"])
        if r.get("status") == "PARTIAL" and r.get("avg_score") is not None:
            return (1, 0, -r["avg_score"], 0, r["stock_id"])
        return (2, 0, 0, 0, r["stock_id"])

    records.sort(key=sort_key)

    scored = [r for r in records if r.get("status") == "SCORED" and r.get("avg_score") is not None]
    group_avg = round(sum(r["avg_score"] for r in scored) / len(scored), 2) if scored else None
    item_keys = ["rev_yoy", "op_margin", "ni_yoy", "eps", "inv_turnover", "fcf"]
    group_item_avgs = {}
    best_by_item = {}
    for ik in item_keys:
        vals = [r["items"][ik]["score"] for r in scored if r["items"][ik]["score"] is not None]
        group_item_avgs[ik] = round(sum(vals) / len(vals), 2) if vals else None
        best_by_item[ik] = max(vals) if vals else None

    return {
        "count": len(records),
        "scored_count": len(scored),
        "investable_count": sum(1 for r in scored if r.get("investable")),
        "group_avg_score": group_avg,
        "group_item_avgs": group_item_avgs,
        "best_by_item": best_by_item,
        "records": records,
    }


class TextParseRequest(BaseModel):
    text: str


@app.post("/api/parse-text")
def api_parse_text(req: TextParseRequest):
    raw_text = req.text or ""
    tokens = [t.strip() for t in re.split(r"[,，、;\s\n\r/|]+", raw_text) if t.strip()]
    ext: StockPhotoExtractor = STATE["extractor"]
    matched = []
    seen = set()
    unmatched = []

    for tok in tokens:
        if re.fullmatch(r"[1-9]\d{3}", tok) and tok in STATE["by_id"]:
            if tok not in seen:
                seen.add(tok)
                st = STATE["by_id"][tok]
                matched.append({"stock_id": tok, "name": st["name"], "industry": st["industry"], "matched_by": "code"})
            continue
        tn = norm_tw_name(tok)
        sid = ext.name_to_id.get(tn)
        if not sid:
            # try substring hit if >= 2 chars
            for nm in ext.sorted_names:
                if len(nm) >= 2 and nm == tn:
                    sid = ext.name_to_id[nm]
                    break
        if sid and sid not in seen:
            seen.add(sid)
            st = STATE["by_id"][sid]
            matched.append({"stock_id": sid, "name": st["name"], "industry": st["industry"], "matched_by": "name"})
        elif not sid:
            unmatched.append(tok)

    return {"count": len(matched), "matched": matched, "unmatched": unmatched}


@app.post("/api/extract-stocks")
async def api_extract_stocks(file: UploadFile = File(...)):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="上傳檔案為空")
    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="圖片超過 15MB 上限，請縮小後再上傳")
    t0 = time.time()
    try:
        res = STATE["extractor"].extract_from_image_bytes(content)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"圖片辨識失敗：{e}")
    res["duration_ms"] = int((time.time() - t0) * 1000)
    res["filename"] = file.filename
    # Attach quick score preview to each matched stock
    for m in res["matched"]:
        st = STATE["by_id"].get(m["stock_id"])
        if st:
            m["avg_score"] = st.get("avg_score")
            m["investable"] = st.get("investable", False)
            m["is_financial"] = st.get("is_financial", False)
            m["status"] = st.get("status")
    return res


@app.get("/api/market")
def api_market(
    q: str = Query("", max_length=40),
    industry: str = Query(""),
    min_score: Optional[float] = Query(None),
    min_upside: Optional[float] = Query(None),
    max_upside: Optional[float] = Query(None),
    min_mcap: Optional[float] = Query(None),
    min_vol20: Optional[float] = Query(None),
    val_band: str = Query(""),
    val_horizon: str = Query("curr"),
    investable_only: bool = Query(False),
    strict_only: bool = Query(False),
    sweet_spot_only: bool = Query(False),
    exclude_construction: bool = Query(False),
    exclude_ky: bool = Query(False),
    exclude_exempt: bool = Query(False),
    no_3y_dilution: bool = Query(False),
    exclude_new_ipo: bool = Query(False),
    include_partial: bool = Query(False),
    sort: str = Query("avg_score"),
    order: str = Query("desc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=10, le=500),
):
    rows = []
    q_raw = q.strip()
    q_norm = norm_tw_name(q_raw)
    vb = val_band.strip().lower()
    hz_mode = "next" if val_horizon.strip().lower() == "next" else "curr"

    for s in STATE["payload"]["stocks"]:
        if s.get("is_financial"):
            continue
        if not include_partial and s.get("status") != "SCORED":
            continue
        if industry and s.get("industry") != industry:
            continue
        if investable_only and not s.get("investable"):
            continue
        if strict_only and not s.get("investable_strict"):
            continue
        vv = get_val_view(s, hz_mode)
        if sweet_spot_only and not vv["sweet_spot"]:
            continue
        if vb:
            vz = vv["zone"]
            if vb == "below_l" and vz != "BELOW_L":
                continue
            elif vb == "l_to_mid" and vz != "L_TO_MID":
                continue
            elif vb == "below_mid" and vz not in ("BELOW_L", "L_TO_MID"):
                continue
            elif vb == "mid_to_h" and vz != "MID_TO_H":
                continue
            elif vb == "above_high" and vz != "RERATING_OR_HOT":
                continue
            elif vb == "extreme_low" and vz != "EXTREME_LOW":
                continue
        if min_upside is not None:
            up_v = vv["upside_pct"]
            if up_v is None or up_v < min_upside:
                continue
        if max_upside is not None:
            up_v = vv["upside_pct"]
            if up_v is None or up_v > max_upside:
                continue
        fh = s.get("financial_health") or {}
        if min_mcap is not None:
            mc_v = fh.get("market_cap_yi")
            if mc_v is None or mc_v < min_mcap:
                continue
        if min_vol20 is not None:
            vv20 = fh.get("avg_vol_20d_lots")
            if vv20 is None or vv20 < min_vol20:
                continue
        if no_3y_dilution:
            d3_v = fh.get("dilution_3y_pct")
            if d3_v is None or d3_v > 0.5:
                continue
        if exclude_new_ipo:
            ly_v = fh.get("listing_years")
            if ly_v is not None and ly_v < 2.0:
                continue
        if exclude_construction and s.get("is_construction"):
            continue
        if exclude_ky and s.get("is_ky"):
            continue
        if exclude_exempt and s.get("active_indicators") == 5:
            continue
        if min_score is not None and (s.get("avg_score") is None or s["avg_score"] < min_score):
            continue
        if q_raw:
            if not (s["stock_id"].startswith(q_raw) or q_norm in norm_tw_name(s["name"])):
                continue
        rows.append(s)

    reverse = (order.lower() != "asc")

    def present(v):
        return (v is not None) if reverse else (v is None)

    def sort_key(s):
        if sort == "avg_score":
            v = s.get("avg_score")
            return (present(v), v if v is not None else -999, s.get("score_delta") or -999, s["stock_id"])
        if sort == "score_delta":
            v = s.get("score_delta")
            return (present(v), v if v is not None else -999, s.get("avg_score") or -999, s["stock_id"])
        if sort == "pe_ttm":
            v = s.get("pe_ttm")
            return (present(v), v if v is not None else (999999 if not reverse else -1), s["stock_id"])
        if sort == "forward_pe":
            v = get_val_view(s, hz_mode)["forward_pe"]
            return (present(v), v if v is not None else (999999 if not reverse else -1), s["stock_id"])
        if sort == "val_dist_l_pct":
            v = get_val_view(s, hz_mode)["dist_l_pct"]
            return (present(v), v if v is not None else (999999 if not reverse else -999999), s["stock_id"])
        if sort == "val_dist_h_pct":
            v = get_val_view(s, hz_mode)["dist_h_pct"]
            return (present(v), v if v is not None else (999999 if not reverse else -999999), s["stock_id"])
        if sort == "val_pos_pct":
            v = get_val_view(s, hz_mode)["band_pos_pct"]
            return (present(v), v if v is not None else (999999 if not reverse else -999999), s["stock_id"])
        if sort == "val_upside_pct":
            v = get_val_view(s, hz_mode)["upside_pct"]
            return (present(v), v if v is not None else (999999 if not reverse else -999999), s["stock_id"])
        if sort == "market_cap_yi":
            v = (s.get("financial_health") or {}).get("market_cap_yi")
            return (present(v), v if v is not None else -1, s["stock_id"])
        if sort == "avg_vol_20d_lots":
            v = (s.get("financial_health") or {}).get("avg_vol_20d_lots")
            return (present(v), v if v is not None else -1, s["stock_id"])
        if sort == "close_price":
            v = s.get("close_price")
            return (present(v), v if v is not None else -1, s["stock_id"])
        if sort == "eps_ttm":
            v = s.get("eps_ttm")
            return (present(v), v if v is not None else -999, s["stock_id"])
        if sort == "stock_id":
            return s["stock_id"]
        if sort in ("rev_yoy", "op_margin", "ni_yoy", "eps", "inv_turnover", "fcf"):
            sc = s.get("items", {}).get(sort, {}).get("score")
            return (present(sc), sc if sc is not None else -1, s.get("avg_score") or -1, s["stock_id"])
        v = s.get("avg_score")
        return (present(v), v if v is not None else -999, s["stock_id"])

    rows.sort(key=sort_key, reverse=reverse)
    total = len(rows)
    start = (page - 1) * page_size
    page_rows = [compact_stock(x, hz_mode) for x in rows[start : start + page_size]]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "val_horizon": hz_mode,
        "results": page_rows,
    }


@app.post("/api/reload")
def api_reload():
    load_data()
    return {"ok": True, "summary": STATE["payload"]["summary"]}


# Static assets & SPA index
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def serve_index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8088, reload=False)
