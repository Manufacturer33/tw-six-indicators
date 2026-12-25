"""
Photo / Screenshot -> Taiwan Stock List Extractor.
Designed for broker app watchlists (dark/light mode), photographed screens/books/newspapers,
and handwritten/printed stock tables.
Uses RapidOCR (PaddleOCR v4 ONNX) + OpenCC (Simplified -> Taiwan Traditional) +
TWSE/TPEx domain-constrained dictionary & spatial row-price suppression.
"""

import io
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from opencc import OpenCC
from PIL import Image, ImageOps
from rapidocr_onnxruntime import RapidOCR

_OCR_ENGINE: Optional[RapidOCR] = None
_CC_S2TW = OpenCC("s2tw")


def get_ocr_engine() -> RapidOCR:
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def norm_tw_name(s: str) -> str:
    """Normalize Chinese stock names across Simplified/Traditional & variant characters."""
    if not s:
        return ""
    t = _CC_S2TW.convert(s)
    t = (
        t.replace("臺", "台")
        .replace("－", "-")
        .replace("—", "-")
        .replace("–", "-")
        .replace("＊", "*")
        .replace(" ", "")
        .replace("\u3000", "")
        .upper()
    )
    return t


class StockPhotoExtractor:
    def __init__(self, stocks_catalog: List[Dict[str, Any]]):
        """
        stocks_catalog: list of dicts with at least {'stock_id': '2330', 'name': '台積電', 'industry': ...}
        """
        self.by_id: Dict[str, Dict[str, Any]] = {}
        self.name_to_id: Dict[str, str] = {}
        self.prefix3_to_id: Dict[str, Optional[str]] = {}

        for st in stocks_catalog:
            sid = str(st["stock_id"]).strip()
            nm = str(st["name"]).strip()
            self.by_id[sid] = st
            nn = norm_tw_name(nm)
            if len(nn) >= 2:
                self.name_to_id[nn] = sid
            # Also register base name without '-KY' or '*' (e.g. '臻鼎-KY' -> '臻鼎', '世芯-KY' -> '世芯')
            base_nn = re.sub(r"[\*\-]?KY$", "", nn)
            if len(base_nn) >= 2 and base_nn not in self.name_to_id:
                self.name_to_id[base_nn] = sid
            # Register unique 3-char prefix for 4+ char company names (e.g. '昇陽半導體' -> '昇陽半', '達興材料' -> '達興材')
            if len(base_nn) >= 4:
                p3 = base_nn[:3]
                if p3 in self.prefix3_to_id and self.prefix3_to_id[p3] != sid:
                    self.prefix3_to_id[p3] = None  # ambiguous prefix, disable
                else:
                    self.prefix3_to_id[p3] = sid

        for p3, sid in self.prefix3_to_id.items():
            if sid and p3 not in self.name_to_id:
                self.name_to_id[p3] = sid

        # Sort names longest-first so '昇陽半導體' matches before '昇陽'
        self.sorted_names = sorted(self.name_to_id.keys(), key=len, reverse=True)

    def extract_from_image_bytes(self, img_bytes: bytes) -> Dict[str, Any]:
        with Image.open(io.BytesIO(img_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            w, h = im.size
            max_side = max(w, h)
            if max_side > 2000:
                scale = 2000.0 / max_side
                im = im.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
            arr = np.array(im)

        ocr = get_ocr_engine()
        res, _ = ocr(arr)
        if not res:
            return {"matched": [], "ocr_lines": [], "count": 0}

        # Parse OCR boxes with geometry
        ocr_items = []
        for box, raw_txt, conf in res:
            ys = [pt[1] for pt in box]
            xs = [pt[0] for pt in box]
            y_mid = (min(ys) + max(ys)) / 2.0
            x_min, x_max = min(xs), max(xs)
            x_mid = (x_min + x_max) / 2.0
            b_h = max(12.0, max(ys) - min(ys))
            b_w = max(12.0, x_max - x_min)
            norm_txt = norm_tw_name(str(raw_txt))
            ocr_items.append({
                "raw": str(raw_txt).strip(),
                "norm": norm_txt,
                "conf": float(conf),
                "y_mid": y_mid,
                "x_left": x_min,
                "x_right": x_max,
                "x_mid": x_mid,
                "w": b_w,
                "h": b_h,
            })

        # Sort top-to-bottom, left-to-right (reading order)
        ocr_items.sort(key=lambda it: (round(it["y_mid"] / 24.0), it["x_left"]))

        # Detect non-ticker numeric table column headers (e.g. 成交價, 漲跌幅, 成交量, 收盤價, 本益比)
        NON_TICKER_COL_KWS = (
            "成交價", "收盤價", "收盤", "股價", "現價", "市價", "開盤", "最高", "最低",
            "買價", "賣價", "參考價", "昨收", "均價", "漲跌", "幅度", "成交量", "總量",
            "單量", "張數", "股數", "成交額", "金額", "市值", "本益比", "殖利率", "淨值",
            "EPS", "PE", "PB", "損益", "成本", "報酬",
        )
        PRICE_HEADER_EXCLUDES = ("代號", "代碼", "股名", "名稱", "股票")
        suppressed_col_ranges: List[Tuple[float, float, float]] = []  # (x_low, x_high, header_y)
        for it in ocr_items:
            nt = it["norm"]
            if any(ex in nt for ex in PRICE_HEADER_EXCLUDES):
                continue
            if any(kw in nt for kw in NON_TICKER_COL_KWS):
                pad = max(36.0, it["w"] * 0.45)
                suppressed_col_ranges.append((it["x_left"] - pad, it["x_right"] + pad, it["y_mid"]))

        # Also detect vertical x-clusters of pure decimals/percentages/comma-volumes (works even if screenshot has NO header!)
        numeric_noise_xs: List[Tuple[float, float]] = []
        for it in ocr_items:
            rt = it["raw"]
            if re.fullmatch(r"[+\-]?\d[\d,]*\.\d+%?|[+\-]?\d+(?:\.\d+)?%|\d{1,3}(?:,\d{3})+", rt):
                numeric_noise_xs.append((it["x_mid"], max(38.0, it["w"] * 0.6)))

        def is_inside_numeric_column(it: Dict[str, Any]) -> bool:
            # Pure numeric cell inside a labeled price/volume/change column below the header
            for xl, xh, hy in suppressed_col_ranges:
                if it["y_mid"] > hy + 8 and xl <= it["x_mid"] <= xh:
                    return True
            # Or pure numeric cell vertically aligned with >= 2 decimal/pct/comma-volume values
            aligned_noise = sum(1 for (nx, nw) in numeric_noise_xs if abs(it["x_mid"] - nx) <= nw)
            if aligned_noise >= 2:
                return True
            return False

        matched_ids: List[str] = []
        match_meta: Dict[str, Dict[str, Any]] = {}
        name_matched_rows: List[Tuple[float, float, str]] = []  # (y_mid, row_h, sid)
        row_order: Dict[str, float] = {}

        # Pass 1: High-precision Chinese stock name matching
        for it in ocr_items:
            line_norm = it["norm"]
            if not line_norm:
                continue
            consumed = [False] * len(line_norm)
            for nm in self.sorted_names:
                start = 0
                while True:
                    idx = line_norm.find(nm, start)
                    if idx == -1:
                        break
                    end = idx + len(nm)
                    if not any(consumed[idx:end]):
                        sid = self.name_to_id[nm]
                        for k in range(idx, end):
                            consumed[k] = True
                        if sid not in match_meta:
                            matched_ids.append(sid)
                            row_order[sid] = it["y_mid"]
                            match_meta[sid] = {
                                "stock_id": sid,
                                "name": self.by_id[sid]["name"],
                                "industry": self.by_id[sid].get("industry", ""),
                                "matched_by": "name",
                                "matched_text": it["raw"],
                                "confidence": round(min(0.99, it["conf"]), 2),
                            }
                        name_matched_rows.append((it["y_mid"], it["h"], sid))
                    start = idx + 1

        # Pass 2: 4-digit stock ticker matching (with date/decimal/column-header/price-column suppression!)
        for it in ocr_items:
            raw = _CC_S2TW.convert(it["raw"])
            cleaned = re.sub(r"20[12]\d\s*[/.\-年Q季]\s*\d{0,2}", " ", raw)
            cleaned = re.sub(r"\b11[0-9]\s*[/年Q季]", " ", cleaned)
            cleaned = re.sub(r"\d{1,2}:\d{2}(?::\d{2})?", " ", cleaned)
            cleaned = re.sub(r"[+\-]?\d[\d,]*\.\d+%?", " ", cleaned)
            cleaned = re.sub(r"\d+%", " ", cleaned)
            cleaned = re.sub(r"\d[\d,]*\s*[張股元億萬仟千百]", " ", cleaned)
            cleaned = re.sub(r"\b\d{1,3}(?:,\d{3})+\b", " ", cleaned)

            # Check if this whole box is a standalone pure-number inside a price/volume/change column
            is_standalone_num = bool(re.fullmatch(r"\s*[1-9]\d{3}\s*", cleaned))
            if is_standalone_num and is_inside_numeric_column(it):
                continue

            for m in re.finditer(r"(?<![\d.,+\-])([1-9]\d{3})(?![\d.,%])", cleaned):
                cand = m.group(1)
                if cand not in self.by_id:
                    continue
                if cand in match_meta:
                    if match_meta[cand]["matched_by"] == "name":
                        match_meta[cand]["matched_by"] = "name+code"
                    continue

                # Same-row other stock guard (when broker table has single-line integer price next to name)
                same_row_other_stocks = [
                    sid for (ry, rh, sid) in name_matched_rows
                    if abs(it["y_mid"] - ry) <= max(rh, it["h"]) * 0.85 and sid != cand
                ]
                if same_row_other_stocks:
                    continue

                matched_ids.append(cand)
                row_order[cand] = it["y_mid"]
                match_meta[cand] = {
                    "stock_id": cand,
                    "name": self.by_id[cand]["name"],
                    "industry": self.by_id[cand].get("industry", ""),
                    "matched_by": "code",
                    "matched_text": it["raw"],
                    "confidence": round(min(0.95, it["conf"]), 2),
                }

        matched_ids.sort(key=lambda sid: row_order.get(sid, 0.0))
        return {
            "count": len(matched_ids),
            "matched": [match_meta[sid] for sid in matched_ids],
            "ocr_lines": [it["raw"] for it in ocr_items[:80]],
        }
