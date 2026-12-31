/* LeakLens Frontend App (Vanilla JS, 100% offline-capable PWA) */
(function () {
  "use strict";

  const state = {
    audit: null,
    categories: [],
    currency: { code: "INR", symbol: "₹", options: { INR: "₹", USD: "$", EUR: "€", GBP: "£" } },
    imports: [],
    rules: [],
    aiHistory: [],
    ollama: { online: false, host: "http://localhost:11434", models: [], selected_model: "" },
    storage: {},
    hasData: false,
    activeTab: "overview",
    leakFilter: "all",
    showSafeLeaks: false,
    txnPage: 1,
    txnSortBy: "txn_date",
    txnSortDir: "desc",
    txnCache: [],
    editingTxn: null,
    uploadToken: null,
    uploadColumns: [],
  };

  const TITLES = {
    overview: ["Audit Overview", "Spot recurring subscriptions, hidden fees, duplicates, and silent spend creep."],
    leaks: ["Silent Leaks", "Forensic findings ranked by severity and annualized cash impact."],
    transactions: ["Transactions & Rules", "Search, audit PII redaction, recategorize, and save permanent merchant rules."],
    ai: ["Ask AI (Local NL→SQL)", "Query your sanitized SQLite ledger in plain English via local Ollama or smart planner."],
    import: ["Import & Privacy Shield", "Drop CSV or Excel bank/UPI statements with live column detection & PII stripping."],
    powerbi: ["Power BI & Settings", "Export Star-Schema Excel/CSV packs, DAX measures, Ollama setup, and merchant rules."],
  };

  const LEAK_BADGE = {
    price_hike: ["Price Hike", "rose"],
    duplicate: ["Duplicate", "rose"],
    bank_fee: ["Bank Fee", "amber"],
    category_creep: ["Creep", "amber"],
    micro_leak: ["Micro-Leak", "sky"],
    anomaly: ["Anomaly", "rose"],
    subscription: ["Recurring", "sky"],
  };

  function $(id) { return document.getElementById(id); }

  function esc(str) {
    return String(str ?? "").replace(/[&<>"']/g, (m) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[m]));
  }

  function fmt(num, decimals = 0) {
    const val = Number(num) || 0;
    const locale = state.currency.code === "INR" ? "en-IN" : "en-US";
    return state.currency.symbol + val.toLocaleString(locale, {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
  }

  function toast(msg, isError = false) {
    const wrap = $("toast-container");
    const el = document.createElement("div");
    el.className = "toast" + (isError ? " error" : "");
    el.textContent = msg;
    wrap.appendChild(el);
    setTimeout(() => el.remove(), 3600);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  // --- Theme ---
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("leaklens-theme", theme);
    const isLight = theme === "light";
    $("theme-icon").textContent = isLight ? "🌙" : "☀️";
    $("theme-label").textContent = isLight ? "Dark Mode" : "Light Mode";
    $("mobile-theme-toggle").textContent = isLight ? "🌙" : "☀️";
  }

  function toggleTheme() {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(cur === "dark" ? "light" : "dark");
  }

  // --- Navigation ---
  function switchTab(tab) {
    state.activeTab = tab;
    document.querySelectorAll(".tab-panel").forEach((el) => el.classList.toggle("active", el.id === `tab-${tab}`));
    document.querySelectorAll(".nav-item, .mnav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tab);
    });
    const [title, sub] = TITLES[tab] || TITLES.overview;
    $("page-title").textContent = title;
    $("page-subtitle").textContent = sub;

    if (tab === "transactions") loadTransactions();
    if (tab === "powerbi") loadPowerBIPreview();
  }

  // --- Render All ---
  function renderStatusWidgets() {
    const o = state.ollama;
    const oEl = $("sidebar-ollama-status");
    oEl.innerHTML = o.online
      ? `<span class="status-dot online"></span><span>Ollama: ${esc(o.selected_model || "Ready")}</span>`
      : `<span class="status-dot offline"></span><span>Ollama Offline (Local Mode)</span>`;

    const docInfo = state.storage.doc || {};
    $("sidebar-db-status").innerHTML = docInfo.connected_mongo
      ? `<span class="status-dot online"></span><span>SQLite + MongoDB Live</span>`
      : `<span class="status-dot online"></span><span>SQLite + JSON Doc Store</span>`;

    $("ai-engine-pill").textContent = o.online && o.selected_model
      ? `Ollama Local: ${o.selected_model}`
      : "Smart Local SQL Planner (Offline)";

    $("setting-currency").value = state.currency.code;
    $("setting-ollama-host").value = o.host || "http://localhost:11434";
    const mSel = $("setting-ollama-model");
    if (o.models && o.models.length) {
      mSel.innerHTML = o.models.map((m) => `<option value="${esc(m)}" ${m === o.selected_model ? "selected" : ""}>${esc(m)}</option>`).join("");
      $("ollama-hint").textContent = `Connected! ${o.models.length} local model(s) detected.`;
    } else {
      mSel.innerHTML = `<option value="">No local Ollama model detected</option>`;
      $("ollama-hint").textContent = "Optional: Install Ollama locally (`ollama pull llama3.2`) for LLM phrasing & unknown merchant guessing. Smart local mode works right now!";
    }

    $("db-status-detail").textContent = `SQL: ${state.storage.sql || "SQLite"} • Docs: ${docInfo.message || "Local JSON store"}`;
    $("ai-history-store").textContent = docInfo.connected_mongo ? "Stored in MongoDB" : "Stored in Local JSON Doc Store";
  }

  function populateCategorySelects() {
    const opts = state.categories.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
    $("txn-category").innerHTML = `<option value="">All Categories</option>` + opts;
    $("rule-category").innerHTML = opts;
    $("modal-category").innerHTML = opts;
  }

  function renderOverview() {
    const a = state.audit;
    const empty = !a || !a.metrics || a.metrics.total_transactions === 0;
    $("empty-state").classList.toggle("hidden", !empty);
    $("dashboard-body").classList.toggle("hidden", empty);
    $("nav-leak-count").textContent = empty ? "0" : String(a.metrics.active_leaks);
    if (empty) return;

    const m = a.metrics;
    // Leak score ring
    const ring = $("score-ring-fg");
    const circ = 264;
    ring.style.strokeDashoffset = String(circ - (circ * m.leak_score) / 100);
    ring.style.stroke = m.leak_score >= 75 ? "var(--emerald)" : m.leak_score >= 50 ? "var(--amber)" : "var(--rose)";
    $("kpi-score").textContent = String(m.leak_score);
    $("kpi-grade").textContent = `Grade ${m.leak_grade}`;
    $("kpi-date-range").textContent = `${m.date_min} → ${m.date_max} (${m.months_covered} mo)`;

    $("kpi-reclaimable").textContent = fmt(m.annual_reclaimable);
    $("kpi-reclaimable-sub").textContent = `${m.active_leaks} active leaks · ~${fmt(m.monthly_reclaimable)}/mo`;

    $("kpi-spend").textContent = fmt(m.total_spend);
    $("kpi-savings-sub").textContent = `Income ${fmt(m.total_income)} · Savings ${m.savings_rate}%`;

    $("kpi-subs").textContent = fmt(m.subscription_monthly);
    $("kpi-subs-sub").textContent = `${m.subscription_count} recurring (~${fmt(m.subscription_monthly * 12)}/yr)`;

    $("kpi-fees").textContent = fmt(m.bank_fees_total + m.duplicate_total);
    $("kpi-weekend-sub").textContent = `Weekend spend: ${m.weekend_multiplier}× weekday avg`;
    $("dow-caption").textContent = m.weekend_multiplier >= 1.3
      ? `You spend ${m.weekend_multiplier}× more per day on weekends than weekdays`
      : "Spending is fairly balanced between weekdays and weekends";

    // Charts
    window.LeakCharts.renderMonthlyCashflow($("chart-monthly"), a.charts.monthly, fmt);
    window.LeakCharts.renderDonut($("chart-categories"), a.charts.categories, fmt);
    window.LeakCharts.renderHorizontalBars(
      $("chart-leak-breakdown"),
      a.charts.leak_breakdown,
      "label",
      "annual_impact",
      (item) => (item.type === "price_hike" || item.type === "duplicate") ? "#f43f5e" : item.type === "bank_fee" ? "#f59e0b" : "#38bdf8",
      fmt
    );
    window.LeakCharts.renderDayOfWeek($("chart-dow"), a.charts.dow_profile, fmt);

    // Top urgent leaks
    const top = (a.findings || []).filter((f) => f.status === "active").slice(0, 5);
    $("overview-top-leaks").innerHTML = top.length
      ? top.map(renderLeakCardHTML).join("")
      : `<div class="muted-sm">No active leaks flagged! Everything looks squeaky clean.</div>`;
    bindLeakActions($("overview-top-leaks"));
  }

  function renderLeakCardHTML(f) {
    const [label, badgeColor] = LEAK_BADGE[f.leak_type] || [f.leak_type, "sky"];
    const isSafe = f.status === "safe";
    const impactLabel = f.leak_type === "subscription"
      ? `${fmt(f.annual_impact)}/yr`
      : f.leak_type === "duplicate" || f.leak_type === "anomaly"
      ? `${fmt(f.annual_impact)} one-time`
      : `${fmt(f.annual_impact)}/yr leak`;

    return `
      <div class="leak-card sev-${esc(f.severity)} ${isSafe ? "is-safe" : ""}">
        <div class="leak-top">
          <div>
            <span class="badge ${badgeColor}">${esc(label)}</span>
            <span class="badge ${f.severity === "high" ? "rose" : f.severity === "medium" ? "amber" : "sky"}">${esc(f.severity)}</span>
          </div>
          <span class="leak-impact">${esc(impactLabel)}</span>
        </div>
        <div class="leak-title">${esc(f.title)}</div>
        <p class="leak-desc">${esc(f.description)}</p>
        <div class="leak-meta">
          <span class="muted-sm">${esc(f.category)} · ${f.evidence_count} txn(s)</span>
          <div class="btn-row">
            <button type="button" class="btn-ghost btn-sm" data-search-merchant="${esc(f.merchant)}">Inspect</button>
            <button type="button" class="btn-secondary btn-sm" data-toggle-leak="${esc(f.finding_key)}" data-next-status="${isSafe ? "active" : "safe"}">
              ${isSafe ? "Restore Leak" : "Mark Safe"}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  function bindLeakActions(root) {
    root.querySelectorAll("[data-toggle-leak]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const data = await api(`/api/leaks/${btn.dataset.toggleLeak}/state`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: btn.dataset.nextStatus }),
          });
          state.audit = data.audit;
          renderOverview();
          renderLeaks();
          toast(btn.dataset.nextStatus === "safe" ? "Marked safe — score updated!" : "Restored to active leaks.");
        } catch (err) { toast(err.message, true); }
      });
    });
    root.querySelectorAll("[data-search-merchant]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("txn-search").value = btn.dataset.searchMerchant;
        state.txnPage = 1;
        switchTab("transactions");
      });
    });
  }

  function renderLeaks() {
    const all = (state.audit && state.audit.findings) || [];
    const filtered = all.filter((f) => {
      if (!state.showSafeLeaks && f.status === "safe") return false;
      if (state.leakFilter !== "all" && f.leak_type !== state.leakFilter) return false;
      return true;
    });
    $("leaks-container").innerHTML = filtered.length
      ? filtered.map(renderLeakCardHTML).join("")
      : `<div class="card muted-sm">No leaks match this filter. Try another category or load sample data.</div>`;
    bindLeakActions($("leaks-container"));
  }

  // --- Transactions ---
  async function loadTransactions() {
    const params = new URLSearchParams({
      search: $("txn-search").value.trim(),
      month: $("txn-month").value,
      category: $("txn-category").value,
      direction: $("txn-direction").value,
      sort_by: state.txnSortBy,
      sort_dir: state.txnSortDir,
      page: String(state.txnPage),
      per_page: "35",
    });
    try {
      const data = await api(`/api/transactions?${params.toString()}`);
      state.txnCache = data.rows || [];

      const curMonth = $("txn-month").value;
      $("txn-month").innerHTML = `<option value="">All Months</option>` +
        (data.filters.months || []).map((m) => `<option value="${esc(m)}" ${m === curMonth ? "selected" : ""}>${esc(m)}</option>`).join("");

      const redactedOn = $("toggle-redact").checked;
      $("txn-tbody").innerHTML = state.txnCache.length
        ? state.txnCache.map((r) => {
            const narr = redactedOn ? r.redacted_narration : r.raw_narration;
            const isFee = r.category === "Bank Fees & Charges";
            return `
              <tr>
                <td style="white-space:nowrap;">${esc(r.txn_date)}</td>
                <td>
                  <div class="txn-merchant">${esc(r.clean_merchant)}</div>
                  <div class="txn-narr" title="${esc(narr)}">${esc(narr)}</div>
                </td>
                <td><span class="cat-tag ${isFee ? "fee" : ""}">${esc(r.category)}</span></td>
                <td class="muted-sm">${esc(r.account_label)}</td>
                <td class="num ${r.direction === "credit" ? "amt-credit" : "amt-debit"}">
                  ${r.direction === "credit" ? "+" : "-"}${esc(fmt(r.amount, 2))}
                </td>
                <td><button type="button" class="btn-secondary btn-sm" data-edit-id="${r.id}">Edit</button></td>
              </tr>
            `;
          }).join("")
        : `<tr><td colspan="6" style="text-align:center;color:var(--text-muted);padding:26px;">No matching transactions.</td></tr>`;

      $("txn-count-label").textContent = `${data.total} transaction(s)`;
      $("txn-page-label").textContent = `${data.page} / ${data.total_pages}`;
      $("txn-prev").disabled = data.page <= 1;
      $("txn-next").disabled = data.page >= data.total_pages;

      $("txn-tbody").querySelectorAll("[data-edit-id]").forEach((btn) => {
        btn.addEventListener("click", () => openEditModal(Number(btn.dataset.editId)));
      });
    } catch (err) {
      toast(err.message, true);
    }
  }

  function openEditModal(id) {
    const txn = state.txnCache.find((r) => r.id === id);
    if (!txn) return;
    state.editingTxn = txn;
    $("modal-narration").textContent = `Redacted: ${txn.redacted_narration}`;
    $("modal-merchant").value = txn.clean_merchant;
    $("modal-category").value = txn.category;
    $("modal-save-rule").checked = true;
    $("modal-ai-hint").textContent = "";
    $("edit-modal").classList.remove("hidden");
  }

  function closeEditModal() {
    $("edit-modal").classList.add("hidden");
    state.editingTxn = null;
  }

  // --- Ask AI ---
  function renderAIHistory() {
    const items = state.aiHistory || [];
    $("ai-history-list").innerHTML = items.length
      ? items.map((h) => `
          <div class="history-item" data-hist-q="${esc(h.question)}">
            <div class="history-q">${esc(h.question)}</div>
            <div class="history-meta">${esc(h.engine)} · ${h.row_count} row(s) · ${esc((h.created_at || "").replace("T", " "))}</div>
          </div>
        `).join("")
      : `<div class="muted-sm">No questions asked yet. Click any suggested chip above!</div>`;
    $("ai-history-list").querySelectorAll("[data-hist-q]").forEach((el) => {
      el.addEventListener("click", () => {
        $("ai-question-input").value = el.dataset.histQ;
        runAIQuestion(el.dataset.histQ);
      });
    });
  }

  function renderGenericTable(container, cols, rows) {
    if (!rows || !rows.length) {
      container.innerHTML = `<div class="muted-sm" style="padding:12px;">0 rows returned.</div>`;
      return;
    }
    const thead = `<tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>`;
    const tbody = rows.map((r) => `<tr>${cols.map((c) => {
      const v = r[c];
      const isNum = typeof v === "number";
      return `<td class="${isNum ? "num" : ""}">${esc(isNum ? (Number.isInteger(v) ? v : v.toLocaleString(undefined, { maximumFractionDigits: 2 })) : (v ?? ""))}</td>`;
    }).join("")}</tr>`).join("");
    container.innerHTML = `<table class="data-table"><thead>${thead}</thead><tbody>${tbody}</tbody></table>`;
  }

  function renderAIResult(data) {
    $("ai-result-card").classList.remove("hidden");
    $("ai-result-engine").textContent = data.engine || "sql";
    $("ai-result-answer").innerHTML = esc(data.answer || "Query complete.").replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    $("ai-sql-editor").value = data.sql || "";

    // Auto bar chart if first col is string and a numeric total col exists
    const chartEl = $("ai-result-chart");
    const rows = data.rows || [];
    const cols = data.columns || [];
    const numCol = cols.find((c) => c !== cols[0] && rows.some((r) => typeof r[c] === "number") && !/count|txn|occ|charge/i.test(c))
      || cols.find((c) => c !== cols[0] && rows.some((r) => typeof r[c] === "number"));

    if (rows.length >= 2 && cols.length >= 2 && numCol && typeof rows[0][cols[0]] === "string") {
      chartEl.classList.remove("hidden");
      window.LeakCharts.renderHorizontalBars(chartEl, rows.slice(0, 10), cols[0], numCol, "#38bdf8", (v) => fmt(v, 0));
    } else {
      chartEl.classList.add("hidden");
      chartEl.innerHTML = "";
    }

    renderGenericTable($("ai-result-table"), cols, rows);
  }

  async function runAIQuestion(q) {
    if (!q.trim()) return;
    $("ai-ask-btn").disabled = true;
    $("ai-ask-btn").textContent = "Thinking...";
    try {
      const data = await api("/api/ai/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q, model: state.ollama.selected_model }),
      });
      renderAIResult(data);
      state.aiHistory = data.ai_history || state.aiHistory;
      renderAIHistory();
    } catch (err) {
      toast(err.message, true);
    } finally {
      $("ai-ask-btn").disabled = false;
      $("ai-ask-btn").textContent = "Ask →";
    }
  }

  // --- Imports ---
  function renderImports() {
    const items = state.imports || [];
    $("import-history-wrap").innerHTML = items.length
      ? `<table class="data-table">
          <thead><tr><th>File</th><th>Account</th><th>Date Range</th><th class="num">Inserted</th><th class="num">Dupes Skipped</th><th>Action</th></tr></thead>
          <tbody>${items.map((i) => `
            <tr>
              <td><strong>${esc(i.filename)}</strong></td>
              <td>${esc(i.account_label)}</td>
              <td class="muted-sm">${esc(i.date_min)} → ${esc(i.date_max)}</td>
              <td class="num">${i.rows_inserted}</td>
              <td class="num muted-sm">${i.rows_duplicate}</td>
              <td><button type="button" class="btn-danger btn-sm" data-del-import="${i.id}">Delete</button></td>
            </tr>`).join("")}
          </tbody>
        </table>`
      : `<div class="muted-sm">No statements imported yet.</div>`;

    $("import-history-wrap").querySelectorAll("[data-del-import]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Remove this imported statement and all its transactions?")) return;
        try {
          const data = await api(`/api/imports/${btn.dataset.delImport}`, { method: "DELETE" });
          state.audit = data.audit;
          state.imports = data.imports;
          renderOverview();
          renderLeaks();
          renderImports();
          toast("Import deleted.");
        } catch (err) { toast(err.message, true); }
      });
    });
  }

  async function loadSampleData() {
    try {
      toast("Loading 6-month Indian Bank/UPI + Credit Card samples...");
      const data = await api("/api/sample/load", { method: "POST" });
      state.audit = data.audit;
      state.imports = data.imports;
      state.hasData = true;
      renderOverview();
      renderLeaks();
      renderImports();
      switchTab("overview");
      toast(`Sample loaded! Found ${data.audit.metrics.active_leaks} silent leaks.`);
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function uploadPreviewFile(file) {
    const fd = new FormData();
    fd.append("file", file);
    try {
      const data = await api("/api/upload/preview", { method: "POST", body: fd });
      state.uploadToken = data.token;
      const m = data.mapping;
      state.uploadColumns = m.columns;
      $("map-filename").textContent = data.filename;
      $("map-stats").textContent = `Detected ${m.row_count} rows · ${m.columns.length} columns · Mode: ${m.mode === "split" ? "Separate Debit/Credit" : "Single Amount"}`;

      const fillSel = (id, selected, allowEmpty = false) => {
        const el = $(id);
        el.innerHTML = (allowEmpty ? `<option value="">— None —</option>` : "") +
          m.columns.map((c) => `<option value="${esc(c)}" ${c === selected ? "selected" : ""}>${esc(c)}</option>`).join("");
      };
      $("map-mode").value = m.mode;
      fillSel("map-date", m.date_col);
      fillSel("map-desc", m.desc_col);
      fillSel("map-debit", m.debit_col, true);
      fillSel("map-credit", m.credit_col, true);
      fillSel("map-amount", m.amount_col, true);
      fillSel("map-drcr", m.drcr_col, true);
      fillSel("map-balance", m.balance_col, true);
      syncMapModeUI();

      renderGenericTable($("map-preview-table"), m.columns, m.sample_rows);

      if (data.redaction_demo && data.redaction_demo.length) {
        $("redaction-preview-box").classList.remove("hidden");
        $("redaction-preview-box").innerHTML = `<strong>Live preview from your file:</strong><br/>` +
          data.redaction_demo.map((d) => `<div style="margin-top:6px;"><span style="color:var(--rose);">RAW:</span> ${esc(d.raw)}<br/><span style="color:var(--emerald);">SAFE:</span> ${esc(d.redacted)}</div>`).join("");
      }

      $("mapping-card").classList.remove("hidden");
      $("mapping-card").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      toast(err.message, true);
    }
  }

  function syncMapModeUI() {
    const isSplit = $("map-mode").value === "split";
    document.querySelectorAll(".split-only").forEach((el) => el.classList.toggle("hidden", !isSplit));
    document.querySelectorAll(".single-only").forEach((el) => el.classList.toggle("hidden", isSplit));
  }

  // --- Rules & Power BI ---
  function renderRules() {
    const items = state.rules || [];
    $("rules-list").innerHTML = items.length
      ? items.map((r) => `
          <div class="rule-row">
            <span><strong>${esc(r.pattern)}</strong> → <span class="cat-tag">${esc(r.category)}</span></span>
            <button type="button" class="btn-ghost btn-sm" data-del-rule="${esc(r.id)}">✕</button>
          </div>
        `).join("")
      : `<div class="muted-sm">No custom rules saved yet. Edit any transaction to create one!</div>`;

    $("rules-list").querySelectorAll("[data-del-rule]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const data = await api(`/api/rules/${btn.dataset.delRule}`, { method: "DELETE" });
        state.rules = data.rules;
        renderRules();
      });
    });
  }

  async function loadPowerBIPreview() {
    try {
      const data = await api("/api/export/powerbi-preview");
      $("pbi-tables-grid").innerHTML = data.tables.map((t) => `
        <div class="schema-card">
          <div class="schema-name">${esc(t.name)}</div>
          <div class="schema-rows">${t.rows} row(s)</div>
          <div class="schema-cols">${esc(t.columns.join(", "))}</div>
        </div>
      `).join("");
      $("pbi-dax-block").textContent = data.dax || "// DAX measures unavailable";
    } catch (err) {
      toast(err.message, true);
    }
  }

  // --- Event wiring ---
  function bindEvents() {
    // Theme
    $("theme-toggle").addEventListener("click", toggleTheme);
    $("mobile-theme-toggle").addEventListener("click", toggleTheme);

    // Nav
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    $("btn-top-import").addEventListener("click", () => switchTab("import"));
    $("btn-hero-upload").addEventListener("click", () => switchTab("import"));
    $("btn-view-all-leaks").addEventListener("click", () => switchTab("leaks"));

    // Load sample data
    $("btn-load-sample").addEventListener("click", loadSampleData);
    $("btn-load-sample-2").addEventListener("click", loadSampleData);

    // Leak filters
    $("leak-type-filters").querySelectorAll(".chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        $("leak-type-filters").querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        state.leakFilter = chip.dataset.type;
        renderLeaks();
      });
    });
    $("toggle-show-safe").addEventListener("change", (e) => {
      state.showSafeLeaks = e.target.checked;
      renderLeaks();
    });

    // Transactions controls
    let searchTimer;
    $("txn-search").addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { state.txnPage = 1; loadTransactions(); }, 200);
    });
    ["txn-month", "txn-category", "txn-direction"].forEach((id) => {
      $(id).addEventListener("change", () => { state.txnPage = 1; loadTransactions(); });
    });
    $("toggle-redact").addEventListener("change", loadTransactions);
    $("txn-prev").addEventListener("click", () => { if (state.txnPage > 1) { state.txnPage--; loadTransactions(); } });
    $("txn-next").addEventListener("click", () => { state.txnPage++; loadTransactions(); });
    document.querySelectorAll("th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const col = th.dataset.sort;
        if (state.txnSortBy === col) state.txnSortDir = state.txnSortDir === "asc" ? "desc" : "asc";
        else { state.txnSortBy = col; state.txnSortDir = col === "clean_merchant" ? "asc" : "desc"; }
        loadTransactions();
      });
    });

    // Edit Modal
    $("btn-close-modal").addEventListener("click", closeEditModal);
    $("btn-modal-cancel").addEventListener("click", closeEditModal);
    $("btn-modal-ai-guess").addEventListener("click", async () => {
      if (!state.editingTxn) return;
      $("modal-ai-hint").textContent = "Asking local Ollama...";
      try {
        const res = await api("/api/ai/explain-merchant", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            redacted_narration: state.editingTxn.redacted_narration,
            clean_merchant: $("modal-merchant").value,
          }),
        });
        $("modal-merchant").value = res.display_name;
        $("modal-category").value = res.category;
        $("modal-ai-hint").textContent = `${res.engine}: ${res.reason}`;
      } catch (err) { $("modal-ai-hint").textContent = err.message; }
    });
    $("btn-modal-save").addEventListener("click", async () => {
      if (!state.editingTxn) return;
      try {
        const data = await api(`/api/transactions/${state.editingTxn.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            clean_merchant: $("modal-merchant").value.trim(),
            category: $("modal-category").value,
            save_rule: $("modal-save-rule").checked,
            rule_pattern: state.editingTxn.clean_merchant,
          }),
        });
        state.audit = data.audit;
        state.rules = data.rules;
        closeEditModal();
        renderOverview();
        renderLeaks();
        renderRules();
        loadTransactions();
        toast(`Saved! Updated ${data.applied_count} transaction(s).`);
      } catch (err) { toast(err.message, true); }
    });

    // Ask AI
    $("ai-suggestions").querySelectorAll(".chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        $("ai-question-input").value = chip.dataset.q;
        runAIQuestion(chip.dataset.q);
      });
    });
    $("ai-ask-form").addEventListener("submit", (e) => {
      e.preventDefault();
      runAIQuestion($("ai-question-input").value);
    });
    $("btn-run-sql").addEventListener("click", async () => {
      try {
        const data = await api("/api/ai/sql", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ sql: $("ai-sql-editor").value }),
        });
        renderAIResult({ ...data, answer: `Custom read-only SQL returned **${data.row_count}** row(s).`, engine: "manual_sql_ro" });
      } catch (err) { toast(err.message, true); }
    });

    // Dropzone & Upload Mapping
    const dz = $("upload-dropzone");
    $("btn-browse-file").addEventListener("click", () => $("file-input").click());
    $("file-input").addEventListener("change", (e) => {
      if (e.target.files[0]) uploadPreviewFile(e.target.files[0]);
      e.target.value = "";
    });
    ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("dragover"); }));
    ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("dragover"); }));
    dz.addEventListener("drop", (e) => {
      if (e.dataTransfer.files[0]) uploadPreviewFile(e.dataTransfer.files[0]);
    });
    $("map-mode").addEventListener("change", syncMapModeUI);
    $("btn-cancel-map").addEventListener("click", () => $("mapping-card").classList.add("hidden"));
    $("btn-commit-import").addEventListener("click", async () => {
      try {
        const payload = {
          token: state.uploadToken,
          account_label: $("map-account").value.trim() || "Primary Account",
          mapping: {
            mode: $("map-mode").value,
            date_col: $("map-date").value,
            desc_col: $("map-desc").value,
            debit_col: $("map-debit").value || null,
            credit_col: $("map-credit").value || null,
            amount_col: $("map-amount").value || null,
            drcr_col: $("map-drcr").value || null,
            balance_col: $("map-balance").value || null,
            credit_card_positive_is_debit: $("map-cc-pos-debit").checked,
          },
        };
        const data = await api("/api/upload/commit", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        state.audit = data.audit;
        state.imports = data.imports;
        $("mapping-card").classList.add("hidden");
        renderOverview();
        renderLeaks();
        renderImports();
        switchTab("overview");
        toast(`Imported ${data.import.rows_inserted} txns (${data.import.rows_duplicate} duplicates skipped)!`);
      } catch (err) { toast(err.message, true); }
    });

    // Settings, Rules, DAX, Reset
    $("btn-copy-dax").addEventListener("click", async () => {
      await navigator.clipboard.writeText($("pbi-dax-block").textContent);
      toast("DAX measures copied to clipboard!");
    });
    $("btn-save-settings").addEventListener("click", async () => {
      try {
        const data = await api("/api/settings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            currency: $("setting-currency").value,
            ollama_host: $("setting-ollama-host").value.trim(),
            ollama_model: $("setting-ollama-model").value,
          }),
        });
        state.currency = data.currency;
        state.ollama = data.ollama;
        renderStatusWidgets();
        renderOverview();
        renderLeaks();
        toast("Settings saved.");
      } catch (err) { toast(err.message, true); }
    });
    $("btn-test-ollama").addEventListener("click", async () => {
      try {
        const host = encodeURIComponent($("setting-ollama-host").value.trim());
        const data = await api(`/api/ollama/status?host=${host}`);
        state.ollama = data;
        renderStatusWidgets();
        toast(data.online ? `Ollama online! (${data.models.length} model(s))` : "Ollama not reachable at that host.", !data.online);
      } catch (err) { toast(err.message, true); }
    });
    $("rule-add-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const data = await api("/api/rules", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pattern: $("rule-pattern").value.trim(), category: $("rule-category").value }),
        });
        $("rule-pattern").value = "";
        state.rules = data.rules;
        state.audit = data.audit;
        renderRules();
        renderOverview();
        renderLeaks();
        toast(`Rule saved — updated ${data.applied_count} transaction(s).`);
      } catch (err) { toast(err.message, true); }
    });
    $("btn-reset-all").addEventListener("click", async () => {
      if (!confirm("Delete ALL imported transactions, rules, and AI history?")) return;
      const data = await api("/api/reset", { method: "POST" });
      state.audit = data.audit;
      state.imports = [];
      state.rules = [];
      state.aiHistory = [];
      renderOverview();
      renderLeaks();
      renderImports();
      renderRules();
      renderAIHistory();
      toast("All local data cleared.");
    });
  }

  async function init() {
    applyTheme(localStorage.getItem("leaklens-theme") || "dark");
    bindEvents();
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    try {
      const data = await api("/api/bootstrap");
      state.audit = data.audit;
      state.categories = data.categories;
      state.currency = data.currency;
      state.imports = data.imports;
      state.rules = data.rules;
      state.aiHistory = data.ai_history;
      state.storage = data.storage;
      state.ollama = data.ollama;
      state.hasData = data.has_data;

      populateCategorySelects();
      renderStatusWidgets();
      renderOverview();
      renderLeaks();
      renderImports();
      renderRules();
      renderAIHistory();
    } catch (err) {
      toast("Failed to initialize LeakLens: " + err.message, true);
    }
  }

  init();
})();
