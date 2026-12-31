/* LeakLens Offline SVG Chart Library (zero external dependencies) */
window.LeakCharts = (function () {
  const PALETTE = [
    "#10b981", "#38bdf8", "#f43f5e", "#f59e0b", "#818cf8",
    "#14b8a6", "#fb7185", "#a78bfa", "#34d399", "#fbbf24"
  ];

  function esc(str) {
    return String(str ?? "").replace(/[&<>"']/g, (m) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[m]));
  }

  function shortNum(v) {
    const abs = Math.abs(v);
    if (abs >= 1e7) return (v / 1e7).toFixed(1) + "Cr";
    if (abs >= 1e5) return (v / 1e5).toFixed(1) + "L";
    if (abs >= 1e3) return (v / 1e3).toFixed(1) + "k";
    return Math.round(v).toString();
  }

  function attachTooltips(container) {
    const tip = document.getElementById("chart-tooltip");
    if (!tip) return;
    container.querySelectorAll("[data-tip]").forEach((el) => {
      el.addEventListener("mouseenter", () => {
        tip.innerHTML = el.getAttribute("data-tip");
        tip.classList.remove("hidden");
      });
      el.addEventListener("mousemove", (e) => {
        tip.style.left = Math.min(window.innerWidth - 220, e.clientX + 14) + "px";
        tip.style.top = Math.max(10, e.clientY - 40) + "px";
      });
      el.addEventListener("mouseleave", () => tip.classList.add("hidden"));
    });
  }

  function emptyState(container, msg) {
    container.innerHTML = `<div style="display:grid;place-items:center;min-height:180px;color:var(--text-dim);font-size:0.84rem;">${esc(msg)}</div>`;
  }

  function renderMonthlyCashflow(container, data, fmt) {
    if (!container) return;
    if (!data || !data.length) return emptyState(container, "No monthly data yet");

    const W = 600, H = 240;
    const pad = { top: 18, right: 16, bottom: 32, left: 52 };
    const iw = W - pad.left - pad.right;
    const ih = H - pad.top - pad.bottom;
    const maxVal = Math.max(1, ...data.flatMap((d) => [d.income, d.spend, d.invested])) * 1.12;

    const groupW = iw / data.length;
    const barW = Math.min(18, Math.max(6, (groupW - 14) / 3));

    let grid = "";
    for (let i = 0; i <= 4; i++) {
      const y = pad.top + ih - (ih * i) / 4;
      const val = (maxVal * i) / 4;
      grid += `<line x1="${pad.left}" x2="${W - pad.right}" y1="${y}" y2="${y}" stroke="currentColor" stroke-opacity="0.09" />`;
      grid += `<text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="var(--text-dim)">${shortNum(val)}</text>`;
    }

    let bars = "";
    data.forEach((d, idx) => {
      const cx = pad.left + idx * groupW + groupW / 2;
      const series = [
        { k: "Income", v: d.income, c: "#10b981", dx: -barW * 1.5 - 2 },
        { k: "Living Spend", v: d.spend, c: "#f43f5e", dx: -barW / 2 },
        { k: "Invested", v: d.invested, c: "#38bdf8", dx: barW / 2 + 2 }
      ];
      series.forEach((s) => {
        const bh = Math.max(0, (s.v / maxVal) * ih);
        const y = pad.top + ih - bh;
        const tip = `<strong>${esc(d.month)}</strong><br/>${s.k}: ${esc(fmt(s.v))}`;
        bars += `<rect x="${cx + s.dx}" y="${y}" width="${barW}" height="${bh}" rx="3" fill="${s.c}" data-tip="${esc(tip)}" style="cursor:pointer;transition:opacity 0.15s;" />`;
      });
      const label = d.month.slice(5) + "/" + d.month.slice(2, 4);
      bars += `<text x="${cx}" y="${H - 10}" text-anchor="middle" font-size="11" fill="var(--text-muted)">${esc(label)}</text>`;
    });

    container.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${grid}${bars}</svg>`;
    attachTooltips(container);
  }

  function renderDonut(container, categories, fmt) {
    if (!container) return;
    if (!categories || !categories.length) return emptyState(container, "No spending categories yet");

    const top = categories.slice(0, 7);
    const otherAmt = categories.slice(7).reduce((a, c) => a + c.amount, 0);
    const total = categories.reduce((a, c) => a + c.amount, 0) || 1;
    const slices = otherAmt > 0 ? [...top, { category: "Other Categories", amount: otherAmt, pct: +(otherAmt / total * 100).toFixed(1) }] : top;

    const R = 64, C = 2 * Math.PI * R;
    let offset = 0;
    let segs = "";
    let legend = "";

    slices.forEach((s, i) => {
      const color = PALETTE[i % PALETTE.length];
      const frac = s.amount / total;
      const len = Math.max(0, frac * C);
      const tip = `<strong>${esc(s.category)}</strong><br/>${esc(fmt(s.amount))} (${s.pct}%)`;
      segs += `<circle cx="90" cy="90" r="${R}" fill="none" stroke="${color}" stroke-width="22" stroke-dasharray="${len} ${C}" stroke-dashoffset="${-offset}" transform="rotate(-90 90 90)" data-tip="${esc(tip)}" style="cursor:pointer;" />`;
      offset += len;

      legend += `<div class="legend-row" data-tip="${esc(tip)}">
        <span class="legend-left"><i class="swatch" style="background:${color};flex-shrink:0;"></i><span class="legend-name">${esc(s.category)}</span></span>
        <span class="legend-val">${s.pct}%</span>
      </div>`;
    });

    container.innerHTML = `
      <svg viewBox="0 0 180 180" style="width:175px;height:175px;">
        ${segs}
        <text x="90" y="86" text-anchor="middle" font-size="11" fill="var(--text-muted)">Total Spend</text>
        <text x="90" y="106" text-anchor="middle" font-size="14" font-weight="700" fill="var(--text)">${esc(shortNum(total))}</text>
      </svg>
      <div class="donut-legend">${legend}</div>
    `;
    attachTooltips(container);
  }

  function renderHorizontalBars(container, items, labelKey, valKey, colorFn, fmt) {
    if (!container) return;
    if (!items || !items.length) return emptyState(container, "Nothing flagged yet — great job!");

    const maxVal = Math.max(1, ...items.map((x) => Math.abs(Number(x[valKey]) || 0)));
    const rows = items.slice(0, 10).map((item, idx) => {
      const val = Number(item[valKey]) || 0;
      const pct = Math.max(2, (Math.abs(val) / maxVal) * 100);
      const color = typeof colorFn === "function" ? colorFn(item, idx) : (colorFn || PALETTE[idx % PALETTE.length]);
      const extra = item.count ? ` · ${item.count} finding(s)` : "";
      const tip = `<strong>${esc(item[labelKey])}</strong><br/>${esc(fmt(val))}${esc(extra)}`;
      return `
        <div style="margin-bottom:10px;" data-tip="${esc(tip)}">
          <div style="display:flex;justify-content:space-between;font-size:0.8rem;margin-bottom:4px;gap:10px;">
            <span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600;">${esc(item[labelKey])}</span>
            <span style="font-variant-numeric:tabular-nums;color:var(--text-muted);white-space:nowrap;">${esc(fmt(val))}</span>
          </div>
          <div style="height:9px;background:var(--border);border-radius:999px;overflow:hidden;">
            <div style="height:100%;width:${pct}%;background:${color};border-radius:999px;transition:width 0.4s ease;"></div>
          </div>
        </div>
      `;
    }).join("");

    container.innerHTML = `<div style="padding-top:4px;">${rows}</div>`;
    attachTooltips(container);
  }

  function renderDayOfWeek(container, dowData, fmt) {
    if (!container) return;
    if (!dowData || !dowData.length) return emptyState(container, "No weekday data yet");

    const W = 560, H = 225;
    const pad = { top: 20, right: 16, bottom: 32, left: 50 };
    const iw = W - pad.left - pad.right;
    const ih = H - pad.top - pad.bottom;
    const maxVal = Math.max(1, ...dowData.map((d) => d.amount)) * 1.15;
    const step = iw / dowData.length;
    const barW = Math.min(44, step * 0.62);

    let html = "";
    for (let i = 0; i <= 3; i++) {
      const y = pad.top + ih - (ih * i) / 3;
      html += `<line x1="${pad.left}" x2="${W - pad.right}" y1="${y}" y2="${y}" stroke="currentColor" stroke-opacity="0.09" />`;
      html += `<text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="var(--text-dim)">${shortNum((maxVal * i) / 3)}</text>`;
    }

    dowData.forEach((d, i) => {
      const cx = pad.left + i * step + step / 2;
      const bh = (d.amount / maxVal) * ih;
      const y = pad.top + ih - bh;
      const color = d.is_weekend ? "#f59e0b" : "#38bdf8";
      const tag = d.is_weekend ? " (Weekend)" : "";
      const tip = `<strong>${esc(d.day)}${tag}</strong><br/>Total: ${esc(fmt(d.amount))}`;
      html += `<rect x="${cx - barW / 2}" y="${y}" width="${barW}" height="${bh}" rx="6" fill="${color}" data-tip="${esc(tip)}" style="cursor:pointer;" />`;
      html += `<text x="${cx}" y="${H - 10}" text-anchor="middle" font-size="11.5" font-weight="${d.is_weekend ? "700" : "500"}" fill="${d.is_weekend ? "#f59e0b" : "var(--text-muted)"}">${esc(d.day)}</text>`;
    });

    container.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${html}</svg>`;
    attachTooltips(container);
  }

  return {
    renderMonthlyCashflow,
    renderDonut,
    renderHorizontalBars,
    renderDayOfWeek,
    PALETTE,
  };
})();
