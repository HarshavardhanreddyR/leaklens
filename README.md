# LeakLens — Private Bank & UPI "Silent Leak" Auditor

A **100% privacy-first, offline-capable** desktop app & mobile PWA that ingests messy Bank, UPI, and Credit Card statements (CSV / Excel), strips sensitive PII locally, uncovers hidden money leaks with **Pandas + NumPy**, answers questions via a safe read-only **SQL + local Ollama copilot**, persists rules in **MongoDB** (with automatic local JSON fallback), and exports a ready-to-load **Power BI Star Schema Pack**.

---

## Skills & Architecture Showcase

| Layer | Tech Used | What It Does |
|---|---|---|
| **Backend API** | Python 3, Flask | Local-first REST API, upload staging, privacy headers |
| **Data Cleaning & ML** | Pandas, NumPy | Multi-bank preamble skipping, Indian `₹` parsing, merchant normalization, 6 leak detectors (cadence clustering, duplicate pairing, fee drain, micro-leaks, MAD robust Z-score anomalies, lifestyle creep) |
| **Relational DB** | SQLite (SQL) | Normalized `imports`, `transactions`, `app_settings` + strict `mode=ro` read-only SQL copilot |
| **Document DB** | MongoDB (`pymongo`) | Flexible custom merchant rules, leak review annotations, AI query history (auto-falls back to private `data/doc_store.json` if MongoDB isn't configured) |
| **Local AI** | Ollama (`localhost:11434`) | Natural-language → safe SQL + unknown merchant guessing (auto-falls back to smart deterministic local planner when Ollama is offline) |
| **BI & Reporting** | Power BI, `openpyxl` | One-click `.zip` with Star-Schema `.xlsx`, 6 CSVs, `dax_measures.dax`, and `README_PowerBI.md` |
| **Desktop & Mobile** | `pywebview` + PWA | Runs as a native desktop window via `desktop.py` AND installs on Android/iOS home screens via `manifest.json` + `sw.js` |
| **Frontend** | HTML5, CSS3, Vanilla JS | Zero external CDNs, dark/light mode, custom interactive SVG charts, responsive mobile bottom nav |

---

## Quick Start

### 1. Run as a Web / Mobile PWA Server
```bash
cd leaklens
pip install -r requirements.txt
python3 scripts/generate_sample_data.py   # already generated!
python3 app.py
```
Open **http://127.0.0.1:5055** and click **"Try 6-Month Sample Data"** to immediately explore all 6 leak detectors, charts, Ask AI SQL queries, and Power BI exports.

### 2. Run as a Native Desktop App
```bash
pip install pywebview   # optional, for borderless OS desktop window
python3 desktop.py
```

### 3. Enable Local Ollama AI (Optional)
```bash
# Install Ollama from https://ollama.com, then:
ollama pull llama3.2
ollama serve
```
LeakLens auto-detects Ollama at `http://localhost:11434` inside **Power BI & Setup → Test Ollama**. Only PII-sanitized schema metadata and redacted merchant strings are ever sent.

### 4. Connect MongoDB (Optional)
Copy `.env.example` to `.env` and set:
```env
MONGO_URI=mongodb://localhost:27017
MONGO_DB_NAME=leaklens
```
If left blank, LeakLens automatically uses the built-in local JSON document store (`data/doc_store.json`).

---

## The 6 Forensic "Silent Leak" Detectors

1. **Subscriptions & Silent Price Hikes** — Groups normalized merchants by Weekly / Monthly / Quarterly / Annual cadence with fuzzy amount & day tolerance; catches quiet jumps (e.g., `₹499 → ₹649`).
2. **Duplicate / Double-Debit Charges** — Catches identical merchant + amount charged twice within 48 hours.
3. **Avoidable Bank Fees & Penalties** — Flags SMS charges, minimum-balance penalties, card renewal fees, IMPS/ATM fees, forex markups, convenience fees, and GST on fees.
4. **Micro-Spend Drips** — Surfaces frequent small impulse payments (`≤ 200`) quietly compounding into thousands per year.
5. **Statistical Spending Anomalies** — Per-category robust MAD Z-score + IQR outlier fences so one giant bill doesn't mask other anomalies.
6. **Lifestyle / Category Creep & Weekend Surge** — Compares recent months against baseline discretionary spend and calculates your exact **weekend vs weekday daily spend multiplier**.

---

## Privacy Shield Guarantee

Every narration is sanitized locally on import:
- UPI VPAs (`swiggy@axisbank`) → `[VPA_REDACTED]`
- Card masks (`4111XXXXXX1234`) → `[CARD_REDACTED]`
- Phone numbers (`9876543210`) → `[PHONE_REDACTED]`
- UTR / ref IDs / long digits → `[ID_REDACTED]`
- The AI SQL engine opens SQLite strictly with `?mode=ro` + `PRAGMA query_only = ON` and blocks `raw_narration` as well as any write/DDL keywords.
- Service Worker caches **only** static app shell files — never `/api/` financial responses.

---

## Power BI Export Pack

Go to **Power BI & Setup → Download Full .ZIP Pack** to get:
- `LeakLens_PowerBI_StarSchema_YYYY-MM-DD.xlsx` (6 styled tables: `Transactions_Fact`, `Merchants_Dim`, `Date_Dim`, `Monthly_Summary`, `Leak_Findings`, `Category_Benchmarks`)
- `csv/*.csv` individual CSV tables
- `dax_measures.dax` ready-to-paste DAX measures
- `README_PowerBI.md` relationship & 3-page dashboard setup guide
