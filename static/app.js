(() => {
  "use strict";

  const INDICATOR_META = [
    { key: "rev_yoy", short: "營收", name: "營收成長性（年增率）", periodNote: "近六期（1-2月已合併）" },
    { key: "op_margin", short: "營益", name: "營業利益率", periodNote: "近四季單季合併" },
    { key: "ni_yoy", short: "淨利", name: "稅後淨利年增率", periodNote: "近四季（含虧損防呆）" },
    { key: "eps", short: "EPS", name: "累積 EPS", periodNote: "近四季合計（元）" },
    { key: "inv_turnover", short: "存貨", name: "存貨周轉率", periodNote: "近四季單季（次）" },
    { key: "fcf", short: "FCF", name: "自由現金流量", periodNote: "近六季（百萬元）" },
  ];

  const GRADE_RANK = { AA: 4, A: 3, BB: 2, B: 1, C: 0 };

  const PRESETS = {
    ai_leaders: ["2330", "2383", "3017", "3653", "2317", "2454"],
    book_classics: ["2330", "2383", "3034", "8016", "2404", "2345"],
  };

  const LS_PK_KEY = "geju_pk_ids_v1";
  const LS_WL_KEY = "geju_saved_watchlists_v1";

  const state = {
    meta: null,
    activeTab: "health",
    currentStockId: "2330",
    currentStockObj: null,
    lastPkData: null,
    historyMode: "all",
    valHorizon: "curr",
    valPeWindow: "5y",
    valHistoryMode: "all",
    valCustomByStock: {},
    pkIds: loadJson(LS_PK_KEY, ["2330", "2383", "3017", "3653", "2404"]),
    savedWatchlists: loadJson(LS_WL_KEY, []),
    ocrDraft: null,
    market: {
      subview: "stocks",
      q: "",
      industry: "",
      investable_only: false,
      strict_only: false,
      sweet_spot_only: false,
      val_band: "",
      min_mcap: "",
      min_vol20: "",
      exclude_construction: false,
      exclude_ky: false,
      exclude_exempt: false,
      no_3y_dilution: false,
      exclude_new_ipo: false,
      sort: "avg_score",
      order: "desc",
      page: 1,
      page_size: 50,
    },
    glossary: {
      q: "",
      cat: "all",
    },
    acIndex: -1,
    acResults: [],
  };

  function loadJson(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  }

  function saveJson(key, val) {
    try {
      localStorage.setItem(key, JSON.stringify(val));
    } catch {}
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(msg) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.remove("show"), 2400);
  }

  function gradeClass(g) {
    if (!g || g === "不評分") return "grade-NA";
    return `grade-${g}`;
  }

  function gradeBadge(g) {
    const lbl = g || "—";
    return `<span class="grade-pill ${gradeClass(g)}">${esc(lbl)}</span>`;
  }

  function fmtNum(v, digits = 2) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    return Number(v).toLocaleString("zh-TW", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  function fmtPrice(v) {
    if (v === null || v === undefined) return "—";
    const n = Number(v);
    if (n >= 1000) return n.toLocaleString("zh-TW", { maximumFractionDigits: 1 });
    return n.toLocaleString("zh-TW", { minimumFractionDigits: 1, maximumFractionDigits: 2 });
  }

  function fmtDelta(d) {
    if (d === null || d === undefined) return `<span class="delta-flat">—</span>`;
    const n = Number(d);
    if (n > 0) return `<span class="delta-up">+${n.toFixed(2)}</span>`;
    if (n < 0) return `<span class="delta-down">${n.toFixed(2)}</span>`;
    return `<span class="delta-flat">0.00</span>`;
  }

  function updatePkBadge() {
    document.getElementById("nav-pk-count").textContent = String(state.pkIds.length);
  }

  function getHorizonYears() {
    const sm = state.meta && state.meta.summary;
    const fallbackCurr = (state.meta && state.meta.latest_ym)
      ? parseInt(String(state.meta.latest_ym).slice(0, 4), 10)
      : 2026;
    const currYr = (sm && sm.curr_est_year) ? sm.curr_est_year : (Number.isFinite(fallbackCurr) ? fallbackCurr : 2026);
    const nextYr = (sm && sm.next_est_year) ? sm.next_est_year : currYr + 1;
    return {
      currYr,
      nextYr,
      activeYr: state.valHorizon === "next" ? nextYr : currYr,
    };
  }

  function syncGlobalHorizonUi() {
    const { currYr, nextYr, activeYr } = getHorizonYears();
    const isNext = state.valHorizon === "next";
    const mkCurr = document.getElementById("mk-hz-curr");
    const mkNext = document.getElementById("mk-hz-next");
    if (mkCurr) {
      mkCurr.textContent = `${currYr}E 全年預估`;
      mkCurr.classList.toggle("active", !isNext);
    }
    if (mkNext) {
      mkNext.textContent = `${nextYr}E 明年展望`;
      mkNext.classList.toggle("active", isNext);
    }
    const mkThFpe = document.getElementById("mk-th-fpe");
    if (mkThFpe) {
      mkThFpe.textContent = `預估PE (${activeYr}E)`;
      mkThFpe.title = `現價 ÷ ${activeYr}E 預估全年 EPS 計算之預估本益比`;
    }
  }

  function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".nav-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tabName);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `panel-${tabName}`);
    });
    syncGlobalHorizonUi();
    if (tabName === "pk") {
      loadPkComparison();
    } else if (tabName === "market") {
      renderMarketSummary();
      loadMarketTable();
    } else if (tabName === "health" && state.currentStockObj) {
      renderStockHealth(state.currentStockObj);
    }
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function addToPk(stockId, quiet = false) {
    const sid = String(stockId).trim();
    if (!sid) return;
    if (!state.pkIds.includes(sid)) {
      state.pkIds.push(sid);
      saveJson(LS_PK_KEY, state.pkIds);
      updatePkBadge();
      if (!quiet) showToast(`已將 ${sid} 加入 PK 清單`);
    } else if (!quiet) {
      showToast(`${sid} 已在 PK 清單中`);
    }
  }

  function removeFromPk(stockId) {
    state.pkIds = state.pkIds.filter((id) => id !== stockId);
    saveJson(LS_PK_KEY, state.pkIds);
    updatePkBadge();
    loadPkComparison();
  }

  // ==================== SVG Mini Charts ====================
  function renderMiniBarSvg(values, labels, unit = "", highlightLast = true) {
    const clean = values.map((v) => (v === null || v === undefined ? null : Number(v)));
    const valid = clean.filter((v) => v !== null);
    if (!valid.length) return `<div class="mini-chart" style="display:flex;align-items:center;justify-content:center;font-size:11px;color:var(--text-light);">無數值資料</div>`;
    const W = 280;
    const H = 68;
    const padL = 6, padR = 6, padT = 14, padB = 18;
    const minV = Math.min(0, ...valid);
    const maxV = Math.max(0, ...valid);
    const span = (maxV - minV) || 1;
    const zeroY = padT + (maxV / span) * (H - padT - padB);
    const slotW = (W - padL - padR) / clean.length;
    const barW = Math.min(28, slotW * 0.62);

    const bars = clean.map((v, i) => {
      const cx = padL + slotW * i + slotW / 2;
      const lbl = labels[i] ? String(labels[i]).replace(/^20\d{2}\//, "").replace(/^20(\d{2})Q/, "$1Q") : "";
      let rect = "";
      let valTxt = "";
      if (v !== null) {
        const yVal = padT + ((maxV - v) / span) * (H - padT - padB);
        const yTop = Math.min(zeroY, yVal);
        const bh = Math.max(2, Math.abs(zeroY - yVal));
        const isPos = v >= 0;
        const isLast = i === clean.length - 1 && highlightLast;
        const fill = isPos ? (isLast ? "#0b684a" : "#6ca694") : (isLast ? "#b0202b" : "#df8b90");
        rect = `<rect x="${(cx - barW / 2).toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="${fill}" />`;
        const disp = Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}k` : (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1));
        const ty = isPos ? Math.max(9, yTop - 2) : Math.min(H - 12, yTop + bh + 9);
        valTxt = `<text x="${cx.toFixed(1)}" y="${ty.toFixed(1)}" text-anchor="middle" font-size="9" fill="#475569" font-family="system-ui">${disp}${unit}</text>`;
      }
      const xLbl = `<text x="${cx.toFixed(1)}" y="${H - 3}" text-anchor="middle" font-size="9" fill="#7c8798" font-family="system-ui">${esc(lbl)}</text>`;
      return rect + valTxt + xLbl;
    }).join("");

    return `<div class="mini-chart"><svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" preserveAspectRatio="xMidYMid meet">
      <line x1="${padL}" y1="${zeroY.toFixed(1)}" x2="${W - padR}" y2="${zeroY.toFixed(1)}" stroke="#cbd5e1" stroke-width="1" />
      ${bars}
    </svg></div>`;
  }

  function getHistoryRows(history, mode) {
    if (!history || !history.length) return [];
    if (mode !== "quarterly") return history;
    const latestByYq = new Map();
    for (const h of history) {
      latestByYq.set(h.yq, h);
    }
    return Array.from(latestByYq.values());
  }

  function renderTrajectorySvg(history) {
    if (!history || !history.length) return "";
    const W = 760, H = 256;
    const padL = 44, padR = 68, padT = 36, padB = 44;
    const vals = history.map((h) => h.avg_score).filter((v) => v !== null && v !== undefined);
    let yMin = 0, yMax = 4.2;
    if (vals.length) {
      const minV = Math.min(...vals);
      const maxV = Math.max(...vals);
      const nearGate = maxV >= 2.2 && minV <= 3.85;
      const loRef = nearGate ? Math.min(minV, 3.0) : minV;
      const hiRef = nearGate ? Math.max(maxV, 3.0) : maxV;
      yMin = Math.max(0, Math.floor((loRef - 0.3) * 2) / 2);
      yMax = Math.min(4.2, Math.ceil((hiRef + 0.3) * 2) / 2);
      if (maxV >= 3.8) yMax = Math.max(yMax, 4.2);
      if (yMax - yMin < 1.2) {
        yMin = Math.max(0, Number((yMax - 1.2).toFixed(2)));
        if (yMax - yMin < 1.2) {
          yMax = Math.min(4.2, Number((yMin + 1.2).toFixed(2)));
        }
      }
    }

    const innerW = W - padL - padR;
    const innerH = H - padT - padB;
    const yOf = (v) => padT + ((yMax - v) / (yMax - yMin)) * innerH;
    const xOf = (i) => history.length === 1 ? padL + innerW / 2 : padL + 16 + (i / (history.length - 1)) * (innerW - 32);

    const step = (yMax - yMin) <= 2.6 ? 0.5 : 1.0;
    const tickSet = new Set();
    const firstTick = Math.ceil((yMin - 1e-9) / step) * step;
    const lastTick = Math.min(4.0, Math.floor((yMax + 1e-9) / step) * step);
    for (let t = firstTick; t <= lastTick + 1e-9; t += step) {
      tickSet.add(Number(t.toFixed(1)));
    }
    const gateInRange = 3.0 >= yMin - 1e-9 && 3.0 <= yMax + 1e-9;
    if (gateInRange) tickSet.add(3.0);
    const ticks = Array.from(tickSet).sort((a, b) => a - b);

    const gridLines = ticks.map((gv) => {
      const y = yOf(gv).toFixed(1);
      const isGate = Math.abs(gv - 3.0) < 1e-9;
      return `<line x1="${padL}" y1="${y}" x2="${W - padR + 4}" y2="${y}" stroke="${isGate ? "#0b684a" : "#e2e8f0"}" stroke-width="${isGate ? 1.3 : 1}" ${isGate ? 'stroke-dasharray="5,4"' : ""} />
              <text x="${padL - 8}" y="${(Number(y) + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="${isGate ? "#0b684a" : "#7c8798"}" font-weight="${isGate ? 700 : 400}">${gv.toFixed(1)}</text>`;
    }).join("");

    let gateLabel = "";
    if (gateInRange) {
      gateLabel = `<text x="${W - padR + 8}" y="${(yOf(3.0) + 4).toFixed(1)}" text-anchor="start" font-size="10" font-weight="600" fill="#0b684a">3.0 門檻</text>`;
    } else if (3.0 > yMax) {
      gateLabel = `<text x="${W - padR + 8}" y="${padT + 4}" text-anchor="start" font-size="10" font-weight="600" fill="#0b684a">3.0 門檻 ↑</text>`;
    } else {
      gateLabel = `<text x="${W - padR + 8}" y="${H - padB}" text-anchor="start" font-size="10" font-weight="600" fill="#0b684a">3.0 門檻 ↓</text>`;
    }

    // Vertical quarter-release dividers & top pill badges
    const qDividers = [];
    for (let i = 1; i < history.length; i++) {
      if (history[i].yq !== history[i - 1].yq) {
        const x = ((xOf(i - 1) + xOf(i)) / 2).toFixed(1);
        const qShort = history[i].yq.replace(/^20/, "");
        qDividers.push(
          `<line x1="${x}" y1="${padT - 8}" x2="${x}" y2="${H - padB}" stroke="#93c5fd" stroke-width="1.2" stroke-dasharray="3,3" />
           <rect x="${(Number(x) - 18).toFixed(1)}" y="7" width="36" height="16" rx="8" fill="#e0f2fe" stroke="#bae6fd" stroke-width="1" />
           <text x="${x}" y="18.5" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0369a1">${esc(qShort)}</text>`
        );
      }
    }

    const pts = history
      .map((h, i) => ({ x: xOf(i), y: h.avg_score !== null ? yOf(h.avg_score) : null, h, i }))
      .filter((p) => p.y !== null);

    const pathD = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const baseY = (H - padB).toFixed(1);
    const areaD = pts.length >= 2
      ? `${pathD} L${pts[pts.length - 1].x.toFixed(1)},${baseY} L${pts[0].x.toFixed(1)},${baseY} Z`
      : "";
    const dots = pts.map((p) => {
      const col = p.h.avg_score >= 3.0 && !p.h.has_zero_item ? "#0b684a" : (p.h.has_zero_item ? "#b0202b" : "#14243b");
      const labelY = Math.max(padT + 10, p.y - 10);
      return `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="4.6" fill="${col}" stroke="#fff" stroke-width="1.8" />
              <text x="${p.x.toFixed(1)}" y="${labelY.toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="${col}" paint-order="stroke" stroke="#ffffff" stroke-width="3.5" stroke-linejoin="round">${p.h.avg_score.toFixed(2)}</text>`;
    }).join("");

    const xLabels = history.map((h, i) => {
      const x = xOf(i).toFixed(1);
      const revShort = h.label.replace(/^20/, "").replace("01-02", "1-2");
      const qShort = h.yq.replace(/^20/, "");
      const qChanged = i > 0 && h.yq !== history[i - 1].yq;
      return `<text x="${x}" y="${H - 22}" text-anchor="middle" font-size="10.5" fill="#475569" font-weight="${qChanged ? 700 : 500}">${esc(revShort)}</text>
              <text x="${x}" y="${H - 8}" text-anchor="middle" font-size="9.5" fill="${qChanged ? "#0369a1" : "#94a3b8"}" font-weight="${qChanged ? 700 : 400}">${esc(qShort)}</text>`;
    }).join("");

    return `<svg class="trajectory-chart" viewBox="0 0 ${W} ${H}" width="100%">
      <defs>
        <linearGradient id="trajAreaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#14243b" stop-opacity="0.10" />
          <stop offset="100%" stop-color="#14243b" stop-opacity="0.01" />
        </linearGradient>
      </defs>
      ${gridLines}
      ${qDividers.join("")}
      ${gateLabel}
      ${areaD ? `<path d="${areaD}" fill="url(#trajAreaGrad)" />` : ""}
      <path d="${pathD}" fill="none" stroke="#14243b" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" />
      ${dots}
      ${xLabels}
    </svg>`;
  }

  function renderHistorySection(s, mode = "all") {
    const allHist = s.history || [];
    if (!allHist.length) return "";
    const rows = getHistoryRows(allHist, mode);
    const qtrCount = new Set(allHist.map((h) => h.yq)).size;

    const tableRowsHtml = [...rows].reverse().map((h, revIdx) => {
      const chronoIdx = rows.length - 1 - revIdx;
      const prev = chronoIdx > 0 ? rows[chronoIdx - 1] : null;
      const delta = (prev && h.avg_score !== null && prev.avg_score !== null)
        ? Number((h.avg_score - prev.avg_score).toFixed(2))
        : null;
      const isQtrSwitch = Boolean(prev && h.yq !== prev.yq);
      const isLatest = revIdx === 0;

      let statusTag;
      if (h.avg_score === null || h.avg_score === undefined) {
        statusTag = `<span class="tag">資料不足</span>`;
      } else if (h.has_zero_item) {
        statusTag = `<span class="tag tag-fail">含C</span>`;
      } else if (delta !== null && delta <= -0.2999) {
        statusTag = `<span class="tag tag-fail">退步≧0.3</span>`;
      } else if (h.avg_score >= 3.0) {
        statusTag = `<span class="tag tag-pass">合格</span>`;
      } else {
        statusTag = `<span class="tag">未達3.0</span>`;
      }

      const indCells = INDICATOR_META.map((im) => {
        const g = (h.grades || {})[im.key];
        const pg = prev ? (prev.grades || {})[im.key] : null;
        const rk = GRADE_RANK[g];
        const prk = GRADE_RANK[pg];
        let cls = "hist-center";
        let arrow = "";
        if (prev && rk !== undefined && prk !== undefined && rk !== prk) {
          if (rk > prk) {
            cls = "hist-center hist-cell-changed grade-up";
            arrow = `<span class="grade-arrow-up" title="較前一期 ${esc(pg)} → ${esc(g)}">↑</span>`;
          } else {
            cls = "hist-center hist-cell-changed grade-down";
            arrow = `<span class="grade-arrow-down" title="較前一期 ${esc(pg)} → ${esc(g)}">↓</span>`;
          }
        }
        return `<td class="${cls}">${gradeBadge(g)}${arrow}</td>`;
      }).join("");

      const trCls = [
        isLatest ? "hist-row-latest" : "",
        (mode === "all" && isQtrSwitch) ? "hist-row-qtr" : "",
      ].filter(Boolean).join(" ");

      return `<tr class="${trCls}">
        <td class="tabular" style="font-weight:${isLatest ? 700 : 500};">${esc(h.label)}</td>
        <td class="tabular">${esc(h.yq)}${mode === "all" && isQtrSwitch ? `<span class="hist-qtr-badge">季報更新</span>` : ""}</td>
        <td class="num tabular" style="font-weight:700;color:${h.avg_score !== null && h.avg_score >= 3.0 && !h.has_zero_item ? "var(--g-aa-fg)" : (h.has_zero_item ? "var(--g-c-fg)" : "var(--navy)")};">${h.avg_score !== null ? h.avg_score.toFixed(2) : "—"}</td>
        <td class="num tabular">${fmtDelta(delta)}</td>
        ${indCells}
        <td class="hist-center">${statusTag}</td>
      </tr>`;
    }).join("");

    return `
      <div class="history-header-row">
        <div class="history-header-left">
          <span class="history-title">歷次營收與財報分數變化</span>
          <span class="section-note">依台股法定公告時點滾動還原 · 虛線標記為季報切換</span>
        </div>
        <div class="history-toggle" role="group" aria-label="切換歷史期別">
          <button type="button" class="history-toggle-btn ${mode === "all" ? "active" : ""}" data-hist-mode="all">全部 ${allHist.length} 期（月營收＋季報）</button>
          <button type="button" class="history-toggle-btn ${mode === "quarterly" ? "active" : ""}" data-hist-mode="quarterly">僅看季報變化（${qtrCount} 季）</button>
        </div>
      </div>
      ${renderTrajectorySvg(rows)}
      <div class="history-table-wrap">
        <div class="section-note" style="margin-bottom:6px;font-weight:600;color:var(--navy);">歷次營收與財報分數變化明細（由新到舊，↑↓ 表示較前一期評等升降）</div>
        <div class="table-scroll">
          <table class="data-table history-table">
            <thead>
              <tr>
                <th>營收期別</th>
                <th>財報季度</th>
                <th class="num">總分</th>
                <th class="num">變化</th>
                ${INDICATOR_META.map((im) => `<th class="hist-center">${esc(im.short)}</th>`).join("")}
                <th class="hist-center">狀態</th>
              </tr>
            </thead>
            <tbody>${tableRowsHtml}</tbody>
          </table>
        </div>
      </div>
    `;
  }

  // ==================== Valuation Engine & Interactive Card (Jiangxing 4528 Method) ====================
  function valZoneBadge(zone, label, distLPct = null, distHPct = null) {
    const z = zone || "NA";
    const lbl = label || "不適用";
    const fmtPct = (v) => `${v > 0 ? "+" : ""}${Number(v).toFixed(1)}%`;
    const shortMap = {
      EXTREME_LOW: "遠低於L",
      BELOW_L: "低於L",
      L_TO_MID: "L～中線",
      MID_TO_H: "中線～H",
      CHEAP: "低於L",
      FAIR_LOW: "L～中線",
      FAIR_MID: "中線～H",
      NEAR_HIGH: "中線～H",
      RERATING_OR_HOT: (lbl.includes("重估") || lbl.includes("超預期")) ? "超預期(>H)" : "超過H",
      NA: "不適用",
    };
    let txt = shortMap[z] || lbl;
    if (z === "EXTREME_LOW" || z === "BELOW_L" || z === "L_TO_MID" || z === "CHEAP" || z === "FAIR_LOW") {
      if (distLPct !== null && distLPct !== undefined) {
        txt = `${txt} ${fmtPct(distLPct)}`;
      }
    } else if (z === "MID_TO_H" || z === "NEAR_HIGH" || z === "RERATING_OR_HOT" || z === "FAIR_MID") {
      if (distHPct !== null && distHPct !== undefined) {
        txt = `${txt} ${fmtPct(distHPct)}`;
      } else if (distLPct !== null && distLPct !== undefined) {
        txt = `${txt} L${fmtPct(distLPct)}`;
      }
    }
    return `<span class="val-zone-pill zone-${esc(z)} gl-clickable" data-gl-key="zone_${esc(z)}" tabindex="0" role="button" title="${esc(lbl)}（點擊查看解釋）">${esc(txt)}</span>`;
  }

  function computeLiveValuation(s) {
    const v = s.valuation;
    if (!v || !v.available) return null;
    const horizon = state.valHorizon === "next" ? "next" : "curr";
    const has3y = v.pe_low_3y !== null && v.pe_high_3y !== null && v.pe_high_3y > v.pe_low_3y;
    const peWin = (state.valPeWindow === "3y" && has3y) ? "3y" : "5y";
    const ch = v.curr_horizon || {};
    const nh = v.next_horizon || {};
    const custom = state.valCustomByStock[s.stock_id] || {};
    const isCustom = Object.keys(custom).length > 0;

    const defRevYoy = horizon === "next" ? nh.est_rev_yoy_pct : v.est_rev_yoy_pct;
    const defNm = v.est_net_margin_pct;
    const defPeLow = peWin === "3y" ? v.pe_low_3y : v.pe_low_5y;
    const defPeHigh = peWin === "3y" ? v.pe_high_3y : v.pe_high_5y;

    const revYoy = custom.revYoy !== undefined ? custom.revYoy : defRevYoy;
    const netMargin = custom.netMargin !== undefined ? custom.netMargin : defNm;
    const dilutionPct = custom.dilutionPct !== undefined ? custom.dilutionPct : 0;
    const peLow = custom.peLow !== undefined ? custom.peLow : defPeLow;
    const peHigh = custom.peHigh !== undefined ? custom.peHigh : defPeHigh;

    const dilFac = Math.max(0.2, 1 + (Number(dilutionPct) || 0) / 100);
    const effSharesK = (v.effective_shares_k || 1) * dilFac;

    let estEps, estRemRevM, estFullRevM, targetYear;
    if (horizon === "curr") {
      targetYear = ch.year;
      estRemRevM = (ch.rem_base_rev_m || 0) * (1 + revYoy / 100);
      estFullRevM = (ch.known_q_rev_m || 0) + (ch.known_unrep_rev_m || 0) + estRemRevM;
      const totalNiM = (ch.known_q_ni_m || 0) + ((ch.known_unrep_rev_m || 0) + estRemRevM) * (netMargin / 100);
      estEps = Number(((totalNiM * 1000) / effSharesK).toFixed(2));
    } else {
      targetYear = nh.year;
      estRemRevM = ch.est_rem_rev_m || 0;
      const baseRevM = nh.base_full_rev_m || ch.est_full_rev_m || 0;
      estFullRevM = baseRevM * (1 + revYoy / 100);
      const totalNiM = estFullRevM * (netMargin / 100);
      estEps = Number(((totalNiM * 1000) / effSharesK).toFixed(2));
    }

    const px = s.close_price;
    const forwardPe = (px && estEps > 0) ? Number((px / estEps).toFixed(1)) : null;
    let targetLow = null, targetMid = null, targetHigh = null, lowFulfillPx = null, highFulfillPx = null;
    let lowFulfilled = null, highFulfilled = null;
    let distLPct = null, distMPct = null, distHPct = null;
    let upsidePct = null, downsidePct = null, bandPosPct = null, rewardRisk = null;
    let zone = "NA", zoneLabel = "不適用";

    if (px && px > 0 && estEps > 0 && peLow && peHigh && peHigh > peLow) {
      targetLow = Number((peLow * estEps).toFixed(2));
      targetHigh = Number((peHigh * estEps).toFixed(2));
      targetMid = Number(((targetLow + targetHigh) / 2).toFixed(2));
      highFulfillPx = Number((targetHigh / 1.05).toFixed(2));
      lowFulfillPx = Number((targetLow * 1.10).toFixed(2));
      if (horizon === "curr" && v.ytd_year === targetYear) {
        if (v.ytd_high !== null && v.ytd_high !== undefined) highFulfilled = v.ytd_high >= highFulfillPx;
        if (v.ytd_low !== null && v.ytd_low !== undefined) lowFulfilled = v.ytd_low <= lowFulfillPx;
      }
      distLPct = Number(((px / targetLow - 1) * 100).toFixed(1));
      distMPct = Number(((px / targetMid - 1) * 100).toFixed(1));
      distHPct = Number(((px / targetHigh - 1) * 100).toFixed(1));
      upsidePct = Number(((targetHigh / px - 1) * 100).toFixed(1));
      downsidePct = Number(((targetLow / px - 1) * 100).toFixed(1));
      bandPosPct = targetHigh > targetLow + 0.01
        ? Number(((px - targetLow) / (targetHigh - targetLow) * 100).toFixed(1))
        : 50.0;
      const riskAbs = Math.abs(Math.min(0, downsidePct));
      rewardRisk = upsidePct > 0 ? (riskAbs >= 1.0 ? Number((upsidePct / riskAbs).toFixed(2)) : null) : 0.0;

      if (distLPct < -20) {
        zone = "EXTREME_LOW";
        zoneLabel = "遠低於 L（低基期失真）";
      } else if (px < targetLow) {
        zone = "BELOW_L";
        zoneLabel = "低於低點 L（抗跌折價區）";
      } else if (px <= targetMid) {
        zone = "L_TO_MID";
        zoneLabel = "L～中線（核心修復區）";
      } else if (px <= targetHigh) {
        zone = "MID_TO_H";
        zoneLabel = "中線～H（穩健趨勢區）";
      } else {
        zone = "RERATING_OR_HOT";
        zoneLabel = (s.investable && (v.rev_tracking === "BEAT" || v.margin_tracking === "BEAT"))
          ? "超過高點 H（業績超預期）"
          : "超過高點 H（無驚喜追高風險）";
      }
    }

    const baseConf = (horizon === "next" ? nh.confidence : ch.confidence) || v.confidence;
    const hConf = estEps > 0 ? (baseConf === "NA" ? v.confidence : baseConf) : "NA";
    const sweetSpot = Boolean(
      s.investable
      && hConf === "HIGH"
      && distLPct !== null
      && distLPct >= -20
      && targetMid !== null
      && px !== null
      && px <= targetMid
    );

    return {
      v, ch, nh, horizon, peWin, has3y, isCustom,
      targetYear, revYoy, netMargin, dilutionPct, peLow, peHigh,
      estEps, estRemRevM, estFullRevM, forwardPe,
      targetLow, targetMid, targetHigh, lowFulfillPx, highFulfillPx,
      lowFulfilled, highFulfilled, distLPct, distMPct, distHPct,
      upsidePct, downsidePct, bandPosPct, rewardRisk,
      zone, zoneLabel, hConf, sweetSpot,
    };
  }

  function renderValuationHistoryBlock(v, mode = "all") {
    const allVh = v.val_history || [];
    if (!allVh.length) return "";

    // Build quarterly deduplicated subset (latest checkpoint per yq)
    const byYq = new Map();
    allVh.forEach((p) => byYq.set(p.yq, p));
    const qtrRows = Array.from(byYq.values());
    const qtrCount = qtrRows.length;
    const rows = mode === "quarterly" ? qtrRows : allVh;

    // SVG Fair-Value Band & Actual Stock Price Trajectory
    let chartHtml = "";
    const validBandPts = rows.filter((p) => p.tl !== null && p.th !== null && p.th > p.tl);
    if (validBandPts.length >= 2) {
      const allNums = [];
      rows.forEach((p) => {
        if (p.tl !== null && p.tl !== undefined) allNums.push(p.tl);
        if (p.th !== null && p.th !== undefined) allNums.push(p.th);
        if (p.px !== null && p.px !== undefined) allNums.push(p.px);
      });
      const rawMin = Math.min(...allNums);
      const rawMax = Math.max(...allNums);
      const span = Math.max(1, rawMax - rawMin);
      const yMin = Math.max(0, rawMin - span * 0.12);
      const yMax = rawMax + span * 0.15;

      const W = 760, H = 250, padL = 56, padR = 26, padT = 24, padB = 46;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;
      const n = rows.length;
      const xAt = (i) => (n === 1 ? padL + plotW / 2 : padL + (i / (n - 1)) * plotW);
      const yAt = (val) => padT + (1 - (val - yMin) / Math.max(0.01, yMax - yMin)) * plotH;

      // 4 horizontal grid ticks
      const gridLines = [0, 1, 2, 3].map((step) => {
        const val = yMin + ((yMax - yMin) * step) / 3;
        const y = yAt(val);
        return `
          <line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#e2e8f0" stroke-width="1" />
          <text x="${padL - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10.5" fill="#64748b">${esc(fmtPrice(val))}</text>`;
      }).join("");

      // Quarter / Estimate-year switch vertical dividers
      const dividers = rows.map((p, idx) => {
        if (idx === 0) return "";
        const prev = rows[idx - 1];
        const yrChanged = p.yr !== prev.yr;
        const yqChanged = p.yq !== prev.yq;
        if (!yrChanged && !yqChanged) return "";
        const xMid = ((xAt(idx - 1) + xAt(idx)) / 2).toFixed(1);
        const tag = yrChanged ? `${p.yr}E` : p.yq;
        return `
          <line x1="${xMid}" y1="${padT}" x2="${xMid}" y2="${H - padB}" stroke="${yrChanged ? "#94a3b8" : "#cbd5e1"}" stroke-width="1" stroke-dasharray="3 3" />
          <text x="${Number(xMid) + 3}" y="${padT + 10}" font-size="9.5" font-weight="700" fill="${yrChanged ? "#0f172a" : "#64748b"}">${esc(tag)}</text>`;
      }).join("");

      // Group contiguous valid band segments
      const segments = [];
      let curSeg = [];
      rows.forEach((p, idx) => {
        if (p.tl !== null && p.th !== null && p.th > p.tl) {
          curSeg.push({ p, idx });
        } else if (curSeg.length) {
          segments.push(curSeg);
          curSeg = [];
        }
      });
      if (curSeg.length) segments.push(curSeg);

      const bandPolys = segments.map((seg) => {
        if (seg.length === 1) {
          const x = xAt(seg[0].idx);
          const yh = yAt(seg[0].p.th);
          const yl = yAt(seg[0].p.tl);
          return `<line x1="${x.toFixed(1)}" y1="${yh.toFixed(1)}" x2="${x.toFixed(1)}" y2="${yl.toFixed(1)}" stroke="#059669" stroke-width="4" opacity="0.35" />`;
        }
        const topPts = seg.map((it) => `${xAt(it.idx).toFixed(1)},${yAt(it.p.th).toFixed(1)}`);
        const botPts = seg.slice().reverse().map((it) => `${xAt(it.idx).toFixed(1)},${yAt(it.p.tl).toFixed(1)}`);
        const midPts = seg.map((it) => `${xAt(it.idx).toFixed(1)},${yAt(it.p.tm).toFixed(1)}`);
        const hiLine = topPts.join(" ");
        const loLine = seg.map((it) => `${xAt(it.idx).toFixed(1)},${yAt(it.p.tl).toFixed(1)}`).join(" ");
        return `
          <polygon points="${topPts.concat(botPts).join(" ")}" fill="rgba(16, 185, 129, 0.13)" />
          <polyline points="${hiLine}" fill="none" stroke="#059669" stroke-width="1.7" />
          <polyline points="${midPts.join(" ")}" fill="none" stroke="#0f766e" stroke-width="1.4" stroke-dasharray="4 3" />
          <polyline points="${loLine}" fill="none" stroke="#0284c7" stroke-width="1.7" />`;
      }).join("");

      // Stock price trajectory line & dots
      const pxPts = [];
      rows.forEach((p, idx) => {
        if (p.px !== null && p.px !== undefined) {
          pxPts.push({ p, idx, x: xAt(idx), y: yAt(p.px) });
        }
      });
      const pxLine = pxPts.length >= 2
        ? `<polyline points="${pxPts.map((pt) => `${pt.x.toFixed(1)},${pt.y.toFixed(1)}`).join(" ")}" fill="none" stroke="#1e3a8a" stroke-width="2.4" stroke-linejoin="round" />`
        : "";
      const pxDots = pxPts.map((pt, k) => {
        const isLast = pt.idx === n - 1;
        const showLbl = n <= 6 || isLast || pt.idx === 0 || pt.idx % 2 === 0;
        const lblY = pt.y > padT + 18 ? pt.y - 8 : pt.y + 15;
        return `
          <g>
            <title>${esc(pt.p.label)}（${esc(pt.p.yq)}）：當時股價 ${fmtPrice(pt.p.px)} · 合理區間 ${pt.p.tl !== null ? `${fmtPrice(pt.p.tl)}~${fmtPrice(pt.p.th)}` : "—"}${pt.p.pos !== null ? ` · 位階 ${pt.p.pos.toFixed(1)}%` : ""}</title>
            ${isLast ? `<circle cx="${pt.x.toFixed(1)}" cy="${pt.y.toFixed(1)}" r="6.5" fill="rgba(245, 158, 11, 0.25)" />` : ""}
            <circle cx="${pt.x.toFixed(1)}" cy="${pt.y.toFixed(1)}" r="${isLast ? 4.4 : 3.3}" fill="${isLast ? "#f59e0b" : "#1e3a8a"}" stroke="#ffffff" stroke-width="1.4" />
            ${showLbl ? `<text x="${pt.x.toFixed(1)}" y="${lblY.toFixed(1)}" text-anchor="middle" font-size="10" font-weight="${isLast ? 800 : 600}" fill="${isLast ? "#0f172a" : "#1e3a8a"}">${esc(fmtPrice(pt.p.px))}</text>` : ""}
          </g>`;
      }).join("");

      const xLabels = rows.map((p, idx) => {
        const x = xAt(idx).toFixed(1);
        const isLast = idx === n - 1;
        const shortLbl = p.label.replace(/^20(\d\d)\//, "$1/");
        return `
          <text x="${x}" y="${H - 24}" text-anchor="middle" font-size="10.2" font-weight="${isLast ? 800 : 600}" fill="${isLast ? "#0f172a" : "#475569"}">${esc(shortLbl)}</text>
          <text x="${x}" y="${H - 10}" text-anchor="middle" font-size="9.3" fill="#94a3b8">${esc(p.yq)}</text>`;
      }).join("");

      chartHtml = `
        <div class="val-hist-legend">
          <span class="val-hist-legend-item"><span class="val-hist-swatch-band"></span>合理高低價區間（L ～ H）</span>
          <span class="val-hist-legend-item"><span class="val-hist-swatch-mid"></span>50% 合理中線</span>
          <span class="val-hist-legend-item"><span class="val-hist-swatch-px"></span>當時收盤價（公告基準日）</span>
        </div>
        <div class="val-hist-svg-wrap">
          <svg class="val-hist-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="歷次合理股價區間與股價走勢圖">
            ${gridLines}
            ${dividers}
            ${bandPolys}
            ${pxLine}
            ${pxDots}
            ${xLabels}
          </svg>
        </div>`;
    } else {
      chartHtml = `
        <div class="section-note" style="margin-bottom:10px;">
          近 ${rows.length} 期預估全年 EPS 多為虧損或缺乏有效歷史本益比區間，依規範不繪製目標價帶狀圖；下方保留各期預估 EPS 與當時股價紀錄供核對。
        </div>`;
    }

    // Table ordered newest-to-oldest (matching Six-Indicator history table convention)
    const revRows = rows.map((p, idx) => ({
      p,
      prev: idx > 0 ? rows[idx - 1] : null,
      isLatest: idx === rows.length - 1,
      isQtrSwitch: idx > 0 && p.yq !== rows[idx - 1].yq,
    })).reverse();

    const tableRowsHtml = revRows.map(({ p, prev, isLatest, isQtrSwitch }) => {
      let epsArrow = "";
      if (prev && p.eps !== null && prev.eps !== null && Math.abs(p.eps - prev.eps) >= 0.02) {
        epsArrow = p.eps > prev.eps
          ? `<span class="grade-arrow-up" title="較前一期 ${prev.eps.toFixed(2)} → ${p.eps.toFixed(2)}">↑</span>`
          : `<span class="grade-arrow-down" title="較前一期 ${prev.eps.toFixed(2)} → ${p.eps.toFixed(2)}">↓</span>`;
      }
      let midArrow = "";
      if (prev && p.tm !== null && prev.tm !== null && Math.abs(p.tm - prev.tm) >= 0.2) {
        midArrow = p.tm > prev.tm
          ? `<span class="grade-arrow-up" title="中線較前一期 ${fmtPrice(prev.tm)} → ${fmtPrice(p.tm)}">↑</span>`
          : `<span class="grade-arrow-down" title="中線較前一期 ${fmtPrice(prev.tm)} → ${fmtPrice(p.tm)}">↓</span>`;
      }
      const trCls = [
        isLatest ? "hist-row-latest" : "",
        (mode === "all" && isQtrSwitch) ? "hist-row-qtr" : "",
      ].filter(Boolean).join(" ");
      return `
        <tr class="${trCls}">
          <td class="tabular" style="font-weight:${isLatest ? 700 : 500};">${esc(p.label)}</td>
          <td class="tabular">${esc(p.yq)}${mode === "all" && isQtrSwitch ? `<span class="hist-qtr-badge">季報更新</span>` : ""}</td>
          <td class="num tabular" style="font-weight:700;color:${p.eps !== null && p.eps > 0 ? "var(--navy)" : "var(--g-c-fg)"};">${p.eps !== null ? `${p.yr}E ${p.eps.toFixed(2)}` : "—"}${epsArrow}</td>
          <td class="num tabular" style="color:var(--text-muted);">${p.pel !== null && p.peh !== null ? `${p.pel.toFixed(1)}~${p.peh.toFixed(1)}x` : "—"}</td>
          <td class="num tabular">${p.tl !== null ? fmtPrice(p.tl) : "—"}</td>
          <td class="num tabular" style="font-weight:600;">${p.tm !== null ? `${fmtPrice(p.tm)}${midArrow}` : "—"}</td>
          <td class="num tabular">${p.th !== null ? fmtPrice(p.th) : "—"}</td>
          <td class="num tabular" style="font-weight:700;">${p.px !== null ? fmtPrice(p.px) : "—"}</td>
          <td class="num tabular">${p.fpe !== null ? `${p.fpe.toFixed(1)}x` : "—"}</td>
          <td class="center">${valZoneBadge(p.zone, "", p.dist_l, p.dist_h)}</td>
        </tr>`;
    }).join("");

    return `
      <div class="val-hist-block">
        <div class="val-hist-head">
          <div>
            <strong style="font-size:13.5px;color:var(--navy);">三、歷次合理股價區間與當時股價軌跡</strong>
            <span class="section-note" style="margin-left:8px;">依每次月營收／季報法定公告日零前視還原（↑↓ 為較前一期上修／下修）</span>
          </div>
          <div class="history-toggle" role="group" aria-label="切換估值歷史期別">
            <button type="button" class="history-toggle-btn ${mode === "all" ? "active" : ""}" data-val-hist-mode="all">近 ${allVh.length} 期（月營收＋季報）</button>
            <button type="button" class="history-toggle-btn ${mode === "quarterly" ? "active" : ""}" data-val-hist-mode="quarterly">依季報（${qtrCount} 季）</button>
          </div>
        </div>
        ${chartHtml}
        <div class="table-scroll">
          <table class="data-table" style="font-size:12px;">
            <thead>
              <tr>
                <th>營收期別</th>
                <th>財報季度</th>
                <th class="num">預估年度 / EPS</th>
                <th class="num">歷史PE區間</th>
                <th class="num">合理低點 L</th>
                <th class="num">中線 M</th>
                <th class="num">合理高點 H</th>
                <th class="num">當時股價</th>
                <th class="num">當時預估PE</th>
                <th class="center">當時位置</th>
              </tr>
            </thead>
            <tbody>${tableRowsHtml}</tbody>
          </table>
        </div>
      </div>`;
  }

  function renderValuationSection(s) {
    const v = s.valuation;
    if (!v) return "";

    const histRowsHtml = (v.hist_years || []).map((hy) => {
      const peLCell = hy.pe_low !== null
        ? `<span class="${hy.trimmed_low ? "val-trimmed" : ""}">${hy.pe_low.toFixed(2)}x</span>${hy.trimmed_low ? ` <span class="tag" style="font-size:9.5px;padding:0 4px;">剔除</span>` : ""}`
        : `<span style="color:var(--text-light);font-size:11px;">${esc(hy.exclude_note || "—")}</span>`;
      const peHCell = hy.pe_high !== null
        ? `<span class="${hy.trimmed_high ? "val-trimmed" : ""}">${hy.pe_high.toFixed(2)}x</span>${hy.trimmed_high ? ` <span class="tag" style="font-size:9.5px;padding:0 4px;">剔除</span>` : ""}`
        : `<span style="color:var(--text-light);font-size:11px;">${esc(hy.exclude_note || "—")}</span>`;
      return `<tr>
        <td class="tabular" style="font-weight:600;">${hy.year}</td>
        <td class="num tabular">${hy.eps !== null ? hy.eps.toFixed(2) : "—"}</td>
        <td class="num tabular">${hy.low_price !== null ? fmtPrice(hy.low_price) : "—"}</td>
        <td class="num tabular">${hy.high_price !== null ? fmtPrice(hy.high_price) : "—"}</td>
        <td class="num tabular">${peLCell}</td>
        <td class="num tabular">${peHCell}</td>
      </tr>`;
    }).join("");

    if (!v.available) {
      return `
        <div class="val-header-row">
          <div class="val-title-group">
            <span class="val-title">預估 EPS 與歷史本益比區間評價</span>
            <span class="val-conf-badge val-conf-NA">${esc(v.confidence_label || "資料不足")}</span>
          </div>
        </div>
        <div class="section-note">${esc(v.reason || "歷史資料未齊，暫無法建立本益比評價區間。")}</div>
      `;
    }

    const lv = computeLiveValuation(s);
    const pr = v.prereqs || {};
    const epsDiff = (s.eps_ttm !== null && s.eps_ttm !== undefined && Math.abs(s.eps_ttm) >= 0.05)
      ? ((lv.estEps - s.eps_ttm) / Math.abs(s.eps_ttm) * 100)
      : null;

    let rrDisplay = "—";
    if (lv.upsidePct !== null && lv.downsidePct !== null) {
      if (lv.upsidePct <= 0) {
        rrDisplay = "0.00x（已逾高點 H）";
      } else if (lv.downsidePct >= 0) {
        rrDisplay = "無下檔（現價低於 L）";
      } else if (Math.abs(lv.downsidePct) < 1.0) {
        rrDisplay = ">10x（貼近低點 L）";
      } else {
        rrDisplay = `${(lv.upsidePct / Math.abs(lv.downsidePct)).toFixed(2)}x`;
      }
    }

    let gaugeHtml = "";
    if (lv.targetLow !== null && lv.targetHigh !== null && lv.distLPct !== null && lv.distHPct !== null) {
      const clampedPin = Math.max(0, Math.min(100, lv.bandPosPct));
      const low10Pos = Math.max(0, Math.min(100, ((lv.lowFulfillPx - lv.targetLow) / (lv.targetHigh - lv.targetLow)) * 100));
      const high5Pos = Math.max(0, Math.min(100, ((lv.highFulfillPx - lv.targetLow) / (lv.targetHigh - lv.targetLow)) * 100));
      const fmtP = (v) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
      const posNote = s.close_price < lv.targetLow
        ? `低於低點 L ${fmtP(lv.distLPct)} · 距高點 H ${fmtP(lv.distHPct)}`
        : (s.close_price > lv.targetHigh
          ? `超過高點 H ${fmtP(lv.distHPct)} · 距低點 L ${fmtP(lv.distLPct)}`
          : `距低點 L ${fmtP(lv.distLPct)} · 距高點 H ${fmtP(lv.distHPct)}（${s.close_price <= lv.targetMid ? "低於中線 M" : "高於中線 M"}）`);
      gaugeHtml = `
        <div class="val-gauge-box">
          <div class="val-gauge-top">
            <div>
              <strong style="color:var(--navy);">現價 ${fmtPrice(s.close_price)} 元</strong>
              <span class="section-note" style="margin-left:6px;">${esc(posNote)}</span>
            </div>
            <div>${valZoneBadge(lv.zone, lv.zoneLabel, lv.distLPct, lv.distHPct)}</div>
          </div>
          <div class="val-gauge-bar">
            <div class="val-gauge-tick" style="left:${low10Pos.toFixed(1)}%;" title="低檔+10%交待價 ${fmtPrice(lv.lowFulfillPx)}"></div>
            <div class="val-gauge-midline" title="中線 M（L 與 H 平均值）"></div>
            <div class="val-gauge-tick" style="left:${high5Pos.toFixed(1)}%;" title="高檔扣5%交待價 ${fmtPrice(lv.highFulfillPx)}"></div>
            <div class="val-gauge-pin" style="left:${clampedPin.toFixed(1)}%;" title="現價 ${fmtPrice(s.close_price)}"></div>
          </div>
          <div class="val-gauge-labels">
            <span>低點價 L：<strong>${fmtPrice(lv.targetLow)}</strong>（${lv.peLow.toFixed(1)}x）</span>
            <span>中線 M：<strong>${fmtPrice(lv.targetMid)}</strong></span>
            <span>高點價 H：<strong>${fmtPrice(lv.targetHigh)}</strong>（${lv.peHigh.toFixed(1)}x）</span>
          </div>
        </div>`;
    } else {
      gaugeHtml = `
        <div class="val-gauge-box" style="color:var(--g-c-fg);font-size:12.5px;font-weight:600;">
          此標的目前預估 EPS 為 ${lv.estEps.toFixed(2)} 元（虧損或缺乏足夠正獲利歷史本益比區間），不適用本益比目標價法，避免落入價值陷阱。
        </div>`;
    }

    const splicingRowsHtml = lv.horizon === "curr"
      ? `
        <div class="val-formula-row">
          <span>① 已公布季報淨利（${lv.ch.known_qs.length ? lv.ch.known_qs.join("+") : "無"}）</span>
          <strong class="tabular">${fmtNum(lv.ch.known_q_ni_m, 1)} 百萬（EPS ${fmtNum(lv.ch.known_q_eps, 2)} 元）</strong>
        </div>
        <div class="val-formula-row">
          <span>② 營收已知未出季報（${lv.ch.known_unrep_months.length ? lv.ch.known_unrep_months.join("、") : "無"}）</span>
          <strong class="tabular">${fmtNum(lv.ch.known_unrep_rev_m, 1)} 百萬 × 淨利率 ${lv.netMargin.toFixed(2)}%</strong>
        </div>
        <div class="val-formula-row">
          <span>③ 剩餘未知月份推估（${lv.ch.rem_months.length ? lv.ch.rem_months.join("、") : "無"}）</span>
          <strong class="tabular">去年同期 ${fmtNum(lv.ch.rem_base_rev_m, 1)} × (1 ${lv.revYoy >= 0 ? "+" : ""}${lv.revYoy.toFixed(1)}%) = ${fmtNum(lv.estRemRevM, 1)} 百萬</strong>
        </div>
        <div class="val-formula-row">
          <span>④ 月均營收合理性驗算（簡報 p.5）</span>
          <strong class="tabular" style="color:${v.runrate_conservative ? "var(--g-aa-fg)" : "#92400e"};">
            ${v.est_rem_monthly_avg_m !== null ? `推估月均 ${fmtNum(v.est_rem_monthly_avg_m, 1)} vs 最新月 ${fmtNum(v.latest_m_rev_m, 1)} 百萬（${v.runrate_conservative ? "穩健" : "偏積極"}）` : "全年月營收均已公布"}
          </strong>
        </div>`
      : `
        <div class="val-formula-row">
          <span>① ${lv.ch.year}E 全年推估營收基準</span>
          <strong class="tabular">${fmtNum(lv.nh.base_full_rev_m, 1)} 百萬元</strong>
        </div>
        <div class="val-formula-row">
          <span>② ${lv.targetYear}E 預估全年營收（年增 ${lv.revYoy >= 0 ? "+" : ""}${lv.revYoy.toFixed(1)}%）</span>
          <strong class="tabular">${fmtNum(lv.estFullRevM, 1)} 百萬元</strong>
        </div>
        <div class="val-formula-row">
          <span>③ ${lv.targetYear}E 預估稅後淨利（淨利率 ${lv.netMargin.toFixed(2)}%）</span>
          <strong class="tabular">${fmtNum(lv.estFullRevM * lv.netMargin / 100, 1)} 百萬元</strong>
        </div>`;

    const fulfillHtml = (lv.horizon === "curr" && lv.highFulfilled !== null && lv.lowFulfilled !== null)
      ? `今年高檔交待（≧${fmtPrice(lv.highFulfillPx)}）：<strong style="color:${lv.highFulfilled ? "var(--g-c-fg)" : "var(--g-aa-fg)"};">${lv.highFulfilled ? "Y 已交待" : "N 未交待"}</strong> · 低檔交待（≦${fmtPrice(lv.lowFulfillPx)}）：<strong>${lv.lowFulfilled ? "Y 已測過" : "N 未觸及"}</strong>`
      : `扣5%高檔價 ${lv.highFulfillPx ? fmtPrice(lv.highFulfillPx) : "—"} · 加10%低檔價 ${lv.lowFulfillPx ? fmtPrice(lv.lowFulfillPx) : "—"}`;

    return `
      <div class="val-header-row">
        <div class="val-title-group">
          <span class="val-title">預估 EPS 與歷史本益比區間評價</span>
          <span class="val-conf-badge val-conf-${esc(v.confidence)}">${esc(v.confidence_label)}</span>
          ${lv.sweetSpot && !lv.isCustom ? `<span class="tag tag-pass" title="格局≧3.0 ＋ 高把握度 ＋ 距低點L≧-20%且低於中線M">★ 雙軸甜蜜點（${lv.targetYear}E）</span>` : ""}
          ${lv.isCustom ? `<span class="tag tag-warn">✎ 已套用主觀微調</span><button type="button" class="btn btn-sm" id="val-reset-custom-btn" style="padding:2px 8px;font-size:11px;">還原預設</button>` : ""}
        </div>
        <div class="val-controls">
          <div class="history-toggle" role="group" aria-label="預估年度切換">
            <button type="button" class="history-toggle-btn ${lv.horizon === "curr" ? "active" : ""}" data-val-horizon="curr">${lv.ch.year}E 全年預估</button>
            <button type="button" class="history-toggle-btn ${lv.horizon === "next" ? "active" : ""}" data-val-horizon="next">${lv.nh.year}E 明年展望</button>
          </div>
          <div class="history-toggle" role="group" aria-label="歷史本益比年數切換">
            <button type="button" class="history-toggle-btn ${lv.peWin === "5y" ? "active" : ""}" data-val-pewin="5y">近 5 年 PE</button>
            <button type="button" class="history-toggle-btn ${lv.peWin === "3y" ? "active" : ""}" data-val-pewin="3y" ${lv.has3y ? "" : "disabled title='近3年有效正獲利不足2年'"}>近 3 年 PE</button>
          </div>
          ${v.pe_5y_3y_identical ? `<span class="tag" style="font-size:11px;" title="此股有效完整財報年度僅 ${v.pe_valid_years_5y || 3} 年（未滿 4 年），近 5 年與近 3 年 PE 樣本完全相同，切換後目標價不變屬正常現象">5Y/3Y 樣本相同（${v.pe_valid_years_5y || 3}年）</span>` : ""}
        </div>
      </div>

      <div class="val-kpi-grid">
        <div class="val-kpi-box">
          <div class="val-kpi-label">${lv.targetYear}E 預估全年 EPS</div>
          <div class="val-kpi-main" style="color:${lv.estEps > 0 ? "var(--navy)" : "var(--g-c-fg)"};">${lv.estEps.toFixed(2)} 元</div>
          <div class="val-kpi-sub">
            近四季實際 ${fmtNum(s.eps_ttm, 2)} 元${epsDiff !== null ? `（${epsDiff >= 0 ? "+" : ""}${epsDiff.toFixed(1)}%）` : ""}
          </div>
        </div>
        <div class="val-kpi-box">
          <div class="val-kpi-label">${lv.targetYear}E 現價對應預估 PE</div>
          <div class="val-kpi-main">${lv.forwardPe !== null ? `${lv.forwardPe.toFixed(1)}x` : "—"}</div>
          <div class="val-kpi-sub">
            現價 ${fmtPrice(s.close_price)} ÷ EPS ${lv.estEps.toFixed(2)} · 近四季 PE ${s.pe_ttm !== null ? `${fmtNum(s.pe_ttm, 1)}x` : "—"}
          </div>
        </div>
        <div class="val-kpi-box ${lv.zone === "BELOW_L" || lv.zone === "L_TO_MID" ? "highlight-good" : (lv.zone === "EXTREME_LOW" ? "highlight-warn" : "")}">
          <div class="val-kpi-label">推估合理高低價區間</div>
          <div class="val-kpi-main" style="font-size:18.5px;">${lv.targetLow !== null ? `${fmtPrice(lv.targetLow)} ～ ${fmtPrice(lv.targetHigh)}` : "—"}</div>
          <div class="val-kpi-sub">
            ${lv.peLow && lv.peHigh ? `EPS ${lv.estEps.toFixed(2)} × 歷史PE ${lv.peLow.toFixed(1)}~${lv.peHigh.toFixed(1)}x · ` : ""}${esc(lv.zoneLabel)}
          </div>
        </div>
        <div class="val-kpi-box ${lv.zone !== "EXTREME_LOW" && lv.upsidePct !== null && lv.downsidePct !== null && lv.upsidePct > Math.abs(Math.min(0, lv.downsidePct)) ? "highlight-good" : ""}">
          <div class="val-kpi-label">潛在報酬 vs 下檔風險</div>
          <div class="val-kpi-main" style="font-size:18px;">
            ${lv.upsidePct !== null ? `<span style="color:${lv.upsidePct >= 0 ? "var(--g-aa-fg)" : "var(--g-c-fg)"};">${lv.upsidePct >= 0 ? "+" : ""}${lv.upsidePct.toFixed(1)}%</span> <span style="color:var(--text-light);font-weight:400;">/</span> <span style="color:${lv.downsidePct < 0 ? "var(--g-c-fg)" : "var(--g-aa-fg)"};">${lv.downsidePct >= 0 ? "+" : ""}${lv.downsidePct.toFixed(1)}%</span>` : "—"}
          </div>
          <div class="val-kpi-sub">報酬風險比 ${rrDisplay}</div>
        </div>
      </div>

      ${gaugeHtml}
      ${lv.zone === "EXTREME_LOW" ? `
      <div class="val-mirage-warn">
        <strong>⚠ 遠低於合理低點 L（低基期 PE 失真提醒）：</strong>目前現價較合理低點 L 低超過 <strong>20%</strong>（距 L ${lv.distLPct !== null ? `${lv.distLPct.toFixed(1)}%` : "—"}）。動態回測顯示，通過六大指標但遠低於 L（&lt;-20%）的標的，多因景氣谷底微利年度拉高歷史 PE；在下次季報視窗（Next-Q）IS／OOS 超額報酬皆為負（-1.24%／-1.19%），建議切換「近 3 年 PE」或手動微調歷史 PE 複核。
      </div>` : ""}

      <div class="val-split-grid">
        <div class="val-subcard">
          <div class="val-subtitle">
            <span>一、預估 EPS 三段拼圖與業績預期差追蹤</span>
            <span class="section-note">股本 ${v.capital_yi} 億${v.implied_par !== 10 ? `（面額 ${v.implied_par} 元已校正）` : ""}</span>
          </div>
          <div class="val-formula-list">
            <div class="val-formula-row">
              <span>保守營收年增率（六期均 ${v.rev_yoy_avg6 >= 0 ? "+" : ""}${v.rev_yoy_avg6.toFixed(1)}% vs 最新 ${v.rev_yoy_latest >= 0 ? "+" : ""}${v.rev_yoy_latest.toFixed(1)}% 取低）</span>
              <strong class="tabular">${lv.revYoy >= 0 ? "+" : ""}${lv.revYoy.toFixed(2)}%</strong>
            </div>
            <div class="val-formula-row">
              <span>預估稅後淨利率（近四季均 ${v.est_net_margin_pct.toFixed(2)}% · 波動 ±${v.nm_std_pct.toFixed(2)}%${v.margin_rising_streak ? " · 步步高連升" : ""}）</span>
              <strong class="tabular">${lv.netMargin.toFixed(2)}%</strong>
            </div>
            ${splicingRowsHtml}
          </div>

          <div class="val-track-list">
            <div class="val-track-item val-track-${esc(v.rev_tracking)}">
              <strong>月營收追蹤：</strong><span>${esc(v.rev_tracking_label)}</span>
            </div>
            <div class="val-track-item val-track-${esc(v.margin_tracking)}">
              <strong>季淨利率追蹤：</strong><span>${esc(v.margin_tracking_label)}</span>
            </div>
          </div>

          <div class="val-prereq-chips">
            <span class="tag ${pr.geju_ok ? "tag-pass" : "tag-fail"}">${pr.geju_ok ? "✓" : "✕"} 格局≧3.0無C</span>
            <span class="tag ${pr.margin_stable ? "tag-pass" : ""}">${pr.margin_stable ? "✓ 淨利率穩定低業外" : "△ 淨利率或業外波動"}</span>
            <span class="tag ${pr.fcf_clean ? "tag-pass" : ""}">${pr.fcf_clean ? "✓ 自由現金流>0無稀釋" : "△ 現金流負或股本膨脹"}</span>
            <span class="tag ${pr.industry_fit ? "tag-pass" : "tag-fail"}">${pr.industry_fit ? "✓ 非營建入帳制" : "✕ 營建完工入帳不適用"}</span>
          </div>

          <div class="val-tuner-box">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <strong style="font-size:12px;color:var(--navy);">主觀微調試算（營收YoY / 淨利率 / 稀釋 / 本益比）</strong>
              <span class="section-note">修改數值即時重算目標價</span>
            </div>
            <div class="val-tuner-grid">
              <div class="val-tuner-field">
                <label for="vt-revyoy">預估營收YoY(%)</label>
                <input id="vt-revyoy" type="number" step="0.5" value="${lv.revYoy}" />
              </div>
              <div class="val-tuner-field">
                <label for="vt-nm">稅後淨利率(%)</label>
                <input id="vt-nm" type="number" step="0.2" value="${lv.netMargin}" />
              </div>
              <div class="val-tuner-field">
                <label for="vt-dil">配股/稀釋(%)</label>
                <input id="vt-dil" type="number" step="1" value="${lv.dilutionPct}" />
              </div>
              <div class="val-tuner-field">
                <label for="vt-pel">低點本益比 L</label>
                <input id="vt-pel" type="number" step="0.5" min="1" value="${lv.peLow ?? ""}" />
              </div>
              <div class="val-tuner-field">
                <label for="vt-peh">高點本益比 H</label>
                <input id="vt-peh" type="number" step="0.5" min="2" value="${lv.peHigh ?? ""}" />
              </div>
            </div>
          </div>
        </div>

        <div class="val-subcard">
          <div class="val-subtitle">
            <span>二、近 5 年歷史本益比區間與高低檔交待</span>
            <span class="section-note">自動剔除極端異常年度</span>
          </div>
          <div class="table-scroll">
            <table class="data-table" style="font-size:12px;">
              <thead>
                <tr>
                  <th>年度</th>
                  <th class="num">EPS(元)</th>
                  <th class="num">最低價L</th>
                  <th class="num">最高價H</th>
                  <th class="num">本益比L</th>
                  <th class="num">本益比H</th>
                </tr>
              </thead>
              <tbody>
                ${histRowsHtml}
              </tbody>
              <tfoot>
                <tr style="background:#f8fafc;font-weight:700;">
                  <td colspan="4">近 5 年去極端平均本益比</td>
                  <td class="num tabular">${v.pe_low_5y !== null ? `${v.pe_low_5y.toFixed(2)}x` : "—"}</td>
                  <td class="num tabular">${v.pe_high_5y !== null ? `${v.pe_high_5y.toFixed(2)}x` : "—"}</td>
                </tr>
                <tr style="background:#f8fafc;font-weight:600;color:var(--text-muted);">
                  <td colspan="4">近 3 年去極端平均本益比</td>
                  <td class="num tabular">${v.pe_low_3y !== null ? `${v.pe_low_3y.toFixed(2)}x` : "—"}</td>
                  <td class="num tabular">${v.pe_high_3y !== null ? `${v.pe_high_3y.toFixed(2)}x` : "—"}</td>
                </tr>
                ${v.ytd_year ? `<tr style="background:#fffbeb;">
                  <td class="tabular" style="font-weight:700;">${v.ytd_year} YTD</td>
                  <td class="num tabular" style="color:var(--navy);font-weight:700;">${lv.ch.est_eps.toFixed(2)}E</td>
                  <td class="num tabular">${v.ytd_low !== null ? fmtPrice(v.ytd_low) : "—"}</td>
                  <td class="num tabular">${v.ytd_high !== null ? fmtPrice(v.ytd_high) : "—"}</td>
                  <td colspan="2" class="num" style="font-size:11px;color:var(--text-muted);">今年迄今盤中區間</td>
                </tr>` : ""}
              </tfoot>
            </table>
          </div>
          <div class="section-note" style="margin-top:8px;line-height:1.5;">
            ${fulfillHtml}
          </div>
        </div>
      </div>

      ${renderValuationHistoryBlock(v, state.valHistoryMode)}

      <div class="val-audit-note">
        <strong>動態歷史回測實證須知（2018–2026，7,850 筆合格觀察點／對齊月營收與季報更新節奏，扣台股來回稅費 0.671%）：</strong>
        ① <strong>看期望報酬與賺賠比，不單看勝率</strong>：高把握度動態續抱波段（允許單月微幅回檔不急砍）勝率 49.4%，但靠平均獲利 <strong>+21.6%</strong> vs 平均虧損 <strong>-10.1%</strong>，交出 <strong>+5.57%</strong> 淨期望報酬與賺賠比（PF）<strong>2.10</strong>。
        ② <strong>避開兩端陷阱</strong>：<strong>遠低於低點 L（距 L &lt; -20%）</strong>在下次季報視窗（Next-Q）IS／OOS 超額報酬皆為負（-1.24%／-1.19%），機械持有年化僅 +1.72%（MDD -48.72%）；<strong>超過高點 H 且無業績驚喜</strong>在 Next-Q 超額報酬為負（-0.51%），機械持有 OOS MDD 達 -59.04%。
        ③ <strong>進場分區 vs 動態續抱</strong>：<strong>低於 L（-20%～0%）</strong>回撤最小（Next-Q MAE -3.7%、PF 2.29）；<strong>L～中線（核心修復區）</strong>在下次季報視窗最均衡（Mean +4.29%、PF 2.17；高把握度 OOS +5.00%）。實戰採<strong>「Z1+Z2 進場 ＋ 基本面達標動態續抱（季換倉）」</strong>，OOS 淨年化達 <strong>+21.42%（MAR 0.80）</strong>，大幅勝過漲離便宜區即機械賣飛（+11.16%）。
      </div>
    `;
  }

  // ==================== TAB 1: Stock Health Check ====================
  async function loadStockHealth(stockId) {
    const sid = String(stockId).trim();
    state.currentStockId = sid;
    const container = document.getElementById("health-content");
    container.innerHTML = `<div class="card empty-state"><span class="spinner"></span> 載入 ${esc(sid)} 健診報告中…</div>`;

    try {
      const r = await fetch(`/api/stock/${encodeURIComponent(sid)}`);
      if (!r.ok) {
        state.currentStockObj = null;
        container.innerHTML = `<div class="card empty-state">找不到股票代號「${esc(sid)}」，請確認是否為台灣 4 碼上市櫃股票。</div>`;
        return;
      }
      const s = await r.json();
      state.currentStockObj = s;
      renderStockHealth(s);
    } catch (e) {
      container.innerHTML = `<div class="card empty-state">讀取失敗：${esc(e.message)}</div>`;
    }
  }

  function renderFreedomBooksSection(s) {
    const fh = s.financial_health;
    if (!fh) return "";
    const qs = s.quarters_6 || [];
    const fmtM = (v) => (v !== null && v !== undefined ? `${fmtNum(v, 0)} M` : "—");
    const fmtSignedM = (v) => (v !== null && v !== undefined ? `${v > 0 ? "+" : ""}${fmtNum(v, 0)} M` : "—");

    const qRows = qs.slice().reverse().map((q) => {
      const gmColor = q.gross_margin !== null && q.gross_margin !== undefined ? "var(--navy)" : "var(--text-muted)";
      return `
        <tr>
          <td>${esc(q.yq)}</td>
          <td class="num" style="color:${gmColor};">${q.gross_margin !== null && q.gross_margin !== undefined ? `${fmtNum(q.gross_margin, 1)}%` : "—"}</td>
          <td class="num">${q.op_margin !== null && q.op_margin !== undefined ? `${fmtNum(q.op_margin, 1)}%` : "—"}</td>
          <td class="num">${q.net_margin !== null && q.net_margin !== undefined ? `${fmtNum(q.net_margin, 1)}%` : "—"}</td>
          <td class="num">${q.inv_to_rev_pct !== null && q.inv_to_rev_pct !== undefined ? `${fmtNum(q.inv_to_rev_pct, 1)}%` : "—"}</td>
          <td class="num">${q.ar_turnover !== null && q.ar_turnover !== undefined ? fmtNum(q.ar_turnover, 2) : "—"}</td>
          <td class="num">${q.ar_days !== null && q.ar_days !== undefined ? `${fmtNum(q.ar_days, 1)}日` : "—"}</td>
        </tr>`;
    }).join("");

    let arNote = "應收週轉與存貨營收比供交叉核對毛利變化；10 年回測顯示單季應收驟降受旺季扭曲，連 2 季累計下滑 ≧ 20% 才是真警訊。";
    if (fh.ar_2q_change_pct !== null && fh.ar_2q_change_pct !== undefined) {
      if (fh.ar_2q_change_pct <= -20) {
        arNote = `⚠ 近 2 季應收週轉累計下滑 <strong>${fmtNum(fh.ar_2q_change_pct, 1)}%</strong>，請對照存貨營收比與毛利率是否同步轉弱，提防塞貨或延票風險。`;
      } else {
        arNote = `近 2 季應收週轉累計變動 <strong>${fh.ar_2q_change_pct >= 0 ? "+" : ""}${fmtNum(fh.ar_2q_change_pct, 1)}%</strong>（連 2 季跌 ≧ 20% 才觸發警示；未將單季旺季出貨扭曲納入紅燈）。`;
      }
    }

    const ocfNi = fh.ocf_to_ni_pct;
    const ocfCls = ocfNi === null || ocfNi === undefined ? "" : (ocfNi >= 80 ? "good" : (ocfNi <= 0 ? "bad" : "warn"));
    const ocfText = ocfNi !== null && ocfNi !== undefined ? `${fmtNum(ocfNi, 1)}%` : (fh.ni_4q_m !== null && fh.ni_4q_m <= 0 ? "淨利≦0" : "—");

    const d1 = fh.dilution_1y_pct;
    const d3 = fh.dilution_3y_pct;
    const dilCls = (d3 !== null && d3 !== undefined && d3 > 15) || (d1 !== null && d1 !== undefined && d1 > 5)
      ? "bad"
      : (d3 !== null && d3 !== undefined && d3 <= 0.5 ? "good" : "");
    const dilText = `${d1 !== null && d1 !== undefined ? `${d1 > 0 ? "+" : ""}${fmtNum(d1, 1)}%` : "—"} / ${d3 !== null && d3 !== undefined ? `${d3 > 0 ? "+" : ""}${fmtNum(d3, 1)}%` : "—"}`;

    const netCash = fh.net_cash_m;
    const cashCls = netCash === null || netCash === undefined ? "" : (netCash >= 0 ? "good" : "warn");
    const debtRatioText = fh.debt_ratio_pct !== null && fh.debt_ratio_pct !== undefined ? `${fmtNum(fh.debt_ratio_pct, 1)}%` : "—";
    const finDebtRatioText = fh.fin_debt_to_assets_pct !== null && fh.fin_debt_to_assets_pct !== undefined ? `${fmtNum(fh.fin_debt_to_assets_pct, 1)}%` : "—";

    let cfTag = `<span class="tag">資料計算中</span>`;
    const ocf4 = fh.ocf_4q_m;
    const fcf4 = fh.fcf_4q_m;
    const fin4 = fh.fincf_4q_m;
    if (ocf4 !== null && fcf4 !== null && fin4 !== null) {
      if (ocf4 > 0 && fcf4 > 0 && fin4 <= 0) {
        cfTag = `<span class="tag tag-pass">本業造血・還債配息型</span>`;
      } else if (ocf4 > 0 && fcf4 > 0 && fin4 > 0) {
        cfTag = `<span class="tag">本業造血・外部籌資擴充</span>`;
      } else if (ocf4 > 0 && fcf4 <= 0) {
        cfTag = `<span class="tag tag-warn">本業獲現・資本支出高峰</span>`;
      } else if (ocf4 <= 0 && fcf4 < 0 && fin4 > 0) {
        cfTag = `<span class="tag" style="background:#fff1f2;color:var(--g-c-fg);border-color:var(--g-c-bd);">籌資支撐燒錢警戒</span>`;
      } else {
        cfTag = `<span class="tag tag-warn">現金淨流出觀察</span>`;
      }
    }

    return `
      <div class="card fb-card">
        <div class="section-title">
          <span>《講堂 × 世界》盈餘品質、現金三管道與正港金融負債</span>
          <span class="section-note">輔助診斷（不改變原書六大指標分數與雙軸甜蜜點門檻）· 金額單位：百萬元</span>
        </div>
        <div class="val-split-grid">
          <div class="val-subcard">
            <div class="val-subtitle">
              <span>近 6 季三率、存貨營收比與應收週轉</span>
              <span class="section-note gl-term" data-gl-key="three_margins" tabindex="0" role="button" style="font-weight:500;">毛利 / 營益 / 淨利同看</span>
            </div>
            <div class="table-scroll">
              <table class="data-table fb-table">
                <thead>
                  <tr>
                    <th>季度</th>
                    <th class="num">毛利率</th>
                    <th class="num">營益率</th>
                    <th class="num">淨利率</th>
                    <th class="num" title="期末存貨 ÷ 單季營收"><span class="gl-term" data-gl-key="inv_to_rev" tabindex="0" role="button">存貨營收比</span></th>
                    <th class="num" title="應收帳款週轉率（次/季）"><span class="gl-term" data-gl-key="ar_slump" tabindex="0" role="button">應收週轉</span></th>
                    <th class="num">收現天數</th>
                  </tr>
                </thead>
                <tbody>${qRows}</tbody>
              </table>
            </div>
            <div class="fb-note">${arNote}</div>
          </div>

          <div class="val-subcard">
            <div class="val-subtitle">
              <span>含金量、稀釋與負債結構（${esc(fh.bs_yq || s.yq)}）</span>
              ${cfTag}
            </div>
            <div class="fb-kpi-mini-grid">
              <div class="fb-kpi-tile ${ocfCls}">
                <div class="fb-kpi-label"><span class="gl-term" data-gl-key="ocf_cf" tabindex="0" role="button">近 4 季盈餘含金量（OCF/淨利）</span></div>
                <div class="fb-kpi-val">${esc(ocfText)}</div>
                <div class="fb-kpi-sub">10年回測不設硬門檻；&lt;0 且淨利&gt;0 觸發警示</div>
              </div>
              <div class="fb-kpi-tile ${dilCls}">
                <div class="fb-kpi-label"><span class="gl-term" data-gl-key="dil_liq" tabindex="0" role="button">股本膨脹率（1年 / 3年）</span></div>
                <div class="fb-kpi-val">${esc(dilText)}</div>
                <div class="fb-kpi-sub">3年零膨脹 OOS 強勢；3年 &gt;15% 觸發警示</div>
              </div>
              <div class="fb-kpi-tile ${cashCls}">
                <div class="fb-kpi-label"><span class="gl-term" data-gl-key="fin_debt" tabindex="0" role="button">帳上現金 vs 正港金融負債</span></div>
                <div class="fb-kpi-val" style="font-size:13px;">${fmtM(fh.cash_m)} / ${fmtM(fh.fin_debt_m)}</div>
                <div class="fb-kpi-sub">淨現金 ${fmtSignedM(netCash)}（已排除 IFRS 16 租賃負債）</div>
              </div>
              <div class="fb-kpi-tile">
                <div class="fb-kpi-label"><span class="gl-term" data-gl-key="fin_debt" tabindex="0" role="button">總負債比 / 金融債占總資產</span></div>
                <div class="fb-kpi-val">${esc(debtRatioText)} / ${esc(finDebtRatioText)}</div>
                <div class="fb-kpi-sub">營業負債 ${fmtM(fh.op_liab_m)}（應付／預收／租賃等）</div>
              </div>
            </div>
            <div class="val-formula-list">
              <div class="val-formula-row">
                <span>① 近 4 季營業現金流（OCF）</span>
                <strong class="tabular" style="color:${(ocf4 ?? 0) >= 0 ? "var(--g-aa-fg)" : "var(--g-c-fg)"};">${fmtSignedM(ocf4)}</strong>
              </div>
              <div class="val-formula-row">
                <span>② 近 4 季投資現金流（ICF）</span>
                <strong class="tabular">${fmtSignedM(fh.icf_4q_m)}</strong>
              </div>
              <div class="val-formula-row">
                <span>③ 近 4 季自由現金流（FCF = OCF + ICF）</span>
                <strong class="tabular" style="color:${(fcf4 ?? 0) >= 0 ? "var(--g-aa-fg)" : "var(--g-c-fg)"};">${fmtSignedM(fcf4)}</strong>
              </div>
              <div class="val-formula-row">
                <span>④ 近 4 季籌資現金流（FinCF）</span>
                <strong class="tabular">${fmtSignedM(fin4)}</strong>
              </div>
            </div>
          </div>
        </div>
      </div>`;
  }

  function renderStockHealth(s) {
    const container = document.getElementById("health-content");
    const inPk = state.pkIds.includes(s.stock_id);
    const mktLabel = s.market === "twse" ? "上市" : "上櫃";

    if (s.is_financial) {
      container.innerHTML = `
        <div class="card">
          <div class="stock-title-row">
            <span class="stock-code-lg">${esc(s.stock_id)}</span>
            <h1 class="stock-name-lg">${esc(s.name)}</h1>
            <span class="tag">${mktLabel}</span>
            <span class="tag">${esc(s.industry)}</span>
          </div>
          <div class="warning-card" style="margin-top:16px;">
            <strong>不適用六大財務指標評分</strong>
            <span>${esc(s.status_note || "原書明定金融保險業財報結構特殊，無法套用六大財務指標。")}</span>
          </div>
        </div>`;
      return;
    }

    const scoreBoxCls = s.investable ? "pass" : (s.items && Object.values(s.items).some((x) => x.grade === "C") ? "fail" : "");
    const verdict = s.investable
      ? (s.investable_strict ? "通過嚴格門檻（≧3.2）" : "通過值得投資門檻")
      : (s.status === "PARTIAL" ? "資料未齊全（部分計分）" : "未通過三道篩選門檻");

    const g = s.gates || {};
    const revPeriods = s.rev_periods_6 || [];
    const qs = s.quarters_6 || [];
    const q4 = qs.slice(-4);
    const fh = s.financial_health || {};

    // Auxiliary warnings
    const warns = s.aux_warnings || [];
    const warnHtml = warns.length === 0
      ? `<div class="warnings-bar">✓ 原書第 22–23 章與《講堂 × 世界》八項輔助排雷檢核（股本稀釋 / 業外占比 / 無形暴增 / 盈餘含金量 / 應收連降 / 籌資燒錢）目前無異常警示</div>`
      : `<div class="warnings-list">
          ${warns.map((w) => `<div class="warning-card"><strong>⚠ ${esc(w.title)}</strong><span>${esc(w.detail)}</span></div>`).join("")}
        </div>`;

    // 6 Indicator cards
    const indCardsHtml = INDICATOR_META.map((im) => {
      const it = s.items[im.key] || {};
      const isC = it.grade === "C";
      let chartHtml = "";
      if (im.key === "rev_yoy") {
        chartHtml = renderMiniBarSvg(revPeriods.map((p) => p.yoy), revPeriods.map((p) => p.label), "%");
      } else if (im.key === "op_margin") {
        chartHtml = renderMiniBarSvg(q4.map((q) => q.op_margin), q4.map((q) => q.yq), "%");
      } else if (im.key === "ni_yoy") {
        chartHtml = renderMiniBarSvg(q4.map((q) => q.ni_yoy), q4.map((q) => q.yq), "%");
      } else if (im.key === "eps") {
        chartHtml = renderMiniBarSvg(q4.map((q) => q.eps), q4.map((q) => q.yq), "");
      } else if (im.key === "inv_turnover") {
        chartHtml = renderMiniBarSvg(q4.map((q) => q.inv_turnover), q4.map((q) => q.yq), "");
      } else if (im.key === "fcf") {
        chartHtml = renderMiniBarSvg(qs.map((q) => q.fcf_m), qs.map((q) => q.yq), "");
      }

      const ptsText = it.score !== null && it.score !== undefined ? `${it.score} / 4 分` : (it.grade === "不評分" ? "免評（改 5 項平均）" : "缺資料");
      return `
        <article class="ind-card ${isC ? "is-c" : ""}">
          <div class="ind-head">
            <span class="ind-name">${esc(im.name)}</span>
            ${gradeBadge(it.grade)}
          </div>
          <div class="ind-score-row">
            <span class="ind-pts">${esc(ptsText)} · ${esc(im.periodNote)}</span>
            <span class="ind-clause">${esc(it.clause || "")}</span>
          </div>
          ${chartHtml}
          <div class="ind-reason">${esc(it.reason || "—")}</div>
        </article>`;
    }).join("");

    // Industry benchmark comparison bars
    const bench = s.industry_benchmark;
    const benchHtml = bench
      ? `
        <div class="section-note" style="margin-bottom:10px;">
          ${esc(bench.industry)}（共 ${bench.count} 家已計分，合格 ${bench.investable_count} 家 / ${bench.investable_pct}%）<br/>
          產業平均總分 <strong class="tabular">${bench.avg_score.toFixed(2)}</strong>（灰條）vs 個股（深藍標記）
        </div>
        <div class="bench-list">
          ${INDICATOR_META.map((im) => {
            const iv = bench.item_avgs ? bench.item_avgs[im.key] : null;
            const sv = s.items[im.key] ? s.items[im.key].score : null;
            const barW = iv !== null ? Math.min(100, (iv / 4) * 100) : 0;
            const dotPos = sv !== null ? Math.min(100, (sv / 4) * 100) : null;
            return `<div class="bench-row">
              <span>${esc(im.short)}</span>
              <div class="bench-track">
                <div class="bench-ind-bar" style="width:${barW.toFixed(1)}%"></div>
                ${dotPos !== null ? `<div class="bench-stock-dot" style="left:${dotPos.toFixed(1)}%" title="${esc(s.name)}: ${sv} 分"></div>` : ""}
              </div>
              <span class="tabular" style="text-align:right;color:var(--text-muted);">${sv !== null ? sv : "—"} / ${iv !== null ? iv.toFixed(1) : "—"}</span>
            </div>`;
          }).join("")}
        </div>`
      : `<div class="empty-state" style="padding:18px 0;">尚無產業基準資料</div>`;

    // Raw Revenue table
    const revRowsHtml = revPeriods.slice().reverse().map((p) => `
      <tr>
        <td>${esc(p.label)}</td>
        <td class="num">${p.rev_m !== null ? fmtNum(p.rev_m, 1) : "—"}</td>
        <td class="num" style="font-weight:700;color:${p.yoy >= 0 ? "var(--g-aa-fg)" : "var(--g-c-fg)"};">${p.yoy >= 0 ? "+" : ""}${fmtNum(p.yoy, 2)}%</td>
      </tr>`).join("");

    // Raw Quarterly table
    const qRowsHtml = qs.slice().reverse().map((q) => `
      <tr>
        <td>${esc(q.yq)}</td>
        <td class="num">${fmtNum(q.rev_m, 1)}</td>
        <td class="num">${q.gross_margin !== null && q.gross_margin !== undefined ? `${fmtNum(q.gross_margin, 2)}%` : "—"}</td>
        <td class="num">${fmtNum(q.op_margin, 2)}%</td>
        <td class="num" style="color:${(q.ni_yoy ?? 0) >= 0 ? "var(--g-aa-fg)" : "var(--g-c-fg)"};">${q.ni_yoy !== null ? `${q.ni_yoy >= 0 ? "+" : ""}${fmtNum(q.ni_yoy, 1)}%` : "—"}</td>
        <td class="num">${fmtNum(q.eps, 2)}</td>
        <td class="num">${fmtNum(q.inv_turnover, 2)}</td>
        <td class="num">${q.ar_turnover !== null && q.ar_turnover !== undefined ? fmtNum(q.ar_turnover, 2) : "—"}</td>
        <td class="num">${fmtNum(q.ocf_m, 1)}</td>
        <td class="num">${fmtNum(q.icf_m, 1)}</td>
        <td class="num" style="font-weight:700;color:${(q.fcf_m ?? 0) >= 0 ? "var(--g-aa-fg)" : "var(--g-c-fg)"};">${fmtNum(q.fcf_m, 1)}</td>
        <td class="num">${q.fincf_m !== null && q.fincf_m !== undefined ? fmtNum(q.fincf_m, 1) : "—"}</td>
      </tr>`).join("");

    const lvHero = computeLiveValuation(s);

    container.innerHTML = `
      <div class="card">
        <div class="hero-grid">
          <div>
            <div class="stock-title-row">
              <span class="stock-code-lg">${esc(s.stock_id)}</span>
              <h1 class="stock-name-lg">${esc(s.name)}</h1>
              <span class="tag">${mktLabel}</span>
              <span class="tag">${esc(s.industry)}</span>
              ${s.is_ky ? `<span class="tag tag-ky gl-clickable" data-gl-key="special_tags" tabindex="0" role="button" title="點擊查看解釋">KY 股</span>` : ""}
              ${s.is_construction ? `<span class="tag tag-const gl-clickable" data-gl-key="special_tags" tabindex="0" role="button" title="點擊查看解釋">營建業（完工波動）</span>` : ""}
              ${s.active_indicators === 5 ? `<span class="tag gl-clickable" data-gl-key="inv_exempt" tabindex="0" role="button" title="點擊查看解釋">5 項平均（免評存貨）</span>` : ""}
              ${s.in_review_band ? `<span class="tag tag-warn gl-clickable" data-gl-key="gates" tabindex="0" role="button" title="點擊查看解釋">2.8–3.2 臨界複核區</span>` : ""}
              ${fh.listing_years !== null && fh.listing_years !== undefined && fh.listing_years < 2.0 ? `<span class="tag tag-warn gl-clickable" data-gl-key="vetoed" tabindex="0" role="button" title="10年回測顯示樣本內新掛牌未滿2年股較弱勢（點擊查看解釋）">新掛牌 ${fh.listing_years.toFixed(1)} 年</span>` : ""}
              <span id="hero-sweet-slot">${lvHero && lvHero.sweetSpot && !lvHero.isCustom ? `<span class="tag tag-pass gl-clickable" data-gl-key="sweet_spot" tabindex="0" role="button" title="格局≧3.0 ＋ 高把握度 ＋ 距低點L≧-20%且低於中線M（點擊查看解釋）">★ 雙軸甜蜜點（${lvHero.targetYear}E）</span>` : ""}</span>
            </div>

            <div class="stock-metrics-row">
              <div>
                <div class="mini-stat-label">最新收盤價</div>
                <div class="mini-stat-val">${fmtPrice(s.close_price)}</div>
              </div>
              <div>
                <div class="mini-stat-label">市值 / 20日均量</div>
                <div class="mini-stat-val" style="font-size:14.5px;padding-top:2px;">${fh.market_cap_yi !== null && fh.market_cap_yi !== undefined ? `${fmtNum(fh.market_cap_yi, 1)}億` : "—"} / ${fh.avg_vol_20d_lots !== null && fh.avg_vol_20d_lots !== undefined ? `${fmtNum(fh.avg_vol_20d_lots, 0)}張` : "—"}</div>
              </div>
              <div>
                <div class="mini-stat-label">近四季 EPS</div>
                <div class="mini-stat-val">${fmtNum(s.eps_ttm, 2)} 元</div>
              </div>
              <div>
                <div class="mini-stat-label"><span class="gl-term" data-gl-key="pe_ttm_fwd" tabindex="0" role="button">本益比（輔助）</span></div>
                <div class="mini-stat-val">${s.pe_ttm !== null ? `${fmtNum(s.pe_ttm, 1)}x` : "—"}</div>
              </div>
              ${lvHero ? `
              <div>
                <div id="hero-est-eps-label" class="mini-stat-label"><span class="gl-term" data-gl-key="dual_horizon" tabindex="0" role="button">預估 ${lvHero.targetYear}E EPS / PE</span></div>
                <div id="hero-est-eps-val" class="mini-stat-val">${fmtNum(lvHero.estEps, 2)} 元 / ${lvHero.forwardPe !== null ? `${fmtNum(lvHero.forwardPe, 1)}x` : "—"}</div>
              </div>
              <div>
                <div class="mini-stat-label"><span class="gl-term" data-gl-key="lmh_dist" tabindex="0" role="button">現價位置（L～H）</span></div>
                <div id="hero-zone-val" class="mini-stat-val" style="padding-top:2px;">${valZoneBadge(lvHero.zone, lvHero.zoneLabel, lvHero.distLPct, lvHero.distHPct)}</div>
              </div>` : ""}
              <div>
                <div class="mini-stat-label">資料基準</div>
                <div class="mini-stat-val" style="font-size:13.5px;padding-top:3px;">${esc(s.ym)} 營收 / ${esc(s.yq)} 財報</div>
              </div>
              <div style="margin-left:auto;align-self:center;">
                <button id="health-add-pk-btn" class="btn ${inPk ? "btn-gold" : "btn-primary"} btn-sm" type="button">
                  ${inPk ? "✓ 已在 PK 清單（前往比對）" : "+ 加入多檔 PK"}
                </button>
              </div>
            </div>
          </div>

          <div class="score-box ${scoreBoxCls}">
            <div>
              <div class="score-label">綜合平均分數（${s.active_indicators || 6} 項）</div>
              <div class="score-delta">${esc(verdict)}</div>
            </div>
            <div>
              <div class="score-big">${s.avg_score !== null ? s.avg_score.toFixed(2) : "—"}</div>
              <div class="score-delta">較上期營收 ${fmtDelta(s.score_delta)}</div>
              ${s.qoq_delta !== null && s.qoq_delta !== undefined ? `<div class="score-delta" style="margin-top:2px;">較上季財報 ${fmtDelta(s.qoq_delta)}</div>` : ""}
            </div>
          </div>
        </div>

        <div class="gates-grid">
          <div class="gate-item ${g.score_ge_30 ? "ok" : "bad"}">
            <span class="gate-name gl-term" data-gl-key="gates" tabindex="0" role="button">門檻 1：平均總分 ≧ 3.00</span>
            <span class="gate-status">${g.score_ge_30 ? "✓ 通過" : "✕ 未達標"}</span>
          </div>
          <div class="gate-item ${g.no_zero_item ? "ok" : "bad"}">
            <span class="gate-name gl-term" data-gl-key="gates" tabindex="0" role="button">門檻 2：無任一單項 C（0 分）</span>
            <span class="gate-status">${g.no_zero_item ? "✓ 通過" : "✕ 觸發否決"}</span>
          </div>
          <div class="gate-item ${g.no_drop_03 ? "ok" : "bad"}">
            <span class="gate-name gl-term" data-gl-key="gates" tabindex="0" role="button">門檻 3：未較上期退步 ≧ 0.30</span>
            <span class="gate-status">${g.no_drop_03 ? "✓ 通過" : `✕ 退步 ${fmtNum(s.score_delta, 2)}`}</span>
          </div>
        </div>

        ${warnHtml}
      </div>

      ${(s.history && s.history.length) ? `<div id="health-history-card" class="card history-card">${renderHistorySection(s, state.historyMode)}</div>` : ""}

      <div style="margin-top:16px;" class="indicators-grid">
        ${indCardsHtml}
      </div>

      ${s.valuation ? `<div id="health-valuation-card" class="card val-card">${renderValuationSection(s)}</div>` : ""}

      ${renderFreedomBooksSection(s)}

      <div class="card" style="margin-top:16px;">
        <div class="section-title">
          <span>同業基準對照（Ch.27）</span>
        </div>
        ${benchHtml}
      </div>

      <div class="card" style="margin-top:16px;">
        <div class="section-title">
          <span>原始財務數據核對（MOPS 官方來源）</span>
          <span class="section-note">現金流／營收單位：百萬元</span>
        </div>
        <div class="two-col-split" style="margin-top:0;">
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>營收期別</th><th class="num">營收(百萬)</th><th class="num">年增率</th></tr></thead>
              <tbody>${revRowsHtml}</tbody>
            </table>
          </div>
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>季度</th><th class="num">營收</th><th class="num">毛利率</th><th class="num">營益率</th><th class="num">淨利YoY</th>
                  <th class="num">EPS</th><th class="num">存貨週轉</th><th class="num">應收週轉</th><th class="num">營業CF</th><th class="num">投資CF</th><th class="num">自由CF</th><th class="num">籌資CF</th>
                </tr>
              </thead>
              <tbody>${qRowsHtml}</tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    const bindHistoryToggle = () => {
      const card = document.getElementById("health-history-card");
      if (!card) return;
      card.querySelectorAll("[data-hist-mode]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const nextMode = btn.getAttribute("data-hist-mode");
          if (nextMode === state.historyMode) return;
          state.historyMode = nextMode;
          card.innerHTML = renderHistorySection(s, state.historyMode);
          bindHistoryToggle();
        });
      });
    };
    bindHistoryToggle();

    const bindValuationControls = () => {
      const vCard = document.getElementById("health-valuation-card");
      if (!vCard) return;

      const cleanEmptyCustom = () => {
        const obj = state.valCustomByStock[s.stock_id];
        if (obj && Object.keys(obj).length === 0) {
          delete state.valCustomByStock[s.stock_id];
        }
      };

      const rerenderVal = () => {
        vCard.innerHTML = renderValuationSection(s);
        const lvNow = computeLiveValuation(s);
        const sweetSlot = document.getElementById("hero-sweet-slot");
        if (sweetSlot) {
          sweetSlot.innerHTML = lvNow && lvNow.sweetSpot && !lvNow.isCustom
            ? `<span class="tag tag-pass gl-clickable" data-gl-key="sweet_spot" tabindex="0" role="button" title="格局≧3.0 ＋ 高把握度 ＋ 距低點L≧-20%且低於中線M（點擊查看解釋）">★ 雙軸甜蜜點（${lvNow.targetYear}E）</span>`
            : "";
        }
        if (lvNow) {
          const lblEl = document.getElementById("hero-est-eps-label");
          const valEl = document.getElementById("hero-est-eps-val");
          const zoneEl = document.getElementById("hero-zone-val");
          if (lblEl) lblEl.innerHTML = `<span class="gl-term" data-gl-key="dual_horizon" tabindex="0" role="button">預估 ${lvNow.targetYear}E EPS / PE</span>`;
          if (valEl) valEl.textContent = `${fmtNum(lvNow.estEps, 2)} 元 / ${lvNow.forwardPe !== null ? `${fmtNum(lvNow.forwardPe, 1)}x` : "—"}`;
          if (zoneEl) zoneEl.innerHTML = valZoneBadge(lvNow.zone, lvNow.zoneLabel, lvNow.distLPct, lvNow.distHPct);
        }
        syncGlobalHorizonUi();
        bindValuationControls();
      };

      vCard.querySelectorAll("[data-val-horizon]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const nextH = btn.getAttribute("data-val-horizon");
          if (nextH === state.valHorizon) return;
          state.valHorizon = nextH;
          if (state.valCustomByStock[s.stock_id]) {
            delete state.valCustomByStock[s.stock_id].revYoy;
            cleanEmptyCustom();
          }
          rerenderVal();
        });
      });

      vCard.querySelectorAll("[data-val-pewin]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (btn.disabled) return;
          const nextW = btn.getAttribute("data-val-pewin");
          if (nextW === state.valPeWindow) return;
          state.valPeWindow = nextW;
          if (state.valCustomByStock[s.stock_id]) {
            delete state.valCustomByStock[s.stock_id].peLow;
            delete state.valCustomByStock[s.stock_id].peHigh;
            cleanEmptyCustom();
          }
          rerenderVal();
        });
      });

      vCard.querySelectorAll("[data-val-hist-mode]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const nextM = btn.getAttribute("data-val-hist-mode");
          if (nextM === state.valHistoryMode) return;
          state.valHistoryMode = nextM;
          rerenderVal();
        });
      });

      const resetBtn = vCard.querySelector("#val-reset-custom-btn");
      if (resetBtn) {
        resetBtn.addEventListener("click", () => {
          delete state.valCustomByStock[s.stock_id];
          rerenderVal();
        });
      }

      const tunerMap = [
        ["#vt-revyoy", "revYoy", -95, 500],
        ["#vt-nm", "netMargin", -200, 100],
        ["#vt-dil", "dilutionPct", -50, 200],
        ["#vt-pel", "peLow", 0.5, 200],
        ["#vt-peh", "peHigh", 1.0, 300],
      ];
      tunerMap.forEach(([sel, prop, minV, maxV]) => {
        const inp = vCard.querySelector(sel);
        if (!inp) return;
        inp.addEventListener("change", () => {
          const num = parseFloat(inp.value);
          if (!Number.isFinite(num)) {
            rerenderVal();
            return;
          }
          const clamped = Math.max(minV, Math.min(maxV, num));
          state.valCustomByStock[s.stock_id] = {
            ...(state.valCustomByStock[s.stock_id] || {}),
            [prop]: Number(clamped.toFixed(2)),
          };
          rerenderVal();
        });
      });
    };
    bindValuationControls();

    document.getElementById("health-add-pk-btn").addEventListener("click", () => {
      if (state.pkIds.includes(s.stock_id)) {
        switchTab("pk");
      } else {
        addToPk(s.stock_id);
        renderStockHealth(s);
      }
    });
  }

  // ==================== Search Autocomplete ====================
  function setupSearchAutocomplete() {
    const input = document.getElementById("health-search-input");
    const list = document.getElementById("health-autocomplete");
    const btn = document.getElementById("health-search-btn");
    let timer = null;

    const close = () => {
      list.classList.remove("open");
      state.acIndex = -1;
    };

    async function query(q) {
      try {
        const r = await fetch(`/api/search?q=${encodeURIComponent(q)}&limit=12`);
        const data = await r.json();
        state.acResults = data.results || [];
        if (!state.acResults.length) {
          list.innerHTML = `<div class="ac-item" style="color:var(--text-muted);cursor:default;">找不到符合的台股</div>`;
        } else {
          list.innerHTML = state.acResults.map((it, idx) => `
            <div class="ac-item" data-idx="${idx}" data-sid="${esc(it.stock_id)}">
              <div class="ac-left">
                <span class="ac-code">${esc(it.stock_id)}</span>
                <strong>${esc(it.name)}</strong>
                <span class="ac-ind">${esc(it.industry)}</span>
              </div>
              <span class="tabular" style="font-size:12px;font-weight:700;color:${it.investable ? "var(--g-aa-fg)" : "var(--text-muted)"};">
                ${it.is_financial ? "金融免評" : (it.avg_score !== null ? `${it.avg_score.toFixed(2)} 分` : "—")}
              </span>
            </div>`).join("");
        }
        list.classList.add("open");
      } catch {}
    }

    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => query(input.value.trim()), 150);
    });

    input.addEventListener("focus", () => {
      if (!list.classList.contains("open")) query(input.value.trim());
    });

    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        state.acIndex = Math.min(state.acIndex + 1, state.acResults.length - 1);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        state.acIndex = Math.max(state.acIndex - 1, -1);
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (state.acIndex >= 0 && state.acResults[state.acIndex]) {
          const sid = state.acResults[state.acIndex].stock_id;
          input.value = "";
          close();
          loadStockHealth(sid);
        } else if (input.value.trim()) {
          handleDirectSearch();
        }
        return;
      } else if (e.key === "Escape") {
        close();
        return;
      }
      list.querySelectorAll(".ac-item").forEach((el, idx) => {
        el.classList.toggle("selected", idx === state.acIndex);
      });
    });

    list.addEventListener("click", (e) => {
      const item = e.target.closest(".ac-item[data-sid]");
      if (!item) return;
      input.value = "";
      close();
      loadStockHealth(item.dataset.sid);
    });

    document.addEventListener("click", (e) => {
      if (!e.target.closest(".search-input-group")) close();
    });

    async function handleDirectSearch() {
      const val = input.value.trim();
      if (!val) return;
      const r = await fetch(`/api/search?q=${encodeURIComponent(val)}&limit=1`);
      const data = await r.json();
      close();
      if (data.results && data.results.length) {
        input.value = "";
        loadStockHealth(data.results[0].stock_id);
      } else {
        showToast(`找不到「${val}」`);
      }
    }

    btn.addEventListener("click", handleDirectSearch);

    document.querySelectorAll("[data-quick-stock]").forEach((el) => {
      el.addEventListener("click", () => loadStockHealth(el.dataset.quickStock));
    });
  }

  // ==================== TAB 2: Multi-Stock PK & Photo OCR ====================
  function renderSavedWatchlists() {
    const box = document.getElementById("saved-watchlists-container");
    box.innerHTML = state.savedWatchlists.map((wl, i) => `
      <span class="chip-btn" style="display:inline-flex;align-items:center;gap:4px;padding-right:6px;">
        <span data-load-wl="${i}" style="cursor:pointer;">${esc(wl.name)} (${wl.ids.length})</span>
        <span data-del-wl="${i}" title="刪除" style="cursor:pointer;color:var(--text-light);font-weight:700;padding-left:3px;">×</span>
      </span>`).join("");

    box.querySelectorAll("[data-load-wl]").forEach((el) => {
      el.addEventListener("click", () => {
        const idx = Number(el.dataset.loadWl);
        state.pkIds = [...state.savedWatchlists[idx].ids];
        saveJson(LS_PK_KEY, state.pkIds);
        updatePkBadge();
        loadPkComparison();
        showToast(`已載入「${state.savedWatchlists[idx].name}」`);
      });
    });

    box.querySelectorAll("[data-del-wl]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        const idx = Number(el.dataset.delWl);
        const nm = state.savedWatchlists[idx].name;
        state.savedWatchlists.splice(idx, 1);
        saveJson(LS_WL_KEY, state.savedWatchlists);
        renderSavedWatchlists();
        showToast(`已刪除「${nm}」`);
      });
    });
  }

  async function parseAndApplyText(replaceMode) {
    const ta = document.getElementById("pk-text-input");
    const txt = ta.value.trim();
    if (!txt) {
      showToast("請先輸入股票代號或名稱");
      return;
    }
    const r = await fetch("/api/parse-text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: txt }),
    });
    const data = await r.json();
    const ids = (data.matched || []).map((m) => m.stock_id);
    if (!ids.length) {
      showToast("未識別出有效的台股代號或名稱");
      return;
    }
    if (replaceMode) {
      state.pkIds = ids;
    } else {
      ids.forEach((id) => {
        if (!state.pkIds.includes(id)) state.pkIds.push(id);
      });
    }
    saveJson(LS_PK_KEY, state.pkIds);
    updatePkBadge();
    ta.value = "";
    loadPkComparison();
    const missNote = data.unmatched && data.unmatched.length ? `（略過無法辨識：${data.unmatched.slice(0, 5).join(", ")}）` : "";
    showToast(`已加入 ${ids.length} 檔標的 ${missNote}`);
  }

  function setupOcrUpload() {
    const zone = document.getElementById("ocr-upload-zone");
    const fileInput = document.getElementById("ocr-file-input");
    const resultArea = document.getElementById("ocr-result-area");

    zone.addEventListener("click", () => fileInput.click());
    zone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fileInput.click();
      }
    });

    zone.addEventListener("dragover", (e) => {
      e.preventDefault();
      zone.classList.add("dragover");
    });
    zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
    zone.addEventListener("drop", (e) => {
      e.preventDefault();
      zone.classList.remove("dragover");
      const file = e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) handleImageFile(file);
    });

    fileInput.addEventListener("change", () => {
      const file = fileInput.files && fileInput.files[0];
      if (file) handleImageFile(file);
      fileInput.value = "";
    });

    async function handleImageFile(file) {
      const previewUrl = URL.createObjectURL(file);
      resultArea.classList.remove("hidden");
      resultArea.innerHTML = `
        <div class="ocr-flex">
          <img class="ocr-preview-img" src="${previewUrl}" alt="上傳預覽" />
          <div style="flex:1;min-width:200px;">
            <div style="display:flex;align-items:center;gap:8px;font-weight:700;color:var(--navy);">
              <span class="spinner"></span> 正在本機辨識圖片中的台股清單…
            </div>
            <div class="section-note" style="margin-top:4px;">檔案：${esc(file.name)}（將自動過濾同列股價、漲跌幅與成交量數字）</div>
          </div>
        </div>`;

      const fd = new FormData();
      fd.append("file", file);
      try {
        const r = await fetch("/api/extract-stocks", { method: "POST", body: fd });
        const data = await r.json();
        if (!r.ok) {
          throw new Error(data.detail || "辨識失敗");
        }
        state.ocrDraft = { previewUrl, data, items: [...(data.matched || [])] };
        renderOcrDraft();
      } catch (err) {
        resultArea.innerHTML = `<div style="color:var(--g-c-fg);font-weight:600;">圖片辨識失敗：${esc(err.message)}</div>`;
      }
    }

    function renderOcrDraft() {
      const d = state.ocrDraft;
      if (!d) {
        resultArea.classList.add("hidden");
        return;
      }
      const matchBadge = (by) => {
        if (by === "name+code") return "股名+代號";
        if (by === "name") return "股名";
        return "代號";
      };
      const chipsHtml = d.items.length
        ? d.items.map((it, i) => `
          <span class="ocr-chip">
            <strong class="tabular">${esc(it.stock_id)}</strong>
            <span>${esc(it.name)}</span>
            <span class="tag" style="font-size:10px;padding:1px 4px;">${matchBadge(it.matched_by)}</span>
            ${it.avg_score !== null && it.avg_score !== undefined ? `<span class="tabular" style="font-size:11px;color:${it.investable ? "var(--g-aa-fg)" : "var(--text-muted)"};">${it.avg_score.toFixed(2)}</span>` : ""}
            <button type="button" data-ocr-rm="${i}" title="移除">×</button>
          </span>`).join("")
        : `<div class="section-note" style="color:var(--g-c-fg);">未在這張圖片中辨識到台股代號或名稱，請確認文字是否清晰或展開下方原始文字檢查。</div>`;

      const rawLines = (d.data.ocr_lines || []).join("\n");
      resultArea.innerHTML = `
        <div class="ocr-flex">
          <img class="ocr-preview-img" src="${d.previewUrl}" alt="上傳截圖預覽" />
          <div style="flex:1;min-width:220px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <strong style="color:var(--navy);">辨識完成：找到 ${d.items.length} 檔候選股</strong>
              <span class="section-note tabular">耗時 ${(d.data.duration_ms / 1000).toFixed(2)} 秒 · 可先剔除誤判項目</span>
            </div>
            <div class="ocr-chips">${chipsHtml}</div>
            <div class="row-actions">
              <button id="ocr-append-btn" class="btn btn-primary btn-sm" type="button" ${d.items.length ? "" : "disabled"}>加入 PK 清單</button>
              <button id="ocr-replace-btn" class="btn btn-gold btn-sm" type="button" ${d.items.length ? "" : "disabled"}>取代目前清單並 PK</button>
              <button id="ocr-dismiss-btn" class="btn btn-sm" type="button">關閉</button>
            </div>
            <details class="ocr-raw-details">
              <summary style="cursor:pointer;">檢視 OCR 原始偵測文字（共 ${(d.data.ocr_lines || []).length} 列）</summary>
              <pre>${esc(rawLines || "（無文字）")}</pre>
            </details>
          </div>
        </div>`;

      resultArea.querySelectorAll("[data-ocr-rm]").forEach((btn) => {
        btn.addEventListener("click", () => {
          d.items.splice(Number(btn.dataset.ocrRm), 1);
          renderOcrDraft();
        });
      });

      const appendBtn = document.getElementById("ocr-append-btn");
      if (appendBtn) {
        appendBtn.addEventListener("click", () => {
          d.items.forEach((it) => {
            if (!state.pkIds.includes(it.stock_id)) state.pkIds.push(it.stock_id);
          });
          saveJson(LS_PK_KEY, state.pkIds);
          updatePkBadge();
          loadPkComparison();
          showToast(`已從圖片加入 ${d.items.length} 檔標的`);
        });
      }

      const replaceBtn = document.getElementById("ocr-replace-btn");
      if (replaceBtn) {
        replaceBtn.addEventListener("click", () => {
          state.pkIds = d.items.map((it) => it.stock_id);
          saveJson(LS_PK_KEY, state.pkIds);
          updatePkBadge();
          loadPkComparison();
          showToast(`已更新 PK 清單為辨識出的 ${d.items.length} 檔標的`);
        });
      }

      document.getElementById("ocr-dismiss-btn").addEventListener("click", () => {
        state.ocrDraft = null;
        resultArea.classList.add("hidden");
      });
    }
  }

  async function loadPkComparison() {
    const area = document.getElementById("pk-results-area");
    if (!state.pkIds.length) {
      area.innerHTML = `<div class="card empty-state">目前 PK 清單是空的。請從上方輸入代號、選擇快速組合，或拍照上傳股票截圖。</div>`;
      return;
    }
    area.innerHTML = `<div class="card empty-state"><span class="spinner"></span> 正在比對 ${state.pkIds.length} 檔候選股…</div>`;

    try {
      const r = await fetch("/api/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stock_ids: state.pkIds }),
      });
      const data = await r.json();
      renderPkComparison(data);
    } catch (e) {
      area.innerHTML = `<div class="card empty-state">比對失敗：${esc(e.message)}</div>`;
    }
  }

  function renderPkComparison(data) {
    state.lastPkData = data;
    const area = document.getElementById("pk-results-area");
    const recs = data.records || [];
    const bestBy = data.best_by_item || {};
    const topPick = recs.find((r) => r.investable);
    const { currYr, nextYr, activeYr } = getHorizonYears();
    const isNext = state.valHorizon === "next";
    const getHz = (r) => {
      const v = r.valuation || {};
      const hd = (isNext ? v.next_horizon : v.curr_horizon) || {};
      if (isNext) {
        return {
          year: hd.year ?? nextYr,
          est_eps: hd.est_eps ?? null,
          forward_pe: hd.forward_pe ?? null,
          zone: hd.zone || "NA",
          zone_label: hd.zone_label || "—",
          dist_l_pct: hd.dist_l_pct ?? null,
          dist_h_pct: hd.dist_h_pct ?? null,
          sweet_spot: !!hd.sweet_spot,
        };
      }
      return {
        year: hd.year ?? currYr,
        est_eps: hd.est_eps ?? null,
        forward_pe: hd.forward_pe ?? null,
        zone: hd.zone || v.zone || "NA",
        zone_label: hd.zone_label || v.zone_label || "—",
        dist_l_pct: ("dist_l_pct" in hd ? hd.dist_l_pct : v.dist_l_pct) ?? null,
        dist_h_pct: ("dist_h_pct" in hd ? hd.dist_h_pct : v.dist_h_pct) ?? null,
        sweet_spot: !!("sweet_spot" in hd ? hd.sweet_spot : v.sweet_spot),
      };
    };

    const groupBars = INDICATOR_META.map((im) => {
      const gv = data.group_item_avgs ? data.group_item_avgs[im.key] : null;
      return `<div class="tag tabular">${esc(im.short)}均值 ${gv !== null ? gv.toFixed(2) : "—"}</div>`;
    }).join("");

    const rowsHtml = recs.map((r, idx) => {
      const isFin = r.is_financial;
      const rank = idx + 1;
      const hz = getHz(r);
      const gateTag = isFin
        ? `<span class="tag">金融免評</span>`
        : (r.investable
          ? `<span class="tag tag-pass">通過門檻</span>`
          : (r.status === "PARTIAL"
            ? `<span class="tag">資料不足</span>`
            : `<span class="tag tag-fail">${!r.gates.no_zero_item ? "含0分" : (!r.gates.no_drop_03 ? "退步≧0.3" : "未達3.0")}</span>`));

      const gradeCells = INDICATOR_META.map((im) => {
        if (isFin) return `<td class="center">—</td>`;
        const it = r.items ? r.items[im.key] : {};
        const isBest = it.score !== null && bestBy[im.key] !== null && it.score === bestBy[im.key] && data.scored_count > 1;
        return `<td class="center ${isBest ? "best-cell" : ""}" title="${esc(it.reason || "")}">${gradeBadge(it.grade)}</td>`;
      }).join("");

      const warnCnt = (r.aux_warnings || []).length;
      const warnCell = warnCnt > 0 ? `<span class="tag tag-warn">⚠ ${warnCnt}</span>` : `<span style="color:var(--g-aa-fg);font-size:12px;">✓ 無</span>`;

      return `
        <tr>
          <td class="sticky-col">
            <div style="display:flex;align-items:center;gap:6px;">
              <span class="tabular" style="font-size:12px;color:var(--text-light);min-width:18px;">#${rank}</span>
              <button class="stock-link-btn" data-open-health="${esc(r.stock_id)}" type="button">
                <strong>${esc(r.stock_id)} ${esc(r.name)}</strong>
              </button>
              ${hz.sweet_spot ? `<span class="tag tag-pass" style="font-size:10px;padding:0 4px;" title="雙軸甜蜜點（${hz.year}E）：格局≧3.0＋高把握度＋距低點L≧-20%且低於中線M">★</span>` : ""}
            </div>
            <div style="font-size:11px;color:var(--text-muted);padding-left:24px;">${esc(r.industry)}${r.active_indicators === 5 ? " · 5項" : ""}</div>
          </td>
          <td class="num">${fmtPrice(r.close_price)}</td>
          <td class="num">${r.pe_ttm !== null ? `${fmtNum(r.pe_ttm, 1)}x` : "—"}</td>
          <td class="num" title="${hz.est_eps !== null && hz.est_eps !== undefined ? `${hz.year}E EPS ${fmtNum(hz.est_eps, 2)}元` : ""}">${hz.forward_pe !== null && hz.forward_pe !== undefined ? `${fmtNum(hz.forward_pe, 1)}x` : "—"}</td>
          <td class="center">${isFin ? "—" : valZoneBadge(hz.zone, hz.zone_label, hz.dist_l_pct, hz.dist_h_pct)}</td>
          <td class="num" style="font-size:15px;font-weight:800;color:${r.investable ? "var(--g-aa-fg)" : "var(--navy)"};">
            ${r.avg_score !== null ? r.avg_score.toFixed(2) : "—"}
          </td>
          <td class="num">${fmtDelta(r.score_delta)}</td>
          ${gradeCells}
          <td class="center">${gateTag}</td>
          <td class="center">${warnCell}</td>
          <td class="center">
            <button class="btn-danger-ghost" data-pk-rm="${esc(r.stock_id)}" type="button" title="從 PK 移除">×</button>
          </td>
        </tr>`;
    }).join("");

    // Mobile card view
    const mobileCardsHtml = recs.map((r, idx) => {
      const hz = getHz(r);
      const gateTag = r.is_financial
        ? `<span class="tag">金融免評</span>`
        : (r.investable
          ? `<span class="tag tag-pass">通過門檻</span>`
          : `<span class="tag tag-fail">${r.status === "PARTIAL" ? "資料不足" : (!r.gates.no_zero_item ? "含0分" : (!r.gates.no_drop_03 ? "退步≧0.3" : "未達3.0"))}</span>`);
      return `
        <div class="pk-mobile-card">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
            <div>
              <button class="stock-link-btn" data-open-health="${esc(r.stock_id)}" type="button">
                <strong style="font-size:15px;">#${idx + 1} ${esc(r.stock_id)} ${esc(r.name)}</strong>
              </button>
              <div style="font-size:11.5px;color:var(--text-muted);margin-top:2px;">
                ${esc(r.industry)} · 股價 ${fmtPrice(r.close_price)} · P/E ${r.pe_ttm !== null ? `${fmtNum(r.pe_ttm, 1)}x` : "—"} · ${hz.year}E PE ${hz.forward_pe !== null && hz.forward_pe !== undefined ? `${fmtNum(hz.forward_pe, 1)}x` : "—"}
              </div>
            </div>
            <div style="text-align:right;">
              <div class="tabular" style="font-size:22px;font-weight:800;line-height:1;color:${r.investable ? "var(--g-aa-fg)" : "var(--navy)"};">
                ${r.avg_score !== null ? r.avg_score.toFixed(2) : "—"}
              </div>
              <div style="font-size:11px;margin-top:2px;">${fmtDelta(r.score_delta)}</div>
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">
            ${gateTag}
            ${r.is_financial ? "" : valZoneBadge(hz.zone, hz.zone_label, hz.dist_l_pct, hz.dist_h_pct)}
            ${hz.sweet_spot ? `<span class="tag tag-pass">★ 雙軸甜蜜點（${hz.year}E）</span>` : ""}
            ${(r.aux_warnings || []).length ? `<span class="tag tag-warn">⚠ ${r.aux_warnings.length} 項輔助警示</span>` : ""}
          </div>
          ${r.is_financial ? "" : `
            <div class="pk-mobile-grades">
              ${INDICATOR_META.map((im) => {
                const it = r.items ? r.items[im.key] : {};
                return `<div class="pk-mg-item"><div>${esc(im.short)}</div>${gradeBadge(it.grade)}</div>`;
              }).join("")}
            </div>`}
          <div class="row-actions" style="margin-top:10px;justify-content:flex-end;">
            <button class="btn btn-sm" data-open-health="${esc(r.stock_id)}" type="button">完整健診</button>
            <button class="btn-danger-ghost btn-sm" data-pk-rm="${esc(r.stock_id)}" type="button">移除</button>
          </div>
        </div>`;
    }).join("");

    const topHz = topPick ? getHz(topPick) : null;

    area.innerHTML = `
      <div class="pk-summary-grid">
        <div class="kpi-tile">
          <div class="kpi-label">PK 候選檔數</div>
          <div class="kpi-val">${data.count}</div>
          <div class="kpi-sub">完整計分 ${data.scored_count} 檔</div>
        </div>
        <div class="kpi-tile">
          <div class="kpi-label">通過三道門檻</div>
          <div class="kpi-val" style="color:var(--g-aa-fg);">${data.investable_count}</div>
          <div class="kpi-sub">≧ 3.0 · 無 0 分 · 未退步 ≧ 0.3</div>
        </div>
        <div class="kpi-tile">
          <div class="kpi-label">族群平均總分（Ch.27）</div>
          <div class="kpi-val">${data.group_avg_score !== null ? data.group_avg_score.toFixed(2) : "—"}</div>
          <div class="kpi-sub">全市場均值 ${state.meta ? state.meta.summary.market_mean_score.toFixed(2) : "—"}</div>
        </div>
        <div class="kpi-tile">
          <div class="kpi-label">首選標的（基本面最強）</div>
          <div class="kpi-val" style="font-size:17px;padding-top:4px;">
            ${topPick ? `${esc(topPick.stock_id)} ${esc(topPick.name)}` : "無合格標的"}
          </div>
          <div class="kpi-sub">${topPick ? `總分 ${topPick.avg_score.toFixed(2)} · ${topHz.year}E PE ${topHz.forward_pe !== null ? `${fmtNum(topHz.forward_pe, 1)}x` : (topPick.pe_ttm !== null ? `${fmtNum(topPick.pe_ttm, 1)}x` : "—")}` : "均未通過三道門檻"}</div>
        </div>
      </div>

      <div class="card">
        <div class="section-title">
          <span>PK 橫向對比矩陣（依合格狀態與總分排序）</span>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            <div class="history-toggle" role="group" aria-label="PK 估值年度切換">
              <button type="button" class="history-toggle-btn ${!isNext ? "active" : ""}" data-pk-horizon="curr">${currYr}E 全年預估</button>
              <button type="button" class="history-toggle-btn ${isNext ? "active" : ""}" data-pk-horizon="next">${nextYr}E 明年展望</button>
            </div>
            <div style="display:flex;gap:5px;flex-wrap:wrap;">${groupBars}</div>
          </div>
        </div>
        <div class="section-note" style="margin:-6px 0 10px;">
          金框標記為該項指標群組最高分；點擊股票代號／名稱即可開啟單股深度健診、預估 EPS 評價與原始財報表。
        </div>

        <div class="pk-table-desktop table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th class="sticky-col">排名 / 標的</th>
                <th class="num">股價</th>
                <th class="num">本益比</th>
                <th class="num" title="依 ${activeYr}E 預估全年 EPS 計算之預估本益比">預估PE (${activeYr}E)</th>
                <th class="center" title="直接對照 ${activeYr}E 合理低點 L、中線 M 與高點 H 的現價位置">現價位置</th>
                <th class="num">平均分</th>
                <th class="num">較上期</th>
                <th class="center">營收</th>
                <th class="center">營益</th>
                <th class="center">淨利</th>
                <th class="center">EPS</th>
                <th class="center">存貨</th>
                <th class="center">FCF</th>
                <th class="center">篩選門檻</th>
                <th class="center">輔助排雷</th>
                <th class="center">移除</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>

        <div class="pk-cards-mobile">${mobileCardsHtml}</div>
      </div>
    `;

    area.querySelectorAll("[data-pk-horizon]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextH = btn.dataset.pkHorizon;
        if (nextH === state.valHorizon) return;
        state.valHorizon = nextH;
        syncGlobalHorizonUi();
        renderPkComparison(data);
      });
    });

    area.querySelectorAll("[data-open-health]").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchTab("health");
        loadStockHealth(btn.dataset.openHealth);
      });
    });

    area.querySelectorAll("[data-pk-rm]").forEach((btn) => {
      btn.addEventListener("click", () => removeFromPk(btn.dataset.pkRm));
    });
  }

  function setupPkControls() {
    document.getElementById("pk-add-text-btn").addEventListener("click", () => parseAndApplyText(false));
    document.getElementById("pk-replace-text-btn").addEventListener("click", () => parseAndApplyText(true));
    document.getElementById("pk-clear-btn").addEventListener("click", () => {
      state.pkIds = [];
      saveJson(LS_PK_KEY, state.pkIds);
      updatePkBadge();
      loadPkComparison();
    });

    document.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.pkIds = [...PRESETS[btn.dataset.preset]];
        saveJson(LS_PK_KEY, state.pkIds);
        updatePkBadge();
        loadPkComparison();
        showToast("已載入預設候選清單");
      });
    });

    document.getElementById("pk-save-wl-btn").addEventListener("click", () => {
      if (!state.pkIds.length) {
        showToast("目前清單為空，無法儲存");
        return;
      }
      const name = prompt("請輸入這組候選清單名稱（將儲存在本機瀏覽器）：", "我的觀察池");
      if (!name || !name.trim()) return;
      state.savedWatchlists.push({ name: name.trim(), ids: [...state.pkIds] });
      saveJson(LS_WL_KEY, state.savedWatchlists);
      renderSavedWatchlists();
      showToast(`已儲存「${name.trim()}」`);
    });

    renderSavedWatchlists();
    setupOcrUpload();
  }

  // ==================== TAB 3: Full Market & Industry Explorer ====================
  function renderMarketSummary() {
    if (!state.meta) return;
    const sm = state.meta.summary;
    const { activeYr } = getHorizonYears();
    const isNext = state.valHorizon === "next";
    const sweetCnt = isNext ? (sm.sweet_spot_next_count ?? "—") : (sm.sweet_spot_count ?? "—");
    document.getElementById("market-summary-strip").innerHTML = `
      <div class="kpi-tile">
        <div class="kpi-label">已完整計分（非金融）</div>
        <div class="kpi-val">${sm.scored_complete.toLocaleString()}</div>
        <div class="kpi-sub">已排除金融業 ${sm.excluded_financials} 家</div>
      </div>
      <div class="kpi-tile">
        <div class="kpi-label"><span class="gl-term" data-gl-key="gates" tabindex="0" role="button">值得投資（≧ 3.0 無地雷）</span></div>
        <div class="kpi-val" style="color:var(--g-aa-fg);">${sm.investable_ge_30}</div>
        <div class="kpi-sub">占市場 ${(sm.investable_ge_30 / sm.scored_complete * 100).toFixed(1)}% · <span class="gl-term" data-gl-key="gates" tabindex="0" role="button">嚴格≧3.2</span> 共 ${sm.investable_strict_ge_32} 檔</div>
      </div>
      <div class="kpi-tile">
        <div class="kpi-label"><span class="gl-term" data-gl-key="sweet_spot" tabindex="0" role="button">★ 雙軸甜蜜點（${activeYr}E Z1+Z2）</span></div>
        <div class="kpi-val" style="color:var(--g-a-fg);">${sweetCnt}</div>
        <div class="kpi-sub">格局≧3.0 ＋ 高把握度 ＋ 距L≧-20%且低於中線</div>
      </div>
      <div class="kpi-tile">
        <div class="kpi-label">全市場平均總分</div>
        <div class="kpi-val">${sm.market_mean_score.toFixed(2)}</div>
        <div class="kpi-sub">基準：${esc(state.meta.latest_ym)} / ${esc(state.meta.latest_yq)}</div>
      </div>`;
  }

  async function loadMarketTable() {
    syncGlobalHorizonUi();
    const m = state.market;
    const tbody = document.getElementById("mk-tbody");
    tbody.innerHTML = `<tr><td colspan="19" class="center" style="padding:28px;"><span class="spinner"></span> 載入中…</td></tr>`;

    const qs = new URLSearchParams({
      q: m.q,
      industry: m.industry,
      investable_only: String(m.investable_only),
      strict_only: String(m.strict_only),
      sweet_spot_only: String(m.sweet_spot_only),
      val_band: m.val_band || "",
      val_horizon: state.valHorizon || "curr",
      min_mcap: m.min_mcap || "",
      min_vol20: m.min_vol20 || "",
      exclude_construction: String(m.exclude_construction),
      exclude_ky: String(m.exclude_ky),
      exclude_exempt: String(m.exclude_exempt),
      no_3y_dilution: String(m.no_3y_dilution),
      exclude_new_ipo: String(m.exclude_new_ipo),
      sort: m.sort,
      order: m.order,
      page: String(m.page),
      page_size: String(m.page_size),
    });

    const r = await fetch(`/api/market?${qs.toString()}`);
    const data = await r.json();
    const rows = data.results || [];

    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="19" class="center" style="padding:28px;color:var(--text-muted);">目前篩選條件無符合標的</td></tr>`;
    } else {
      tbody.innerHTML = rows.map((s) => {
        const g = s.grades || {};
        const inPk = state.pkIds.includes(s.stock_id);
        const gateHtml = s.investable
          ? `<span class="tag tag-pass gl-clickable" data-gl-key="gates" tabindex="0" role="button" title="點擊查看三道門檻">合格</span>`
          : `<span class="tag gl-clickable" data-gl-key="gates" tabindex="0" role="button" title="點擊查看三道門檻">${!s.gates.no_zero_item ? "含0" : (!s.gates.no_drop_03 ? "驟降" : "未達")}</span>`;
        const dlv = s.val_dist_l_pct;
        const dhv = s.val_dist_h_pct;
        const dlTitle = dlv !== null && dlv !== undefined
          ? (s.val_zone === "EXTREME_LOW"
            ? `距低點 L ${dlv.toFixed(1)}%（低於 -20%，留意低基期 PE 失真）`
            : `現價距低點 L ${dlv >= 0 ? "+" : ""}${dlv.toFixed(1)}%${dhv !== null && dhv !== undefined ? ` / 距高點 H ${dhv >= 0 ? "+" : ""}${dhv.toFixed(1)}%` : ""}`)
          : "";
        const dlColor = s.val_zone === "EXTREME_LOW"
          ? "#b45309"
          : ((s.val_zone === "BELOW_L" || s.val_zone === "L_TO_MID")
            ? "var(--g-aa-fg)"
            : (s.val_zone === "RERATING_OR_HOT" ? "var(--g-c-fg)" : "var(--text)"));
        const dlCell = dlv !== null && dlv !== undefined
          ? `<span style="font-weight:700;color:${dlColor};" title="${esc(dlTitle)}">${dlv >= 0 ? "+" : ""}${fmtNum(dlv, 1)}%</span>`
          : "—";
        const mcapCell = s.market_cap_yi !== null && s.market_cap_yi !== undefined
          ? fmtNum(s.market_cap_yi, s.market_cap_yi >= 1000 ? 0 : 1)
          : "—";
        const volCell = s.avg_vol_20d_lots !== null && s.avg_vol_20d_lots !== undefined
          ? `${fmtNum(s.avg_vol_20d_lots, 0)}張`
          : "—";
        return `
          <tr>
            <td class="sticky-col">
              <button class="stock-link-btn" data-open-health="${esc(s.stock_id)}" type="button">
                <strong>${esc(s.stock_id)} ${esc(s.name)}</strong>
              </button>
              ${s.val_sweet_spot ? `<span class="tag tag-pass gl-clickable" data-gl-key="sweet_spot" tabindex="0" role="button" style="margin-left:3px;font-size:10px;padding:0 4px;" title="雙軸甜蜜點（Z1+Z2）：點擊查看條件">★</span>` : ""}
              ${s.is_ky ? `<span class="tag tag-ky gl-clickable" data-gl-key="special_tags" tabindex="0" role="button" style="margin-left:3px;font-size:10px;padding:0 4px;" title="點擊查看 KY 股說明">KY</span>` : ""}
              ${s.active_indicators === 5 ? `<span class="tag gl-clickable" data-gl-key="inv_exempt" tabindex="0" role="button" style="margin-left:3px;font-size:10px;padding:0 4px;" title="點擊查看 5 項平均免評存貨說明">5項</span>` : ""}
            </td>
            <td style="font-size:12px;color:var(--text-muted);">${esc(s.industry)}</td>
            <td class="num">${fmtPrice(s.close_price)}</td>
            <td class="num">${mcapCell}</td>
            <td class="num" style="color:var(--text-muted);">${volCell}</td>
            <td class="num">${s.pe_ttm !== null ? `${fmtNum(s.pe_ttm, 1)}x` : "—"}</td>
            <td class="num" title="${s.est_eps !== null && s.est_eps !== undefined ? `${s.est_year}E EPS ${fmtNum(s.est_eps, 2)}元` : ""}">${s.forward_pe !== null && s.forward_pe !== undefined ? `${fmtNum(s.forward_pe, 1)}x` : "—"}</td>
            <td class="num">${dlCell}</td>
            <td class="center">${valZoneBadge(s.val_zone, s.val_zone_label, s.val_dist_l_pct, s.val_dist_h_pct)}</td>
            <td class="num" style="font-weight:700;color:${s.investable ? "var(--g-aa-fg)" : "var(--navy)"};">${s.avg_score !== null ? s.avg_score.toFixed(2) : "—"}</td>
            <td class="num">${fmtDelta(s.score_delta)}</td>
            <td class="center">${gradeBadge(g.rev_yoy)}</td>
            <td class="center">${gradeBadge(g.op_margin)}</td>
            <td class="center">${gradeBadge(g.ni_yoy)}</td>
            <td class="center">${gradeBadge(g.eps)}</td>
            <td class="center">${gradeBadge(g.inv_turnover)}</td>
            <td class="center">${gradeBadge(g.fcf)}</td>
            <td class="center">${gateHtml}</td>
            <td class="center">
              <button class="btn btn-sm ${inPk ? "btn-gold" : ""}" data-mk-pk="${esc(s.stock_id)}" type="button">${inPk ? "✓ PK" : "+ PK"}</button>
            </td>
          </tr>`;
      }).join("");
    }

    document.getElementById("mk-page-info").textContent = `共 ${data.total.toLocaleString()} 檔 · 第 ${data.page} / ${data.total_pages} 頁`;
    document.getElementById("mk-prev-btn").disabled = data.page <= 1;
    document.getElementById("mk-next-btn").disabled = data.page >= data.total_pages;

    tbody.querySelectorAll("[data-open-health]").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchTab("health");
        loadStockHealth(btn.dataset.openHealth);
      });
    });

    tbody.querySelectorAll("[data-mk-pk]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sid = btn.dataset.mkPk;
        if (state.pkIds.includes(sid)) {
          state.pkIds = state.pkIds.filter((x) => x !== sid);
          saveJson(LS_PK_KEY, state.pkIds);
          updatePkBadge();
          btn.classList.remove("btn-gold");
          btn.textContent = "+ PK";
          showToast(`已從 PK 移除 ${sid}`);
        } else {
          addToPk(sid);
          btn.classList.add("btn-gold");
          btn.textContent = "✓ PK";
        }
      });
    });
  }

  function renderIndustriesTable() {
    if (!state.meta) return;
    const tbody = document.getElementById("ind-tbody");
    tbody.innerHTML = (state.meta.industries || []).map((ind) => {
      const ia = ind.item_avgs || {};
      const cell = (v) => v !== null && v !== undefined ? v.toFixed(2) : "—";
      return `
        <tr>
          <td class="sticky-col">
            <button class="stock-link-btn" data-filter-ind="${esc(ind.industry)}" type="button">
              <strong>${esc(ind.industry)}</strong>
            </button>
          </td>
          <td class="num">${ind.count}</td>
          <td class="num" style="font-weight:700;color:var(--g-aa-fg);">${ind.investable_count}</td>
          <td class="num">${ind.investable_pct.toFixed(1)}%</td>
          <td class="num" style="font-weight:800;color:var(--navy);">${ind.avg_score.toFixed(2)}</td>
          <td class="center">${cell(ia.rev_yoy)}</td>
          <td class="center">${cell(ia.op_margin)}</td>
          <td class="center">${cell(ia.ni_yoy)}</td>
          <td class="center">${cell(ia.eps)}</td>
          <td class="center">${cell(ia.inv_turnover)}</td>
          <td class="center">${cell(ia.fcf)}</td>
        </tr>`;
    }).join("");

    tbody.querySelectorAll("[data-filter-ind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.market.industry = btn.dataset.filterInd;
        state.market.page = 1;
        document.getElementById("mk-industry").value = btn.dataset.filterInd;
        document.getElementById("subtab-stocks").click();
      });
    });
  }

  async function exportMarketCsv() {
    const m = state.market;
    const { activeYr } = getHorizonYears();
    const qs = new URLSearchParams({
      q: m.q,
      industry: m.industry,
      investable_only: String(m.investable_only),
      strict_only: String(m.strict_only),
      sweet_spot_only: String(m.sweet_spot_only),
      val_band: m.val_band || "",
      val_horizon: state.valHorizon || "curr",
      min_mcap: m.min_mcap || "",
      min_vol20: m.min_vol20 || "",
      exclude_construction: String(m.exclude_construction),
      exclude_ky: String(m.exclude_ky),
      exclude_exempt: String(m.exclude_exempt),
      no_3y_dilution: String(m.no_3y_dilution),
      exclude_new_ipo: String(m.exclude_new_ipo),
      sort: m.sort,
      order: m.order,
      page: "1",
      page_size: "200",
    });
    const r = await fetch(`/api/market?${qs.toString()}`);
    const data = await r.json();
    const header = [
      "代號", "名稱", "產業", "市場", "收盤價", "市值(億)", "20日均量(張)", "掛牌年數", "3年股本膨脹%", "OCF/淨利%",
      "本益比", "近四季EPS",
      "預估年度", "預估EPS", "預估本益比", "距低點L%", "距高點H%", "現價區間", "雙軸甜蜜點",
      "平均總分", "較上期", "營收", "營益率", "稅後淨利YoY", "EPS評等", "存貨周轉", "自由現金流", "通過門檻",
    ];
    const lines = [header.join(",")];
    for (const s of data.results || []) {
      const g = s.grades || {};
      lines.push([
        s.stock_id, s.name, s.industry, s.market,
        s.close_price ?? "", s.market_cap_yi ?? "", s.avg_vol_20d_lots ?? "", s.listing_years ?? "", s.dilution_3y_pct ?? "", s.ocf_to_ni_pct ?? "",
        s.pe_ttm ?? "", s.eps_ttm ?? "",
        s.est_year ? `${s.est_year}E` : "", s.est_eps ?? "", s.forward_pe ?? "", s.val_dist_l_pct ?? "", s.val_dist_h_pct ?? "", s.val_zone_label ?? "", s.val_sweet_spot ? "Y" : "N",
        s.avg_score ?? "", s.score_delta ?? "",
        g.rev_yoy ?? "", g.op_margin ?? "", g.ni_yoy ?? "", g.eps ?? "", g.inv_turnover ?? "", g.fcf ?? "",
        s.investable ? "Y" : "N",
      ].join(","));
    }
    const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `tw_six_indicators_${state.meta ? state.meta.latest_ym : "export"}_${activeYr}E.csv`;
    a.click();
    showToast(`已匯出前 ${Math.min(200, data.total)} 筆篩選結果（${activeYr}E）`);
  }

  function setupMarketControls() {
    syncGlobalHorizonUi();
    const indSelect = document.getElementById("mk-industry");
    (state.meta.industries || []).forEach((ind) => {
      const opt = document.createElement("option");
      opt.value = ind.industry;
      opt.textContent = `${ind.industry} (${ind.count})`;
      indSelect.appendChild(opt);
    });

    document.querySelectorAll("[data-mk-horizon]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextH = btn.dataset.mkHorizon;
        if (nextH === state.valHorizon) return;
        state.valHorizon = nextH;
        state.market.page = 1;
        syncGlobalHorizonUi();
        renderMarketSummary();
        loadMarketTable();
      });
    });

    let stimer = null;
    document.getElementById("mk-search").addEventListener("input", (e) => {
      clearTimeout(stimer);
      stimer = setTimeout(() => {
        state.market.q = e.target.value.trim();
        state.market.page = 1;
        loadMarketTable();
      }, 200);
    });

    indSelect.addEventListener("change", (e) => {
      state.market.industry = e.target.value;
      state.market.page = 1;
      loadMarketTable();
    });

    const valBandSelect = document.getElementById("mk-val-band");
    if (valBandSelect) {
      valBandSelect.addEventListener("change", (e) => {
        state.market.val_band = e.target.value;
        if (e.target.value === "below_l" || e.target.value === "l_to_mid" || e.target.value === "below_mid") {
          state.market.sort = "val_dist_l_pct";
          state.market.order = "asc";
        } else if (e.target.value) {
          state.market.sort = "avg_score";
          state.market.order = "desc";
        }
        state.market.page = 1;
        loadMarketTable();
      });
    }

    const minMcapSelect = document.getElementById("mk-min-mcap");
    if (minMcapSelect) {
      minMcapSelect.addEventListener("change", (e) => {
        state.market.min_mcap = e.target.value;
        state.market.page = 1;
        loadMarketTable();
      });
    }
    const minVolSelect = document.getElementById("mk-min-vol20");
    if (minVolSelect) {
      minVolSelect.addEventListener("change", (e) => {
        state.market.min_vol20 = e.target.value;
        state.market.page = 1;
        loadMarketTable();
      });
    }

    const chipAll = document.getElementById("mk-chip-all");
    const chipInv = document.getElementById("mk-chip-inv");
    const chipStrict = document.getElementById("mk-chip-strict");
    const chipSweet = document.getElementById("mk-chip-sweet");
    const chipNoConst = document.getElementById("mk-chip-noconst");
    const chipNoKy = document.getElementById("mk-chip-noky");
    const chipNoEx = document.getElementById("mk-chip-noexempt");
    const chipNoDil3y = document.getElementById("mk-chip-nodil3y");
    const chipNoIpo2y = document.getElementById("mk-chip-noipo2y");

    const syncScoreChips = () => {
      chipAll.classList.toggle("active", !state.market.investable_only && !state.market.strict_only && !state.market.sweet_spot_only);
      chipInv.classList.toggle("active", state.market.investable_only && !state.market.strict_only && !state.market.sweet_spot_only);
      chipStrict.classList.toggle("active", state.market.strict_only && !state.market.sweet_spot_only);
      if (chipSweet) chipSweet.classList.toggle("active", !!state.market.sweet_spot_only);
    };

    chipAll.addEventListener("click", () => {
      state.market.investable_only = false;
      state.market.strict_only = false;
      state.market.sweet_spot_only = false;
      state.market.page = 1;
      syncScoreChips();
      loadMarketTable();
    });
    chipInv.addEventListener("click", () => {
      state.market.investable_only = true;
      state.market.strict_only = false;
      state.market.sweet_spot_only = false;
      state.market.page = 1;
      syncScoreChips();
      loadMarketTable();
    });
    chipStrict.addEventListener("click", () => {
      state.market.investable_only = true;
      state.market.strict_only = true;
      state.market.sweet_spot_only = false;
      state.market.page = 1;
      syncScoreChips();
      loadMarketTable();
    });
    if (chipSweet) {
      chipSweet.addEventListener("click", () => {
        state.market.investable_only = false;
        state.market.strict_only = false;
        state.market.sweet_spot_only = true;
        state.market.page = 1;
        syncScoreChips();
        loadMarketTable();
      });
    }

    const bindToggle = (el, key) => {
      if (!el) return;
      el.addEventListener("click", () => {
        state.market[key] = !state.market[key];
        state.market.page = 1;
        el.classList.toggle("active", state.market[key]);
        loadMarketTable();
      });
    };
    bindToggle(chipNoConst, "exclude_construction");
    bindToggle(chipNoKy, "exclude_ky");
    bindToggle(chipNoEx, "exclude_exempt");
    bindToggle(chipNoDil3y, "no_3y_dilution");
    bindToggle(chipNoIpo2y, "exclude_new_ipo");

    document.querySelectorAll("#market-stocks-view th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.sort;
        if (state.market.sort === key) {
          state.market.order = state.market.order === "desc" ? "asc" : "desc";
        } else {
          state.market.sort = key;
          state.market.order = ["stock_id", "pe_ttm", "forward_pe", "val_dist_l_pct", "val_dist_h_pct", "val_pos_pct"].includes(key) ? "asc" : "desc";
        }
        state.market.page = 1;
        loadMarketTable();
      });
    });

    document.getElementById("mk-prev-btn").addEventListener("click", () => {
      if (state.market.page > 1) {
        state.market.page--;
        loadMarketTable();
      }
    });
    document.getElementById("mk-next-btn").addEventListener("click", () => {
      state.market.page++;
      loadMarketTable();
    });

    document.getElementById("mk-export-csv").addEventListener("click", exportMarketCsv);

    const subStocks = document.getElementById("subtab-stocks");
    const subInd = document.getElementById("subtab-industries");
    const viewStocks = document.getElementById("market-stocks-view");
    const viewInd = document.getElementById("market-industries-view");

    subStocks.addEventListener("click", () => {
      subStocks.classList.add("active");
      subInd.classList.remove("active");
      viewStocks.classList.remove("hidden");
      viewInd.classList.add("hidden");
      loadMarketTable();
    });
    subInd.addEventListener("click", () => {
      subInd.classList.add("active");
      subStocks.classList.remove("active");
      viewInd.classList.remove("hidden");
      viewStocks.classList.add("hidden");
      renderIndustriesTable();
    });
  }

  // ==================== TAB 4: Interactive Glossary ====================
  const GLOSSARY_ZONES_ROWS = [
    {
      key: "zone_EXTREME_LOW",
      pill: `<span class="val-zone-pill zone-EXTREME_LOW">遠低於L -38.9%</span>`,
      cond: "距低點 L < -20%",
      name: "低基期 PE 失真警戒區（Z0）",
      desc: "看起來超便宜，但往往是景氣谷底微利年拉高了歷史 PE。動態回測顯示 Next-Q 超額報酬為負（IS -1.24%／OOS -1.19%），建議切看近 3 年 PE 或手動微調複核。",
      kw: "橘黃 遠低於L EXTREME_LOW Z0 低基期 失真 -20% 陷阱 -49%",
    },
    {
      key: "zone_BELOW_L",
      pill: `<span class="val-zone-pill zone-BELOW_L">低於L -15.6%</span>`,
      cond: "-20% ≦ 距低點 L < 0%",
      name: "抗跌折價區（Z1）",
      desc: "股價略低於合理低點 L 但未失真。歷史回測下檔回撤最小（Next-Q MAE -3.7%、PF 2.29）。",
      kw: "淺藍 低於L BELOW_L Z1 抗跌 折價 甜蜜點",
    },
    {
      key: "zone_L_TO_MID",
      pill: `<span class="val-zone-pill zone-L_TO_MID">L～中線 +7.5%</span>`,
      cond: "L ≦ 現價 ≦ M",
      name: "核心修復區（Z2）",
      desc: "位於合理區間下半部（中線 M 以下）。歷史回測風險報酬最均衡（Next-Q 均值 +4.29%、PF 2.17）。",
      kw: "翠綠 L～中線 L_TO_MID Z2 核心修復 甜蜜點",
    },
    {
      key: "zone_MID_TO_H",
      pill: `<span class="val-zone-pill zone-MID_TO_H">中線～H -16.3%</span>`,
      cond: "M < 現價 ≦ H",
      name: "穩健趨勢區（Z3）",
      desc: "已站上中線 M 但尚未超過高點 H。適合「已持有且基本面仍合格者續抱」，但空手新進場的安全邊際較薄。",
      kw: "灰藍 中線～H MID_TO_H Z3 穩健趨勢 續抱",
    },
    {
      key: "zone_RERATING_OR_HOT",
      pill: `<span class="val-zone-pill zone-RERATING_OR_HOT">超預期(&gt;H) +12.7%</span> <span class="val-zone-pill zone-RERATING_OR_HOT">超過H +12.7%</span>`,
      cond: "現價 > H",
      name: "超出歷史高點區（Z4）",
      desc: "若基本面合格且月營收或季淨利率為 BEAT，顯示「超預期(>H)」；否則顯示「超過H」（無驚喜追高風險區，Next-Q αEW -0.51%，機械持有 OOS MDD -59.04%）。",
      kw: "粉紅 超過H 超預期 RERATING_OR_HOT Z4 追高 陷阱 -59%",
    },
  ];

  const GLOSSARY_SECTIONS = [
    {
      id: "zones",
      title: "五種現價位置膠囊、估價把握度與 ★ 雙軸甜蜜點",
      sub: "直接比較「現價 vs 合理低點 L / 中線 M / 高點 H」的統一尺規（已停用易受區間寬度干擾的舊版位階百分比）。",
      hasZoneTable: true,
      items: [
        {
          key: "sweet_spot",
          title: "★ 雙軸甜蜜點（Z1+Z2）",
          preview: `<span class="tag tag-pass">★ 雙軸甜蜜點</span>`,
          highlight: true,
          def: "「雙軸」＝基本面品質 × 估價安全邊際。必須同時通過 4 條件：① 通過六大指標三道門檻（≧ 3.00、無 C、未退步 ≧ 0.30）；② 估價把握度為高把握度（HIGH）；③ 距低點 L ≧ -20%（排除橘黃失真區）；④ 現價 ≦ 中線 M（落在淺藍「低於L」或翠綠「L～中線」）。",
          note: "實例（2330 台積電，收盤 2,120 元）：切「2026E 全年預估」時落在中線～H（高於 M +9.7%），未入列；切「2027E 明年展望」時 EPS 上升使區間上移，落在 L～中線（距 L +7.5%、距 M -25.9%），入列 ★ 2027E 雙軸甜蜜點。",
          kw: "雙軸甜蜜點 sweet spot Z1 Z2 進場 2330 台積電 條件",
        },
        {
          key: "confidence",
          title: "估價把握度（HIGH / MEDIUM / LOW / NA）",
          preview: `<span class="val-conf-badge val-conf-HIGH">高把握度</span><span class="val-conf-badge val-conf-MEDIUM">中把握度</span><span class="val-conf-badge val-conf-LOW">低把握度</span><span class="val-conf-badge val-conf-NA">不適用</span>`,
          def: "衡量一檔股票「適不適合用歷史本益比估價」的四項前提檢查：格局 ≧ 3.0 無 C、淨利率穩定且低業外、近 8 季自由現金流合計 > 0 且無股本稀釋／無形暴增、非營建業（且預估 EPS > 0）。只有「高把握度」才能進入雙軸甜蜜點。",
          note: "預估 EPS ≦ 0（虧損股）一律標為「不適用（NA）」，避免誤落假便宜陷阱；營建業固定為「低把握度（LOW）」。",
          kw: "把握度 confidence HIGH MEDIUM LOW NA 四項前提 營建 虧損",
        },
      ],
    },
    {
      id: "six",
      title: "財務六大指標、三道門檻與輔助排雷（基本面體質）",
      sub: "依黃國華《格局：財務六大指標》全書規則計算，滿分 4.00 分。",
      items: [
        {
          key: "grades",
          title: "五級等第與綜合平均分數（0～4 分）",
          preview: `<span class="grade-badge grade-AA">AA</span><span class="grade-badge grade-A">A</span><span class="grade-badge grade-BB">BB</span><span class="grade-badge grade-B">B</span><span class="grade-badge grade-C">C</span>`,
          def: "AA＝4 分（明顯優異）、A＝3 分（良好達高標）、BB＝2 分（持平普通）、B＝1 分（偏弱轉差）、C＝0 分（嚴重惡化地雷，觸發門檻 2 一票否決）。最後取 6 項（免評存貨者取 5 項）平均。",
          kw: "等第 AA A BB B C 分數 平均 總分 滿分",
        },
        {
          key: "rev_yoy",
          title: "營收成長性（年增率）",
          def: "觀察近 6 期月營收 YoY 是否穩定成長。",
          note: "防呆：每年 1、2 月因春節工作天數不同，強制合併為單一觀測期（01-02）；2 月上旬僅公布 1 月營收時暫停更新並維持 12 月評等。",
          kw: "營收 年增率 YoY 1-2月 合併 春節 6期",
        },
        {
          key: "op_ni",
          title: "營業利益率 & 稅後淨利年增率",
          def: "「營益率」看近 4 季單季本業每賺 100 元營收留下多少營業利益；「稅後淨利年增率」看近 4 季歸屬母公司稅後淨利年增幅度。",
          note: "虧損減少防呆：若本季實際淨利 ≦ 0，即使虧損比去年縮小，也強制記為負值，杜絕假性正成長。",
          kw: "營益率 營業利益率 淨利 稅後淨利 年增率 虧損防呆 4季",
        },
        {
          key: "eps_fcf",
          title: "累積 EPS & 自由現金流量（FCF）",
          def: "「累積 EPS」看近 4 季合計每股盈餘（元）；「自由現金流量 FCF」看近 6 季單季：營業現金流 + 投資現金流（投資支出為負值），確認賺進的獲利是否真變成現金留在公司。",
          kw: "EPS 每股盈餘 FCF 自由現金流 現金流 6季 4季",
        },
        {
          key: "inv_exempt",
          title: "存貨周轉率 &「5 項平均（免評存貨）」",
          preview: `<span class="tag">5項</span>`,
          def: "存貨周轉率看近 4 季單季存貨賣出與補貨的速度（次）。若符合低／零存貨條件（原書 p.107 清單、存貨 ≦ 0、存貨／單季營收 < 4% 或存貨／近四季年營收 < 1%），標記為「不評分」，改算其餘 5 大指標平均。",
          kw: "存貨 存貨周轉率 免評 5項 5項平均 低存貨 2404 漢唐",
        },
        {
          key: "gates",
          title: "三道「值得投資」門檻 & 嚴格 ≧ 3.2",
          preview: `<span class="tag tag-pass">合格</span><span class="tag">含0</span><span class="tag">驟降</span>`,
          def: "合格（值得投資）需同時滿足：① 平均總分 ≧ 3.00；② 無任一單項 C（0 分，否則標「含0」）；③ 未較上期退步 ≧ 0.30 分（否則標「驟降」）。「嚴格 ≧ 3.2」則是進一步把總分門檻拉高至 3.20。",
          note: "「較上期營收」比對前一個月營收評估期；「較上季財報」比對前一季財報基準。「2.8–3.2 臨界複核區」提醒該股靠近 3.0 邊界。",
          kw: "值得投資 嚴格 三道門檻 含0 驟降 退步 臨界複核區 較上期 較上季",
        },
        {
          key: "special_tags",
          title: "特殊身分標籤（金融免評 / 營建 / KY 股）",
          preview: `<span class="tag">金融免評</span><span class="tag tag-const">營建業</span><span class="tag tag-ky">KY 股</span>`,
          def: "金融保險業財報結構特殊，依原書 Ch.04 排除評分。營建業（完工交屋一次性認列，估價把握度固定 LOW）與 KY 股（海外註冊回台上市櫃）均保留評分，並在全市場探索提供一鍵排除開關。",
          kw: "金融 金融免評 營建 營建業 KY 排除",
        },
        {
          key: "aux_warnings",
          title: "Ch.22–23 四項輔助排雷警示（只提醒不扣分）",
          preview: `<span class="tag tag-warn">⚠ 輔助警示</span>`,
          def: "① 股本膨脹（較去年同期 > 5%，留意現增／CB 稀釋）；② 業外占比高（近 4 季業外占稅前 > 40% 或本業虧損靠業外撐）；③ 無形／商譽暴增（經 MOPS ajax_t164sb03 明細查核，排除定存／債券後仍異常暴增）；④ 重資產盈餘含金量低（廠房設備 > 股本且營業現金流 < 淨利 70%）。",
          kw: "輔助排雷 股本膨脹 稀釋 業外 無形 商譽 含金量 折舊 Ch22 Ch23",
        },
        {
          key: "industry_bench",
          title: "產業平均（Ch.27）& 同業基準對照",
          def: "彙總每個產業所有已計分個股的六大指標均值與合格率，判斷族群景氣階段；個股頁橫條圖中「灰條」為產業均值、「深藍圓點」為該個股分數。",
          kw: "產業平均 同業 基準 Ch27 族群",
        },
      ],
    },
    {
      id: "val",
      title: "預估 EPS、雙年度切換與歷史本益比區間（估價系統）",
      sub: "結合保守三段拼圖預估全年獲利與近 5 年（或近 3 年）去極端歷史本益比區間。",
      items: [
        {
          key: "dual_horizon",
          title: "當年度預估（三段拼圖）vs 明年度展望",
          def: "「當年度預估」由三段組成：① 已公布季報實際淨利；② 已公布月營收 × 近四季均淨利率；③ 剩餘未知月 × 去年同期營收 × (1 + 保守營收 YoY) × 淨利率。「明年度展望」則以當年度推估全年營收再外推（年增率限幅 -35%～+50%）。",
          kw: "當年度預估 明年度展望 三段拼圖 2026E 2027E 2028E 預估EPS",
        },
        {
          key: "rollover",
          title: "自動換年時機（每年 3/11，非 1/1）與切換建議",
          def: "因 1–2 月營收合併於 3/10 截止公告，系統於每年 3/11 自動從 2026E/2027E 滾動為 2027E/2028E。3/31 年報出爐前，尚無全年 EPS 的年度不會擠入歷史 5 年 PE 表。",
          note: "動態回測建議：4～11 月用「當年度預估」最穩健；12 月～隔年 3 月初換年前（OOS 年化 +23.55%、MAR 0.87）可切換參考「明年度展望」。Q1/Q2 過早套用明年會放大回撤約 4 個百分點。",
          kw: "換年 滾動 3/11 1/1 2027 2028 切換 季節性",
        },
        {
          key: "conservative_yoy",
          title: "保守營收年增率 & 月均營收合理性驗算",
          def: "保守營收 YoY 取「近 6 期營收 YoY 平均」與「最新一期 YoY」的較低者（限幅 -60%～+120%）。「月均合理性驗算」檢查推估剩餘月均營收是否高過最新月營收 8% 以上（未超過標「穩健」，否則「偏積極」）。",
          kw: "保守營收 年增率 穩健 偏積極 runrate 月均",
        },
        {
          key: "beat_miss",
          title: "業績預期差追蹤（BEAT / INLINE / MISS）",
          def: "月營收最新一期 YoY 高於近六期均 +3.0% 且為正記為「超乎預期（BEAT）」；季報單季淨利率高於前三季均 +0.8% 且為正亦為 BEAT。明顯轉弱或轉負記為「不如預期（MISS）」。",
          note: "決定股價超過高點 H 時顯示「超預期(>H)」還是「超過H（無驚喜追高風險）」。",
          kw: "BEAT INLINE MISS 超乎預期 符合預期 不如預期 預期差",
        },
        {
          key: "pe_window",
          title: "近 5 年 PE / 近 3 年 PE & 自動剔除極端年度",
          def: "取近 5 個（或 3 個）完整年度，扣除虧損、微利（EPS < 0.20 元）與偏離中位數過大的極端異常年度，分別平均歷年最低 PE 與最高 PE。",
          note: "掛牌或有完整財報未滿 4 年的新股（如 6863，僅 2023–2025 共 3 個完整年度），5 年與 3 年樣本完全相同，切換後合理股價不變屬於正常現象。",
          kw: "近5年 近3年 PE 本益比 剔除 極端異常 6863 沒變 相同",
        },
        {
          key: "lmh_dist",
          title: "合理低點 L / 中線 M / 高點 H 與距離百分比",
          def: "L＝歷史最低 PE 平均 × 預估 EPS；H＝歷史最高 PE 平均 × 預估 EPS；M＝(L+H)/2。全站統一顯示「距低點 L (%) ＝ 現價 ÷ L − 1」、「距中線 M (%)」、「距高點 H (%)」。",
          kw: "L M H 合理低點 中線 合理高點 距低點L 距高點H 距離",
        },
        {
          key: "rr",
          title: "潛在報酬 vs 下檔風險 / 報酬風險比（R/R）",
          def: "潛在報酬＝(H ÷ 現價 − 1)；下檔風險＝(L ÷ 現價 − 1)；報酬風險比＝潛在報酬 ÷ |下檔風險|。若現價已超過 H 則為 0.00x；低於 L 則顯示「無下檔（現價低於 L）」。",
          kw: "潛在報酬 下檔風險 報酬風險比 R/R",
        },
        {
          key: "fulfillment",
          title: "高檔交待 / 低檔交待 & YTD 盤中區間",
          def: "高檔交待價＝H ÷ 1.05（達標記「Y 已交待」）；低檔交待價＝L × 1.10（跌破記「Y 已測過」）。YTD 為該年度迄今實際盤中最低／最高價。",
          kw: "高檔交待 低檔交待 YTD 盤中 1.05 1.10",
        },
        {
          key: "pe_ttm_fwd",
          title: "TTM 本益比 vs 預估 PE（Forward PE）",
          def: "TTM（近四季）本益比看過去已實現獲利；預估 PE＝現價 ÷ 預估全年 EPS，看未來年度獲利。",
          kw: "TTM 近四季 本益比 預估PE Forward PE",
        },
        {
          key: "par_custom",
          title: "面額校正、主觀微調試算 & 歷次軌跡圖",
          def: "非 10 元面額股票（如 5536 面額 5 元、6415 面額 2.5 元）會自動反推有效股數校正。估價卡可手動調整營收 YoY、淨利率、稀釋或 PE 即時試算；下方軌跡圖以「零前視」還原近 12 期合理區間與當時股價。",
          kw: "面額校正 主觀微調 稀釋 軌跡圖 零前視 5536 6415",
        },
      ],
    },
    {
      id: "freedom",
      title: "《財務自由的講堂 × 世界》財報進階心法與 10 年實證取捨",
      sub: "整合黃國華 2012 年兩本經典財報檢核方法，並經 2018–2026 共 107 期零前視反事實 A/B 回測篩選：有效者納入警示或選配篩選，傷害績效／回撤者絕不硬設門檻。",
      items: [
        {
          key: "three_dims",
          title: "看財報三度與有罪推定",
          def: "黃國華主張讀財報要具備「厚度（多季連貫）、廣度（同業橫比）、角度（從現金流與資產負債表反推動機）」，對異常數字先採「有罪推定」，找到合理解釋後才排除疑慮。",
          kw: "厚度 廣度 角度 有罪推定 財報 講堂 世界",
        },
        {
          key: "three_margins",
          title: "三率同看（毛利率／營益率／稅後淨利率）",
          def: "毛利率看產品定價力與成本；營益率看本業控費（毛利升但營益跌需留意管銷／研發暴增）；稅後淨利率若遠高於營益率，需複核是否受業外收益、匯兌或一次處分干擾。",
          kw: "毛利率 營益率 淨利率 三率",
        },
        {
          key: "ar_slump",
          title: "掠奪者警報：應收週轉連 2 季下滑（AR_TURNOVER_SLUMP）",
          def: "應收帳款週轉率驟降（收現天數拉長）常見於塞貨認列營收或客戶延票。10 年回測發現「單季驟降 ≧ 20%」反而是旺季出貨扭曲（OOS 下季 αEW +5.48%），真正負面警訊是「連續 2 季累計下滑 ≧ 20%」（OOS αEW -2.09%、勝率 41.6%）。",
          note: "只列輔助排雷警示，不扣原書六大指標分數。",
          kw: "應收帳款 週轉率 收現天數 塞貨 AR_TURNOVER_SLUMP 掠奪者",
        },
        {
          key: "inv_to_rev",
          title: "私房指標：存貨營收比（inv_to_rev_pct）",
          def: "期末存貨 ÷ 單季營收 (%)，用來檢視備貨是否超越營收成長速度。若存貨營收比持續升高，同時毛利率或應收週轉走弱，需留意去化放緩與跌價損失風險。",
          kw: "存貨營收比 備貨 跌價 存貨",
        },
        {
          key: "fin_debt",
          title: "正港金融負債（排除 IFRS 16 租賃負債）",
          def: "傳統總負債比混入應付帳款／合約負債等無息營業負債及 IFRS 16 租賃負債。本網站直接從官方資產負債表加總有息借款與公司債（排除租賃負債），再對照帳上現金計算淨現金與金融債占總資產比。",
          kw: "金融負債 租賃負債 IFRS16 淨現金 營業負債 資產負債表",
        },
        {
          key: "ocf_cf",
          title: "盈餘含金量與現金流三管道（OCF / ICF / FinCF）",
          def: "拆解營業（OCF）、投資（ICF）、籌資（FinCF）三條現金流管道。新增 PAPER_PROFIT_OCF（近 4 季淨利 > 0 且 OCF ≦ 0）與 DEBT_FINANCED_BURN（OCF ≦ 0、FCF < 0 且 FinCF > 0，靠借錢或現增燒錢）兩項警示。",
          note: "實證取捨：強制 OCF/淨利 ≧ 100% 會誤殺擴張期成長股（OOS 年化由 +21.42% 降至 +18.34%、MDD 擴大至 -28.46%），故僅列警示不設硬門檻。",
          kw: "盈餘含金量 OCF ICF FCF FinCF 籌資 燒錢 PAPER_PROFIT_OCF DEBT_FINANCED_BURN",
        },
        {
          key: "dil_liq",
          title: "3 年股本稀釋與流動性參考（選配濾網）",
          def: "CAPITAL_DILUTION_3Y 追蹤「近 3 年股本膨脹 > 15%」，補足 1 年 > 5% 漏掉的連續增資／CB 稀釋股（多抓出 178 檔）。10 年回測顯示 3 年零膨脹疊加雙軸甜蜜點 OOS 年化達 +29.18%（MAR 1.01）。全市場另提供市值(億)與 20 日均量欄位／篩選。",
          note: "強制限制市值 ≧ 50 億或 20 日均量 ≧ 300 張會擴大 MDD（-30.94% / -34.33%），因此預設不設限，僅供部位規模評估。",
          kw: "股本膨脹 稀釋 3年 CAPITAL_DILUTION_3Y 市值 20日均量 流動性",
        },
        {
          key: "vetoed",
          title: "11 道消去法 10 年回測實證取捨（已否決項目）",
          def: "① 否決「建中生」高價股（Top 30%–40%）：疊加甜蜜點全期年化僅 +1.64%、MDD 崩至 -78.02%（OOS +9.45% / MDD -57.05%）；② 否決強制 OCF/淨利 ≧ 100%；③ 否決單季 AR 驟降 ≧ 20%（改採連 2 季）；④ 新掛牌 < 2 年股在 IS 表現偏弱，改採「排除新股」選配按鈕與黃色標籤提示。",
          kw: "否決 建中生 高價股 11道消去法 -78% 回測 新股 IPO",
        },
      ],
    },
    {
      id: "bt",
      title: "回測實證須知裡的統計名詞（白話翻譯）",
      sub: "動態對齊 2018–2026 月營收與季報公告時點，扣除台股來回交易稅費 0.671% 後的真實指標。",
      hasHonestNote: true,
      items: [
        {
          key: "cagr",
          title: "CAGR（年化複合成長率）",
          def: "平均每年複利賺幾 %（已扣除買進 0.1855%、賣出 0.4855% 來回稅費）。",
          kw: "CAGR 年化 複合 報酬 稅費",
        },
        {
          key: "mdd",
          title: "MDD（最大回撤）",
          def: "歷史上從最高點跌到最低谷的最大跌幅。網站提到的「-49%～-59%」，是指機械持有兩個陷阱區：遠低於L（-48.72%）與超過H無驚喜（-59.04%）曾遭遇的最大回撤。",
          kw: "MDD 最大回撤 -49% -59% 49% 59% 回撤 陷阱",
        },
        {
          key: "mae",
          title: "MAE（最大不利偏移）",
          def: "單筆交易進場後到出場前，帳上最深曾暫時套牢幾 %。例如 Z1「低於L」Next-Q MAE 中位數僅 -3.7%。",
          kw: "MAE 最大不利偏移 套牢 下檔",
        },
        {
          key: "mar",
          title: "MAR（報酬風險比指標）",
          def: "公式為 CAGR ÷ |MDD|，代表每承受 1% 的歷史最大回撤，能換回多少 % 的年化報酬（越高越好）。",
          kw: "MAR 報酬風險比 CAGR MDD",
        },
        {
          key: "pf",
          title: "PF（賺賠比 / Profit Factor）",
          def: "期間內「總獲利 ÷ 總虧損」。PF > 2.0 代表整體賺的錢是虧的錢的兩倍以上，比單看勝率更能反映策略好壞。",
          kw: "PF 賺賠比 Profit Factor 勝率",
        },
        {
          key: "aew",
          title: "αEW（相對等權重市場超額報酬）",
          def: "比「全市場非金融股票等權重平均漲跌」多賺或少賺多少 %，用來排除大盤牛熊環境干擾。",
          kw: "αEW aEW 超額報酬 等權重",
        },
        {
          key: "is_oos",
          title: "IS / OOS（樣本內 / 樣本外）",
          def: "IS（2018–2020）用來觀察規則；OOS（2021–2026）是完全沒參與調參的未來驗證期，評估有效性以 OOS 為主。",
          kw: "IS OOS 樣本內 樣本外",
        },
        {
          key: "next_q",
          title: "Next-Q（下次季報視窗）",
          def: "在當下觀察點進場，持有到下一次季報正式換股（4/6/9/12 月）這段期間的報酬表現。",
          kw: "Next-Q 下次季報 換股",
        },
        {
          key: "m3q_buf",
          title: "Z1+Z2 動態緩衝續抱（M3Q）",
          def: "只有 Z1+Z2（低於中線且未失真）作為「新進場」條件；已持有的股票只要基本面仍合格就可續抱（不必卡在便宜區），每季調整一次。OOS 淨年化 +21.42%（MAR 0.80），大幅勝過漲離便宜區即賣飛（+11.16%）。",
          kw: "M3Q 動態續抱 緩衝 賣飛 季換倉",
        },
      ],
    },
    {
      id: "guide",
      title: "新手 3 步驟操作指南",
      sub: "建議依「篩選 → 比較 → 複核」的順序使用本網站。",
      isGuide: true,
    },
  ];

  function renderGlossary() {
    const content = document.getElementById("gl-content");
    const countLbl = document.getElementById("gl-count-label");
    const clearBtn = document.getElementById("gl-clear-btn");
    if (!content) return;

    const q = (state.glossary.q || "").trim().toLowerCase();
    const cat = state.glossary.cat || "all";
    if (clearBtn) clearBtn.classList.toggle("hidden", !q);

    let totalMatches = 0;
    const htmlParts = [];

    for (const sec of GLOSSARY_SECTIONS) {
      if (cat !== "all" && sec.id !== cat) continue;

      if (sec.isGuide) {
        const guideKw = "新手 步驟 全市場探索 多檔pk 個股健診 ocr 截圖 篩選 比較 複核 微調";
        if (q && !guideKw.includes(q) && !sec.title.toLowerCase().includes(q)) continue;
        totalMatches += 3;
        htmlParts.push(`
          <div class="card gl-section">
            <div class="section-title"><span>${esc(sec.title)}</span></div>
            <div class="gl-section-sub">${esc(sec.sub)}</div>
            <div class="gl-steps">
              <div class="gl-step-card">
                <div class="gl-step-num">STEP 1 · 縮小清單</div>
                <div class="gl-step-title">全市場探索</div>
                <div class="gl-step-body">
                  <ul>
                    <li>先選估值年度（4–11 月用當年度；12–3 月初可切換明年度展望）。</li>
                    <li>點「<strong>★ 雙軸甜蜜點</strong>」或「<strong>值得投資 ≧ 3.0</strong>」搭配現價位置篩選。</li>
                    <li>視需要排除營建業、KY 股或低存貨免評股。</li>
                  </ul>
                </div>
                <button class="btn btn-sm btn-primary" type="button" data-jump-tab="market">前往全市場探索 →</button>
              </div>
              <div class="gl-step-card">
                <div class="gl-step-num">STEP 2 · 橫向挑強</div>
                <div class="gl-step-title">多檔 PK 挑強</div>
                <div class="gl-step-body">
                  <ul>
                    <li>把感興趣的股票按 <strong>+ PK</strong>，或直接貼上代號／上傳看盤 App 截圖辨識。</li>
                    <li>本機 OCR 不會上傳圖片，自動濾除成交量與股價數字。</li>
                    <li>並排比較總分、金框最強單項、輔助警示與五色現價位置。</li>
                  </ul>
                </div>
                <button class="btn btn-sm btn-primary" type="button" data-jump-tab="pk">前往多檔 PK →</button>
              </div>
              <div class="gl-step-card">
                <div class="gl-step-num">STEP 3 · 深度複核</div>
                <div class="gl-step-title">個股健診</div>
                <div class="gl-step-body">
                  <ul>
                    <li>看四項輔助排雷與近 6 期／近 4 季柱狀趨勢圖（是在轉強還是下滑）。</li>
                    <li>確認估價把握度與歷次合理區間軌跡圖（往上墊高或往下萎縮）。</li>
                    <li>用「主觀微調試算」測試自己的成長率／淨利率假設與安全邊際。</li>
                  </ul>
                </div>
                <button class="btn btn-sm btn-primary" type="button" data-jump-tab="health">前往個股健診 →</button>
              </div>
            </div>
          </div>`);
        continue;
      }

      const matchedZoneRows = sec.hasZoneTable
        ? GLOSSARY_ZONES_ROWS.filter((r) => !q || `${r.name} ${r.cond} ${r.desc} ${r.kw}`.toLowerCase().includes(q))
        : [];
      const matchedItems = (sec.items || []).filter(
        (it) => !q || `${it.title} ${it.def} ${it.note || ""} ${it.kw || ""}`.toLowerCase().includes(q)
      );

      if (!matchedZoneRows.length && !matchedItems.length) continue;
      totalMatches += matchedZoneRows.length + matchedItems.length;

      let zoneTableHtml = "";
      if (matchedZoneRows.length) {
        zoneTableHtml = `
          <div class="table-scroll" style="margin-bottom:${matchedItems.length ? "12px" : "0"};">
            <table class="data-table gl-zone-table" style="font-size:12.5px;">
              <thead>
                <tr>
                  <th style="min-width:165px;">膠囊顏色與樣式</th>
                  <th style="min-width:145px;">判定條件</th>
                  <th style="min-width:155px;">分區名稱</th>
                  <th>白話含義與歷史回測定位</th>
                </tr>
              </thead>
              <tbody>
                ${matchedZoneRows.map((r) => `
                  <tr>
                    <td>${r.pill}</td>
                    <td class="tabular" style="font-weight:600;color:var(--navy);">${esc(r.cond)}</td>
                    <td style="font-weight:700;color:var(--navy);">${esc(r.name)}</td>
                    <td style="line-height:1.55;">${esc(r.desc)}</td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>`;
      }

      const itemsHtml = matchedItems.length
        ? `<div class="gl-grid">
            ${matchedItems.map((it) => `
              <div class="gl-item ${it.highlight ? "gl-highlight" : ""}">
                <div class="gl-term-head">
                  <span class="gl-term-title">${esc(it.title)}</span>
                  ${it.preview ? `<span class="gl-preview">${it.preview}</span>` : ""}
                </div>
                <div class="gl-def">${esc(it.def)}</div>
                ${it.note ? `<div class="gl-note">${esc(it.note)}</div>` : ""}
              </div>`).join("")}
          </div>`
        : "";

      const honestHtml = sec.hasHonestNote
        ? `<div class="gl-honest-note">
            <strong>誠實定位提醒：</strong>這套系統的實證定位是「<strong>幫主動選股的人打敗全市場等權重平均、並避開嚴重估值陷阱的濾網與續抱框架</strong>」。在 2021–2026 由極少數權值股帶動的集中牛市中，它並未打敗 0050／加權報酬指數；若只想買贏大盤且不想研究個股，直接買大盤指數仍是最省力的正解。
          </div>`
        : "";

      htmlParts.push(`
        <div class="card gl-section">
          <div class="section-title"><span>${esc(sec.title)}</span></div>
          <div class="gl-section-sub">${esc(sec.sub)}</div>
          ${zoneTableHtml}
          ${itemsHtml}
          ${honestHtml}
        </div>`);
    }

    if (countLbl) {
      countLbl.textContent = q || cat !== "all" ? `符合 ${totalMatches} 項定義` : `共 ${totalMatches} 項名詞定義`;
    }

    if (!htmlParts.length) {
      content.innerHTML = `
        <div class="card empty-state">
          找不到包含「<strong>${esc(state.glossary.q)}</strong>」的名詞定義。<br/>
          <button id="gl-empty-reset" class="btn btn-sm" type="button" style="margin-top:10px;">清除搜尋並顯示全部</button>
        </div>`;
      const rb = document.getElementById("gl-empty-reset");
      if (rb) {
        rb.addEventListener("click", () => {
          state.glossary.q = "";
          state.glossary.cat = "all";
          const inp = document.getElementById("gl-search");
          if (inp) inp.value = "";
          document.querySelectorAll("[data-gl-cat]").forEach((b) => b.classList.toggle("active", b.dataset.glCat === "all"));
          renderGlossary();
        });
      }
      return;
    }

    content.innerHTML = htmlParts.join("");
    content.querySelectorAll("[data-jump-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.jumpTab));
    });
  }

  function setupGlossaryControls() {
    const inp = document.getElementById("gl-search");
    const clearBtn = document.getElementById("gl-clear-btn");
    if (inp) {
      inp.addEventListener("input", () => {
        state.glossary.q = inp.value;
        renderGlossary();
      });
    }
    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        state.glossary.q = "";
        if (inp) {
          inp.value = "";
          inp.focus();
        }
        renderGlossary();
      });
    }
    document.querySelectorAll("[data-gl-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.glossary.cat = btn.dataset.glCat;
        document.querySelectorAll("[data-gl-cat]").forEach((b) => b.classList.toggle("active", b === btn));
        renderGlossary();
      });
    });
    renderGlossary();
  }

  // ==================== Inline Click-to-Explain Glossary Popover ====================
  let glossaryIndex = null;
  let glPopoverEl = null;
  let glActiveAnchor = null;

  const GLOSSARY_ALIASES = {
    zone_CHEAP: "zone_BELOW_L",
    zone_FAIR_LOW: "zone_L_TO_MID",
    zone_FAIR_MID: "zone_MID_TO_H",
    zone_NEAR_HIGH: "zone_MID_TO_H",
    zone_NA: "confidence",
  };

  function getGlossaryEntry(rawKey) {
    if (!glossaryIndex) {
      glossaryIndex = new Map();
      for (const row of GLOSSARY_ZONES_ROWS) {
        if (!row.key) continue;
        glossaryIndex.set(row.key, {
          key: row.key,
          sectionId: "zones",
          title: row.name,
          preview: row.pill || "",
          def: `判定條件：${row.cond}。${row.desc}`,
          note: "",
        });
      }
      for (const sec of GLOSSARY_SECTIONS) {
        for (const it of sec.items || []) {
          if (!it.key) continue;
          glossaryIndex.set(it.key, {
            key: it.key,
            sectionId: sec.id,
            title: it.title,
            preview: it.preview || "",
            def: it.def || "",
            note: it.note || "",
          });
        }
      }
    }
    const k = GLOSSARY_ALIASES[rawKey] || rawKey;
    return glossaryIndex.get(k) || null;
  }

  function closeGlossaryPopover() {
    if (!glPopoverEl) return;
    glPopoverEl.classList.add("hidden");
    glActiveAnchor = null;
  }

  function openGlossaryPopover(anchor, key) {
    const entry = getGlossaryEntry(key);
    if (!entry || !glPopoverEl) return;

    glPopoverEl.innerHTML = `
      <div class="gl-pop-head">
        <div class="gl-pop-title">${esc(entry.title)}</div>
        <button type="button" class="gl-pop-close" aria-label="關閉名詞解釋">×</button>
      </div>
      ${entry.preview ? `<div class="gl-pop-preview">${entry.preview}</div>` : ""}
      <div class="gl-pop-def">${esc(entry.def)}</div>
      ${entry.note ? `<div class="gl-pop-note">${esc(entry.note)}</div>` : ""}
      <div class="gl-pop-foot">
        <button type="button" class="gl-pop-more-btn" data-gl-more-cat="${esc(entry.sectionId)}">在「名詞速查」查看完整分類 →</button>
      </div>
    `;
    glPopoverEl.classList.remove("hidden");
    glActiveAnchor = anchor;

    // Position relative to viewport with flip & clamping
    const rect = anchor.getBoundingClientRect();
    const popRect = glPopoverEl.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const gap = 8;

    let top = rect.bottom + gap;
    if (top + popRect.height > vh - 12 && rect.top - popRect.height - gap >= 12) {
      top = rect.top - popRect.height - gap;
    }
    top = Math.max(12, Math.min(vh - popRect.height - 12, top));

    let left = rect.left;
    if (left + popRect.width > vw - 12) {
      left = vw - popRect.width - 12;
    }
    left = Math.max(12, left);

    glPopoverEl.style.top = `${Math.round(top)}px`;
    glPopoverEl.style.left = `${Math.round(left)}px`;
  }

  function setupGlossaryPopover() {
    if (!glPopoverEl) {
      glPopoverEl = document.createElement("div");
      glPopoverEl.id = "gl-popover";
      glPopoverEl.className = "gl-popover hidden";
      glPopoverEl.setAttribute("role", "dialog");
      glPopoverEl.setAttribute("aria-live", "polite");
      document.body.appendChild(glPopoverEl);
    }

    document.addEventListener("click", (e) => {
      if (glPopoverEl && glPopoverEl.contains(e.target)) {
        if (e.target.closest(".gl-pop-close")) {
          closeGlossaryPopover();
          return;
        }
        const moreBtn = e.target.closest(".gl-pop-more-btn");
        if (moreBtn) {
          const secId = moreBtn.dataset.glMoreCat || "all";
          closeGlossaryPopover();
          state.glossary.q = "";
          state.glossary.cat = secId;
          const inp = document.getElementById("gl-search");
          if (inp) inp.value = "";
          document.querySelectorAll("[data-gl-cat]").forEach((b) => {
            b.classList.toggle("active", b.dataset.glCat === secId);
          });
          renderGlossary();
          switchTab("glossary");
        }
        return;
      }

      const trigger = e.target.closest("[data-gl-key]");
      if (!trigger || trigger.closest("#panel-glossary")) {
        closeGlossaryPopover();
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      if (trigger === glActiveAnchor && !glPopoverEl.classList.contains("hidden")) {
        closeGlossaryPopover();
      } else {
        openGlossaryPopover(trigger, trigger.dataset.glKey);
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeGlossaryPopover();
        return;
      }
      if ((e.key === "Enter" || e.key === " ") && e.target && e.target.matches && e.target.matches("[data-gl-key]") && !e.target.closest("#panel-glossary")) {
        e.preventDefault();
        const trigger = e.target;
        if (trigger === glActiveAnchor && !glPopoverEl.classList.contains("hidden")) {
          closeGlossaryPopover();
        } else {
          openGlossaryPopover(trigger, trigger.dataset.glKey);
        }
      }
    });

    window.addEventListener("resize", closeGlossaryPopover);
    let lastScrollY = window.scrollY;
    window.addEventListener("scroll", () => {
      if (glActiveAnchor && Math.abs(window.scrollY - lastScrollY) > 36) {
        closeGlossaryPopover();
      }
      lastScrollY = window.scrollY;
    }, { passive: true });
  }

  // ==================== Boot ====================
  async function init() {
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    updatePkBadge();
    setupSearchAutocomplete();
    setupPkControls();
    setupGlossaryControls();
    setupGlossaryPopover();

    try {
      const r = await fetch("/api/meta");
      state.meta = await r.json();
      document.getElementById("topbar-meta").textContent =
        `資料期別：${state.meta.latest_ym} 營收 · ${state.meta.latest_yq} 財報（${state.meta.summary.scored_complete.toLocaleString()} 家）`;
      renderMarketSummary();
      setupMarketControls();
    } catch (e) {
      document.getElementById("topbar-meta").textContent = "無法連線至本地伺服器";
    }

    await loadStockHealth(state.currentStockId);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
