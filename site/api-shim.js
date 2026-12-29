/*
 * api-shim.js — GitHub Pages 純靜態版後端替身
 * 攔截前端對 /api/* 的 fetch，改由瀏覽器載入 data/scored_market.json 後在本機計算，
 * 回傳格式與 src/server.py（FastAPI）完全一致，因此 app.js 不需修改。
 * 拍照辨識改用 Tesseract.js（chi_tra+eng，於瀏覽器本機執行，圖片不會上傳）。
 */
(function () {
  "use strict";

  const DATA_URL = "data/scored_market.json";
  const ITEM_KEYS = ["rev_yoy", "op_margin", "ni_yoy", "eps", "inv_turnover", "fcf"];
  const nativeFetch = window.fetch.bind(window);

  let loadPromise = null;
  const STATE = { payload: null, byId: {}, indByName: {}, extractor: null };

  function normTwName(s) {
    if (!s) return "";
    return String(s)
      .replace(/臺/g, "台")
      .replace(/[－—–]/g, "-")
      .replace(/＊/g, "*")
      .replace(/[ \u3000]/g, "")
      .toUpperCase();
  }

  function buildExtractor(stocks) {
    const byId = {};
    const nameToId = {};
    const prefix3 = {};
    for (const st of stocks) {
      const sid = String(st.stock_id).trim();
      byId[sid] = st;
      const nn = normTwName(st.name);
      if (nn.length >= 2) nameToId[nn] = sid;
      const base = nn.replace(/[*\-]?KY$/, "");
      if (base.length >= 2 && !(base in nameToId)) nameToId[base] = sid;
      if (base.length >= 4) {
        const p3 = base.slice(0, 3);
        if (p3 in prefix3 && prefix3[p3] !== sid) prefix3[p3] = null;
        else prefix3[p3] = sid;
      }
    }
    for (const [p3, sid] of Object.entries(prefix3)) {
      if (sid && !(p3 in nameToId)) nameToId[p3] = sid;
    }
    const sortedNames = Object.keys(nameToId).sort((a, b) => b.length - a.length);
    return { byId, nameToId, sortedNames };
  }

  function ensureData() {
    if (!loadPromise) {
      loadPromise = nativeFetch(DATA_URL, { cache: "no-cache" })
        .then((r) => {
          if (!r.ok) throw new Error("無法載入評分資料 (" + r.status + ")");
          return r.json();
        })
        .then((payload) => {
          STATE.payload = payload;
          STATE.byId = {};
          for (const s of payload.stocks || []) STATE.byId[s.stock_id] = s;
          STATE.indByName = {};
          for (const x of payload.industries || []) STATE.indByName[x.industry] = x;
          STATE.extractor = buildExtractor(payload.stocks || []);
        })
        .catch((e) => {
          loadPromise = null;
          throw e;
        });
    }
    return loadPromise;
  }

  function getValView(s, valHorizon = "curr") {
    const val = s.valuation || {};
    const hzKey = valHorizon === "next" ? "next_horizon" : "curr_horizon";
    const hd = val[hzKey] || {};
    if (valHorizon === "next") {
      return {
        est_eps: hd.est_eps ?? null,
        est_year: hd.year ?? null,
        forward_pe: hd.forward_pe ?? null,
        band_pos_pct: hd.band_pos_pct ?? null,
        dist_l_pct: hd.dist_l_pct ?? null,
        dist_m_pct: hd.dist_m_pct ?? null,
        dist_h_pct: hd.dist_h_pct ?? null,
        upside_pct: hd.upside_pct ?? null,
        zone: hd.zone || "NA",
        zone_label: hd.zone_label || "—",
        confidence: hd.confidence || "NA",
        sweet_spot: !!hd.sweet_spot,
      };
    }
    return {
      est_eps: hd.est_eps ?? null,
      est_year: hd.year ?? null,
      forward_pe: hd.forward_pe ?? null,
      band_pos_pct: ("band_pos_pct" in hd ? hd.band_pos_pct : val.band_pos_pct) ?? null,
      dist_l_pct: ("dist_l_pct" in hd ? hd.dist_l_pct : val.dist_l_pct) ?? null,
      dist_m_pct: ("dist_m_pct" in hd ? hd.dist_m_pct : val.dist_m_pct) ?? null,
      dist_h_pct: ("dist_h_pct" in hd ? hd.dist_h_pct : val.dist_h_pct) ?? null,
      upside_pct: ("upside_pct" in hd ? hd.upside_pct : val.upside_pct) ?? null,
      zone: hd.zone || val.zone || "NA",
      zone_label: hd.zone_label || val.zone_label || "—",
      confidence: hd.confidence || val.confidence || "NA",
      sweet_spot: !!("sweet_spot" in hd ? hd.sweet_spot : val.sweet_spot),
    };
  }

  function compactStock(s, valHorizon = "curr") {
    const items = s.items || {};
    const vv = getValView(s, valHorizon);
    const fh = s.financial_health || {};
    const grades = {};
    const scores = {};
    for (const k of Object.keys(items)) {
      grades[k] = items[k].grade;
      scores[k] = items[k].score;
    }
    return {
      stock_id: s.stock_id,
      name: s.name,
      market: s.market,
      industry: s.industry,
      is_financial: !!s.is_financial,
      is_construction: !!s.is_construction,
      is_ky: !!s.is_ky,
      status: s.status ?? null,
      close_price: s.close_price ?? null,
      pe_ttm: s.pe_ttm ?? null,
      eps_ttm: s.eps_ttm ?? null,
      est_eps: vv.est_eps,
      est_year: vv.est_year,
      forward_pe: vv.forward_pe,
      val_pos_pct: vv.band_pos_pct,
      val_dist_l_pct: vv.dist_l_pct,
      val_dist_m_pct: vv.dist_m_pct,
      val_dist_h_pct: vv.dist_h_pct,
      val_upside_pct: vv.upside_pct,
      val_zone: vv.zone,
      val_zone_label: vv.zone_label,
      val_conf: vv.confidence,
      val_sweet_spot: vv.sweet_spot,
      avg_score: s.avg_score ?? null,
      prev_score: s.prev_score ?? null,
      score_delta: s.score_delta ?? null,
      active_indicators: s.active_indicators ?? null,
      investable: !!s.investable,
      investable_strict: !!s.investable_strict,
      in_review_band: !!s.in_review_band,
      gates: s.gates || {},
      grades,
      scores,
      warning_count: (s.aux_warnings || []).length,
      market_cap_yi: fh.market_cap_yi ?? null,
      avg_vol_20d_lots: fh.avg_vol_20d_lots ?? null,
      avg_turnover_20d_m: fh.avg_turnover_20d_m ?? null,
      listing_years: fh.listing_years ?? null,
      dilution_3y_pct: fh.dilution_3y_pct ?? null,
      ocf_to_ni_pct: fh.ocf_to_ni_pct ?? null,
    };
  }

  function enrich(s) {
    return Object.assign({}, s, { industry_benchmark: STATE.indByName[s.industry] || null });
  }

  // Python-style tuple comparison (bool < number; strings lexicographic)
  function cmpTuple(a, b) {
    const A = Array.isArray(a) ? a : [a];
    const B = Array.isArray(b) ? b : [b];
    for (let i = 0; i < Math.min(A.length, B.length); i++) {
      let x = A[i], y = B[i];
      if (typeof x === "boolean") x = x ? 1 : 0;
      if (typeof y === "boolean") y = y ? 1 : 0;
      if (x < y) return -1;
      if (x > y) return 1;
    }
    return A.length - B.length;
  }

  const truthy = (v) => v === "true" || v === "1" || v === "True";
  const orNum = (v, d) => (v === null || v === undefined || v === 0 ? d : v); // mimics Python `x or d`

  // ---------- endpoints ----------
  function apiMeta() {
    const p = STATE.payload;
    return {
      generated_at: p.generated_at,
      rule_version: p.rule_version,
      latest_ym: p.latest_ym,
      latest_yq: p.latest_yq,
      fetch_meta: p.fetch_meta,
      summary: p.summary,
      industries: p.industries,
    };
  }

  function apiSearch(params) {
    const q = (params.get("q") || "").trim();
    const limit = Math.min(50, Math.max(1, parseInt(params.get("limit") || "15", 10)));
    if (!q) {
      const defaults = ["2330", "2383", "2404", "3017", "3653", "2454", "2317", "3034"];
      return { results: defaults.filter((d) => STATE.byId[d]).map((d) => compactStock(STATE.byId[d])).slice(0, limit) };
    }
    const qn = normTwName(q);
    const exact = [], prefix = [], names = [];
    for (const s of STATE.payload.stocks) {
      if (s.stock_id === q) exact.push(s);
      else if (s.stock_id.startsWith(q)) prefix.push(s);
      else if (normTwName(s.name).includes(qn)) names.push(s);
    }
    return { results: exact.concat(prefix, names).slice(0, limit).map(compactStock) };
  }

  function apiStock(sid) {
    const s = STATE.byId[sid.trim()];
    if (!s) return [404, { detail: "找不到股票代號 " + sid }];
    return [200, enrich(s)];
  }

  function apiCompare(body) {
    const seen = new Set();
    const ids = [];
    for (const raw of body.stock_ids || []) {
      const sid = String(raw).trim();
      if (sid && !seen.has(sid) && STATE.byId[sid]) {
        seen.add(sid);
        ids.push(sid);
      }
    }
    const records = ids.map((sid) => enrich(STATE.byId[sid]));
    const key = (r) => {
      if (r.status === "SCORED" && r.avg_score != null)
        return [0, -(r.investable ? 1 : 0), -r.avg_score, -(r.score_delta || 0), r.stock_id];
      if (r.status === "PARTIAL" && r.avg_score != null) return [1, 0, -r.avg_score, 0, r.stock_id];
      return [2, 0, 0, 0, r.stock_id];
    };
    records.sort((a, b) => cmpTuple(key(a), key(b)));
    const scored = records.filter((r) => r.status === "SCORED" && r.avg_score != null);
    const round2 = (v) => Math.round(v * 100) / 100;
    const groupAvg = scored.length ? round2(scored.reduce((t, r) => t + r.avg_score, 0) / scored.length) : null;
    const gia = {}, best = {};
    for (const ik of ITEM_KEYS) {
      const vals = scored.map((r) => r.items[ik].score).filter((v) => v != null);
      gia[ik] = vals.length ? round2(vals.reduce((t, v) => t + v, 0) / vals.length) : null;
      best[ik] = vals.length ? Math.max(...vals) : null;
    }
    return {
      count: records.length,
      scored_count: scored.length,
      investable_count: scored.filter((r) => r.investable).length,
      group_avg_score: groupAvg,
      group_item_avgs: gia,
      best_by_item: best,
      records,
    };
  }

  function apiParseText(body) {
    const tokens = String(body.text || "").split(/[,，、;\s\n\r/|]+/).map((t) => t.trim()).filter(Boolean);
    const ext = STATE.extractor;
    const matched = [], unmatched = [];
    const seen = new Set();
    for (const tok of tokens) {
      if (/^[1-9]\d{3}$/.test(tok) && STATE.byId[tok]) {
        if (!seen.has(tok)) {
          seen.add(tok);
          const st = STATE.byId[tok];
          matched.push({ stock_id: tok, name: st.name, industry: st.industry, matched_by: "code" });
        }
        continue;
      }
      const sid = ext.nameToId[normTwName(tok)];
      if (sid && !seen.has(sid)) {
        seen.add(sid);
        const st = STATE.byId[sid];
        matched.push({ stock_id: sid, name: st.name, industry: st.industry, matched_by: "name" });
      } else if (!sid) {
        unmatched.push(tok);
      }
    }
    return { count: matched.length, matched, unmatched };
  }

  function apiMarket(p) {
    const q = (p.get("q") || "").trim();
    const qn = normTwName(q);
    const industry = p.get("industry") || "";
    const minScoreRaw = p.get("min_score");
    const minScore = minScoreRaw === null || minScoreRaw === "" ? null : parseFloat(minScoreRaw);
    const minUpsideRaw = p.get("min_upside");
    const minUpside = minUpsideRaw === null || minUpsideRaw === "" ? null : parseFloat(minUpsideRaw);
    const maxUpsideRaw = p.get("max_upside");
    const maxUpside = maxUpsideRaw === null || maxUpsideRaw === "" ? null : parseFloat(maxUpsideRaw);
    const minMcapRaw = p.get("min_mcap");
    const minMcap = minMcapRaw === null || minMcapRaw === "" ? null : parseFloat(minMcapRaw);
    const minVol20Raw = p.get("min_vol20");
    const minVol20 = minVol20Raw === null || minVol20Raw === "" ? null : parseFloat(minVol20Raw);
    const valBand = (p.get("val_band") || "").trim().toLowerCase();
    const hzMode = (p.get("val_horizon") || "").trim().toLowerCase() === "next" ? "next" : "curr";
    const f = {
      investable_only: truthy(p.get("investable_only")),
      strict_only: truthy(p.get("strict_only")),
      sweet_spot_only: truthy(p.get("sweet_spot_only")),
      exclude_construction: truthy(p.get("exclude_construction")),
      exclude_ky: truthy(p.get("exclude_ky")),
      exclude_exempt: truthy(p.get("exclude_exempt")),
      no_3y_dilution: truthy(p.get("no_3y_dilution")),
      exclude_new_ipo: truthy(p.get("exclude_new_ipo")),
      include_partial: truthy(p.get("include_partial")),
    };
    const sort = p.get("sort") || "avg_score";
    const reverse = (p.get("order") || "desc").toLowerCase() !== "asc";
    const page = Math.max(1, parseInt(p.get("page") || "1", 10));
    const pageSize = Math.min(5000, Math.max(10, parseInt(p.get("page_size") || "50", 10)));

    const rows = [];
    for (const s of STATE.payload.stocks) {
      if (s.is_financial) continue;
      if (!f.include_partial && s.status !== "SCORED") continue;
      if (industry && s.industry !== industry) continue;
      if (f.investable_only && !s.investable) continue;
      if (f.strict_only && !s.investable_strict) continue;
      const vv = getValView(s, hzMode);
      if (f.sweet_spot_only && !vv.sweet_spot) continue;
      if (valBand) {
        const vz = vv.zone;
        if (valBand === "below_l" && vz !== "BELOW_L") continue;
        else if (valBand === "l_to_mid" && vz !== "L_TO_MID") continue;
        else if (valBand === "below_mid" && vz !== "BELOW_L" && vz !== "L_TO_MID") continue;
        else if (valBand === "mid_to_h" && vz !== "MID_TO_H") continue;
        else if (valBand === "above_high" && vz !== "RERATING_OR_HOT") continue;
        else if (valBand === "extreme_low" && vz !== "EXTREME_LOW") continue;
      }
      if (minUpside !== null && !Number.isNaN(minUpside)) {
        const upV = vv.upside_pct;
        if (upV === null || upV === undefined || upV < minUpside) continue;
      }
      if (maxUpside !== null && !Number.isNaN(maxUpside)) {
        const upV = vv.upside_pct;
        if (upV === null || upV === undefined || upV > maxUpside) continue;
      }
      const fh = s.financial_health || {};
      if (minMcap !== null && !Number.isNaN(minMcap)) {
        const mcV = fh.market_cap_yi;
        if (mcV === null || mcV === undefined || mcV < minMcap) continue;
      }
      if (minVol20 !== null && !Number.isNaN(minVol20)) {
        const vv20 = fh.avg_vol_20d_lots;
        if (vv20 === null || vv20 === undefined || vv20 < minVol20) continue;
      }
      if (f.no_3y_dilution) {
        const d3V = fh.dilution_3y_pct;
        if (d3V === null || d3V === undefined || d3V > 0.5) continue;
      }
      if (f.exclude_new_ipo) {
        const lyV = fh.listing_years;
        if (lyV !== null && lyV !== undefined && lyV < 2.0) continue;
      }
      if (f.exclude_construction && s.is_construction) continue;
      if (f.exclude_ky && s.is_ky) continue;
      if (f.exclude_exempt && s.active_indicators === 5) continue;
      if (minScore !== null && (s.avg_score == null || s.avg_score < minScore)) continue;
      if (q && !(s.stock_id.startsWith(q) || normTwName(s.name).includes(qn))) continue;
      rows.push(s);
    }

    const has = (v) => v !== null && v !== undefined;
    const present = (v) => (reverse ? has(v) : !has(v));
    const key = (s) => {
      if (sort === "avg_score") return [present(s.avg_score), has(s.avg_score) ? s.avg_score : -999, orNum(s.score_delta, -999), s.stock_id];
      if (sort === "score_delta") return [present(s.score_delta), has(s.score_delta) ? s.score_delta : -999, orNum(s.avg_score, -999), s.stock_id];
      if (sort === "pe_ttm") return [present(s.pe_ttm), has(s.pe_ttm) ? s.pe_ttm : reverse ? -1 : 999999, s.stock_id];
      if (sort === "forward_pe") {
        const fpe = getValView(s, hzMode).forward_pe;
        return [present(fpe), has(fpe) ? fpe : reverse ? -1 : 999999, s.stock_id];
      }
      if (sort === "val_dist_l_pct") {
        const vdl = getValView(s, hzMode).dist_l_pct;
        return [present(vdl), has(vdl) ? vdl : reverse ? -999999 : 999999, s.stock_id];
      }
      if (sort === "val_dist_h_pct") {
        const vdh = getValView(s, hzMode).dist_h_pct;
        return [present(vdh), has(vdh) ? vdh : reverse ? -999999 : 999999, s.stock_id];
      }
      if (sort === "val_pos_pct") {
        const vpos = getValView(s, hzMode).band_pos_pct;
        return [present(vpos), has(vpos) ? vpos : reverse ? -999999 : 999999, s.stock_id];
      }
      if (sort === "val_upside_pct") {
        const vup = getValView(s, hzMode).upside_pct;
        return [present(vup), has(vup) ? vup : reverse ? -999999 : 999999, s.stock_id];
      }
      if (sort === "market_cap_yi") {
        const mc = (s.financial_health || {}).market_cap_yi;
        return [present(mc), has(mc) ? mc : -1, s.stock_id];
      }
      if (sort === "avg_vol_20d_lots") {
        const vl = (s.financial_health || {}).avg_vol_20d_lots;
        return [present(vl), has(vl) ? vl : -1, s.stock_id];
      }
      if (sort === "close_price") return [present(s.close_price), has(s.close_price) ? s.close_price : -1, s.stock_id];
      if (sort === "eps_ttm") return [present(s.eps_ttm), has(s.eps_ttm) ? s.eps_ttm : -999, s.stock_id];
      if (sort === "stock_id") return [s.stock_id];
      if (ITEM_KEYS.includes(sort)) {
        const sc = ((s.items || {})[sort] || {}).score;
        return [present(sc), has(sc) ? sc : -1, orNum(s.avg_score, -1), s.stock_id];
      }
      return [present(s.avg_score), has(s.avg_score) ? s.avg_score : -999, s.stock_id];
    };
    const keyed = rows.map((s) => [key(s), s]);
    keyed.sort((a, b) => (reverse ? -1 : 1) * cmpTuple(a[0], b[0]));
    const total = keyed.length;
    const start = (page - 1) * pageSize;
    return {
      total,
      page,
      page_size: pageSize,
      total_pages: Math.max(1, Math.ceil(total / pageSize)),
      val_horizon: hzMode,
      results: keyed.slice(start, start + pageSize).map((x) => compactStock(x[1], hzMode)),
    };
  }

  // ---------- Browser OCR (Tesseract.js) ----------
  let tessPromise = null;
  function loadTesseract() {
    if (window.Tesseract) return Promise.resolve(window.Tesseract);
    if (!tessPromise) {
      tessPromise = new Promise((resolve, reject) => {
        const sc = document.createElement("script");
        sc.src = "https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js";
        sc.onload = () => resolve(window.Tesseract);
        sc.onerror = () => {
          tessPromise = null;
          reject(new Error("無法載入辨識引擎（請確認網路連線）"));
        };
        document.head.appendChild(sc);
      });
    }
    return tessPromise;
  }

  let workerPromise = null;
  async function getWorker() {
    const T = await loadTesseract();
    if (!workerPromise) {
      workerPromise = T.createWorker(["chi_tra", "eng"]).catch((e) => {
        workerPromise = null;
        throw e;
      });
    }
    return workerPromise;
  }

  async function prepareImage(file) {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    let w = bmp.width, h = bmp.height;
    const maxSide = Math.max(w, h);
    let scale = 1;
    if (maxSide > 2400) scale = 2400 / maxSide;
    else if (maxSide < 1200) scale = Math.min(2.5, 1600 / maxSide);
    w = Math.round(w * scale);
    h = Math.round(h * scale);
    const cv = document.createElement("canvas");
    cv.width = w;
    cv.height = h;
    const ctx = cv.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(bmp, 0, 0, w, h);
    const img = ctx.getImageData(0, 0, w, h);
    const d = img.data;
    let sum = 0;
    for (let i = 0; i < d.length; i += 4) {
      const g = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
      d[i] = d[i + 1] = d[i + 2] = g;
      sum += g;
    }
    const invert = sum / (d.length / 4) < 120; // 深色模式看盤截圖 → 反相成白底黑字
    if (invert) for (let i = 0; i < d.length; i += 4) d[i] = d[i + 1] = d[i + 2] = 255 - d[i];
    ctx.putImageData(img, 0, 0);
    return cv;
  }

  // Group Tesseract words into RapidOCR-like text boxes (split a line at large horizontal gaps)
  function wordsToSegments(data) {
    const segs = [];
    const lines = [];
    for (const b of data.blocks || []) for (const pa of b.paragraphs || []) for (const ln of pa.lines || []) lines.push(ln);
    for (const ln of lines) {
      const words = (ln.words || []).filter((w) => w.text && w.text.trim());
      if (!words.length) continue;
      const lh = Math.max(12, ln.bbox.y1 - ln.bbox.y0);
      let cur = null;
      const flush = () => { if (cur) segs.push(cur); cur = null; };
      for (const w of words) {
        const t = w.text.trim();
        if (cur && w.bbox.x0 - cur.x1 < lh * 0.9) {
          const sep = /[A-Za-z0-9]$/.test(cur.text) && /^[A-Za-z0-9]/.test(t) ? " " : "";
          cur.text += sep + t;
          cur.x1 = Math.max(cur.x1, w.bbox.x1);
          cur.y0 = Math.min(cur.y0, w.bbox.y0);
          cur.y1 = Math.max(cur.y1, w.bbox.y1);
          cur.confs.push(w.confidence);
        } else {
          flush();
          cur = { text: t, x0: w.bbox.x0, x1: w.bbox.x1, y0: w.bbox.y0, y1: w.bbox.y1, confs: [w.confidence] };
        }
      }
      flush();
    }
    return segs.map((s) => {
      const conf = s.confs.reduce((a, b) => a + b, 0) / s.confs.length / 100;
      const raw = s.text.replace(/(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])/g, "");
      return {
        raw,
        norm: normTwName(raw),
        conf,
        y_mid: (s.y0 + s.y1) / 2,
        x_left: s.x0,
        x_right: s.x1,
        x_mid: (s.x0 + s.x1) / 2,
        w: Math.max(12, s.x1 - s.x0),
        h: Math.max(12, s.y1 - s.y0),
      };
    });
  }

  function extractFromSegments(items) {
    const ext = STATE.extractor;
    items.sort((a, b) => cmpTuple([Math.round(a.y_mid / 24), a.x_left], [Math.round(b.y_mid / 24), b.x_left]));

    const NON_TICKER = ["成交價", "收盤價", "收盤", "股價", "現價", "市價", "開盤", "最高", "最低", "買價", "賣價", "參考價", "昨收", "均價", "漲跌", "幅度", "成交量", "總量", "單量", "張數", "股數", "成交額", "金額", "市值", "本益比", "殖利率", "淨值", "EPS", "PE", "PB", "損益", "成本", "報酬"];
    const HEADER_EX = ["代號", "代碼", "股名", "名稱", "股票"];
    const supCols = [];
    for (const it of items) {
      if (HEADER_EX.some((x) => it.norm.includes(x))) continue;
      if (NON_TICKER.some((k) => it.norm.includes(k))) {
        const pad = Math.max(36, it.w * 0.45);
        supCols.push([it.x_left - pad, it.x_right + pad, it.y_mid]);
      }
    }
    const noiseXs = [];
    for (const it of items) {
      if (/^(?:[+\-]?\d[\d,]*\.\d+%?|[+\-]?\d+(?:\.\d+)?%|\d{1,3}(?:,\d{3})+)$/.test(it.raw))
        noiseXs.push([it.x_mid, Math.max(38, it.w * 0.6)]);
    }
    const inNumericCol = (it) => {
      for (const [xl, xh, hy] of supCols) if (it.y_mid > hy + 8 && it.x_mid >= xl && it.x_mid <= xh) return true;
      return noiseXs.filter(([nx, nw]) => Math.abs(it.x_mid - nx) <= nw).length >= 2;
    };

    const matchedIds = [], meta = {}, nameRows = [], rowOrder = {};
    for (const it of items) {
      const ln = it.norm;
      if (!ln) continue;
      const consumed = new Array(ln.length).fill(false);
      for (const nm of ext.sortedNames) {
        let start = 0;
        for (;;) {
          const idx = ln.indexOf(nm, start);
          if (idx === -1) break;
          const end = idx + nm.length;
          if (!consumed.slice(idx, end).some(Boolean)) {
            const sid = ext.nameToId[nm];
            for (let k = idx; k < end; k++) consumed[k] = true;
            if (!meta[sid]) {
              matchedIds.push(sid);
              rowOrder[sid] = it.y_mid;
              meta[sid] = { stock_id: sid, name: ext.byId[sid].name, industry: ext.byId[sid].industry || "", matched_by: "name", matched_text: it.raw, confidence: Math.round(Math.min(0.99, it.conf) * 100) / 100 };
            }
            nameRows.push([it.y_mid, it.h, sid]);
          }
          start = idx + 1;
        }
      }
    }

    for (const it of items) {
      let c = it.raw;
      c = c.replace(/20[12]\d\s*[/.\-年Q季]\s*\d{0,2}/g, " ");
      c = c.replace(/\b11[0-9]\s*[/年Q季]/g, " ");
      c = c.replace(/\d{1,2}:\d{2}(?::\d{2})?/g, " ");
      c = c.replace(/[+\-]?\d[\d,]*\.\d+%?/g, " ");
      c = c.replace(/\d+%/g, " ");
      c = c.replace(/\d[\d,]*\s*[張股元億萬仟千百]/g, " ");
      c = c.replace(/\b\d{1,3}(?:,\d{3})+\b/g, " ");
      if (/^\s*[1-9]\d{3}\s*$/.test(c) && inNumericCol(it)) continue;
      const re = /(?<![\d.,+\-])([1-9]\d{3})(?![\d.,%])/g;
      let m;
      while ((m = re.exec(c))) {
        const cand = m[1];
        if (!ext.byId[cand]) continue;
        if (meta[cand]) {
          if (meta[cand].matched_by === "name") meta[cand].matched_by = "name+code";
          continue;
        }
        const sameRowOther = nameRows.some(([ry, rh, sid]) => Math.abs(it.y_mid - ry) <= Math.max(rh, it.h) * 0.85 && sid !== cand);
        if (sameRowOther) continue;
        matchedIds.push(cand);
        rowOrder[cand] = it.y_mid;
        meta[cand] = { stock_id: cand, name: ext.byId[cand].name, industry: ext.byId[cand].industry || "", matched_by: "code", matched_text: it.raw, confidence: Math.round(Math.min(0.95, it.conf) * 100) / 100 };
      }
    }
    matchedIds.sort((a, b) => (rowOrder[a] || 0) - (rowOrder[b] || 0));
    return { count: matchedIds.length, matched: matchedIds.map((s) => meta[s]), ocr_lines: items.slice(0, 80).map((i) => i.raw) };
  }

  async function apiExtractStocks(formData) {
    const file = formData && formData.get("file");
    if (!file || !file.size) return [400, { detail: "上傳檔案為空" }];
    if (file.size > 15 * 1024 * 1024) return [413, { detail: "圖片超過 15MB 上限，請縮小後再上傳" }];
    const t0 = performance.now();
    try {
      const [canvas, worker] = await Promise.all([prepareImage(file), getWorker()]);
      const { data } = await worker.recognize(canvas, {}, { blocks: true });
      const res = extractFromSegments(wordsToSegments(data));
      res.duration_ms = Math.round(performance.now() - t0);
      res.filename = file.name;
      for (const m of res.matched) {
        const st = STATE.byId[m.stock_id];
        if (st) {
          m.avg_score = st.avg_score ?? null;
          m.investable = !!st.investable;
          m.is_financial = !!st.is_financial;
          m.status = st.status;
        }
      }
      return [200, res];
    } catch (e) {
      return [400, { detail: "圖片辨識失敗：" + (e && e.message ? e.message : e) }];
    }
  }

  // ---------- router ----------
  const json = (status, obj) =>
    new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json; charset=utf-8" } });

  async function route(url, init) {
    await ensureData();
    const path = url.pathname.replace(/^.*?\/api\//, "/api/");
    const method = ((init && init.method) || "GET").toUpperCase();
    const body = () => (init && typeof init.body === "string" ? JSON.parse(init.body) : {});
    if (path === "/api/health") {
      const p = STATE.payload;
      return json(200, { ok: true, latest_ym: p.latest_ym, latest_yq: p.latest_yq, total_companies: p.summary.total_companies, scored_complete: p.summary.scored_complete });
    }
    if (path === "/api/meta") return json(200, apiMeta());
    if (path === "/api/search") return json(200, apiSearch(url.searchParams));
    if (path.startsWith("/api/stock/")) {
      const [st, obj] = apiStock(decodeURIComponent(path.slice("/api/stock/".length)));
      return json(st, obj);
    }
    if (path === "/api/compare" && method === "POST") return json(200, apiCompare(body()));
    if (path === "/api/parse-text" && method === "POST") return json(200, apiParseText(body()));
    if (path === "/api/extract-stocks" && method === "POST") {
      const [st, obj] = await apiExtractStocks(init.body);
      return json(st, obj);
    }
    if (path === "/api/market") return json(200, apiMarket(url.searchParams));
    if (path === "/api/reload") {
      loadPromise = null;
      await ensureData();
      return json(200, { ok: true, summary: STATE.payload.summary });
    }
    return json(404, { detail: "Not found" });
  }

  window.fetch = function (input, init) {
    const raw = typeof input === "string" ? input : input && input.url;
    if (raw && (raw.startsWith("/api/") || raw.startsWith("api/"))) {
      const url = new URL(raw.replace(/^api\//, "/api/"), location.origin);
      return route(url, init).catch((e) => json(500, { detail: e && e.message ? e.message : String(e) }));
    }
    return nativeFetch(input, init);
  };

  ensureData().catch(() => {});
})();
