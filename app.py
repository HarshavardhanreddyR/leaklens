"""LeakLens — Private Bank & UPI 'Silent Leak' Auditor (Flask Web / Desktop / Mobile PWA)."""
from __future__ import annotations

import io
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from flask import Flask, jsonify, request, render_template, send_file, send_from_directory

from config import (
    BASE_DIR,
    CATEGORIES,
    CURRENCY_SYMBOLS,
    DEFAULT_CURRENCY,
    MAX_UPLOAD_MB,
    OLLAMA_HOST,
    SAMPLE_DATA_DIR,
)
from services.ai_copilot import ask_money_copilot, check_ollama_status, explain_unknown_merchant
from services.auditor import run_full_audit
from services.cleaner import redact_pii
from services.doc_store import DocStore
from services.exporter import (
    build_star_schema_tables,
    generate_powerbi_excel_bytes,
    generate_powerbi_zip_bytes,
    generate_sanitized_csv_bytes,
)
from services.parser import detect_column_mapping, load_raw_dataframe, normalize_statement
from services.sql_store import SQLStore

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024

sql_store = SQLStore()
doc_store = DocStore()

# Temporary in-memory staging for upload column-mapping preview (kept local, never persisted raw)
_UPLOAD_STAGING: dict[str, dict[str, Any]] = {}


def _get_currency() -> tuple[str, str]:
    code = sql_store.get_setting("currency", DEFAULT_CURRENCY).upper()
    if code not in CURRENCY_SYMBOLS:
        code = "INR"
    return code, CURRENCY_SYMBOLS[code]


def _get_ollama_host() -> str:
    return sql_store.get_setting("ollama_host", OLLAMA_HOST).rstrip("/")


def _get_ollama_model() -> str:
    return sql_store.get_setting("ollama_model", "")


def _current_audit() -> tuple[pd.DataFrame, dict[str, Any]]:
    df = sql_store.get_all_transactions_df()
    dismissed = doc_store.get_dismissed_keys()
    return df, run_full_audit(df, dismissed_keys=dismissed)


@app.after_request
def _add_privacy_headers(resp: Any) -> Any:
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


@app.route("/")
def index() -> str:
    return render_template("index.html")


@app.route("/manifest.json")
def manifest() -> Any:
    return send_from_directory(BASE_DIR / "static", "manifest.json", mimetype="application/manifest+json")


@app.route("/sw.js")
def service_worker() -> Any:
    resp = send_from_directory(BASE_DIR / "static", "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/api/bootstrap")
def api_bootstrap() -> Any:
    df, audit = _current_audit()
    code, symbol = _get_currency()
    ollama_host = _get_ollama_host()
    ollama = check_ollama_status(ollama_host)
    sample_files = sorted(p.name for p in SAMPLE_DATA_DIR.glob("*") if p.suffix.lower() in (".csv", ".xlsx"))
    return jsonify({
        "audit": audit,
        "categories": CATEGORIES,
        "currency": {"code": code, "symbol": symbol, "options": CURRENCY_SYMBOLS},
        "imports": sql_store.list_imports(),
        "rules": doc_store.list_rules(),
        "ai_history": doc_store.list_ai_history(12),
        "storage": {"sql": "SQLite (leaklens.db)", "doc": doc_store.get_status()},
        "ollama": {**ollama, "selected_model": _get_ollama_model() or ollama.get("default_model", "")},
        "sample_files": sample_files,
        "has_data": not df.empty,
    })


@app.route("/api/dashboard")
def api_dashboard() -> Any:
    _, audit = _current_audit()
    return jsonify({"audit": audit, "imports": sql_store.list_imports()})


@app.route("/api/sample/load", methods=["POST"])
def api_load_sample() -> Any:
    """One-click load of realistic 6-month Indian Bank/UPI + messy Credit Card sample statements."""
    custom_rules = doc_store.list_rules()
    results = []
    targets = [
        ("hdfc_upi_6months.csv", "HDFC Savings + UPI"),
        ("credit_card_messy.xlsx", "ICICI Coral Card"),
    ]
    for fname, label in targets:
        path = SAMPLE_DATA_DIR / fname
        if not path.exists():
            continue
        raw_df = load_raw_dataframe(path.read_bytes(), fname)
        mapping = detect_column_mapping(raw_df)
        clean_df, summary = normalize_statement(raw_df, mapping, fname, label, custom_rules=custom_rules)
        ins = sql_store.insert_import(clean_df, fname, label)
        results.append({**ins, **summary})

    if not results:
        return jsonify({"error": "Sample files not found. Run scripts/generate_sample_data.py first."}), 404

    _, audit = _current_audit()
    return jsonify({"imported": results, "audit": audit, "imports": sql_store.list_imports()})


@app.route("/api/upload/preview", methods=["POST"])
def api_upload_preview() -> Any:
    """Parse uploaded CSV/XLSX and return auto-detected columns + sample preview rows."""
    if "file" not in request.files:
        return jsonify({"error": "No file attached."}), 400
    f = request.files["file"]
    if not f.filename:
        return jsonify({"error": "Empty filename."}), 400
    ext = Path(f.filename).suffix.lower()
    if ext not in (".csv", ".xlsx", ".xls", ".txt"):
        return jsonify({"error": "Unsupported file type. Upload a .csv, .xlsx, or .xls bank statement."}), 400

    raw_bytes = f.read()
    try:
        df = load_raw_dataframe(raw_bytes, f.filename)
    except Exception as exc:
        return jsonify({"error": f"Could not parse file: {exc}"}), 400

    if df.empty or len(df.columns) < 2:
        return jsonify({"error": "File looks empty or has fewer than 2 columns."}), 400

    mapping = detect_column_mapping(df)
    token = uuid.uuid4().hex
    # Keep at most 5 staged previews in memory
    if len(_UPLOAD_STAGING) >= 5:
        oldest = next(iter(_UPLOAD_STAGING))
        _UPLOAD_STAGING.pop(oldest, None)
    _UPLOAD_STAGING[token] = {"filename": f.filename, "df": df}

    # Include a privacy-redaction example from the actual file
    redaction_demo = []
    if mapping.get("desc_col") and mapping["desc_col"] in df.columns:
        for val in df[mapping["desc_col"]].dropna().astype(str).head(3):
            redaction_demo.append({"raw": val[:120], "redacted": redact_pii(val)[:120]})

    return jsonify({
        "token": token,
        "filename": f.filename,
        "mapping": mapping,
        "redaction_demo": redaction_demo,
    })


@app.route("/api/upload/commit", methods=["POST"])
def api_upload_commit() -> Any:
    """Apply confirmed column mapping, normalize & redact, insert into SQLite, and run audit."""
    body = request.get_json(force=True) or {}
    token = body.get("token", "")
    staged = _UPLOAD_STAGING.pop(token, None)
    if not staged:
        return jsonify({"error": "Preview expired. Please re-select the file."}), 400

    mapping = body.get("mapping") or {}
    account_label = (body.get("account_label") or "Primary Account").strip()
    custom_rules = doc_store.list_rules()

    try:
        clean_df, summary = normalize_statement(
            staged["df"], mapping, staged["filename"], account_label, custom_rules=custom_rules
        )
    except ValueError as exc:
        # Put back in staging so user can fix mapping
        _UPLOAD_STAGING[token] = staged
        return jsonify({"error": str(exc)}), 400

    ins = sql_store.insert_import(clean_df, staged["filename"], account_label)
    _, audit = _current_audit()
    return jsonify({"import": {**ins, **summary}, "audit": audit, "imports": sql_store.list_imports()})


@app.route("/api/imports/<int:import_id>", methods=["DELETE"])
def api_delete_import(import_id: int) -> Any:
    ok = sql_store.delete_import(import_id)
    if not ok:
        return jsonify({"error": "Import not found."}), 404
    _, audit = _current_audit()
    return jsonify({"deleted": True, "audit": audit, "imports": sql_store.list_imports()})


@app.route("/api/transactions")
def api_transactions() -> Any:
    res = sql_store.query_transactions(
        search=request.args.get("search", ""),
        category=request.args.get("category", ""),
        month=request.args.get("month", ""),
        direction=request.args.get("direction", ""),
        account=request.args.get("account", ""),
        sort_by=request.args.get("sort_by", "txn_date"),
        sort_dir=request.args.get("sort_dir", "desc"),
        page=int(request.args.get("page", 1)),
        per_page=min(200, max(10, int(request.args.get("per_page", 40)))),
    )
    return jsonify(res)


@app.route("/api/transactions/<int:txn_id>", methods=["PATCH"])
def api_update_transaction(txn_id: int) -> Any:
    body = request.get_json(force=True) or {}
    category = body.get("category")
    clean_merchant = body.get("clean_merchant")
    save_rule = bool(body.get("save_rule", False))

    if category and category not in CATEGORIES:
        return jsonify({"error": "Invalid category."}), 400

    updated = sql_store.update_transaction(txn_id, category=category, clean_merchant=clean_merchant)
    if not updated:
        return jsonify({"error": "Transaction not found."}), 404

    applied_count = 1
    created_rule = None
    if save_rule and category:
        pattern = (body.get("rule_pattern") or updated["clean_merchant"]).strip()
        created_rule = doc_store.upsert_rule(pattern, category, display_name=clean_merchant or "")
        applied_count = sql_store.apply_rule_to_existing(pattern, category, display_name=clean_merchant or "")

    _, audit = _current_audit()
    return jsonify({
        "transaction": updated,
        "rule": created_rule,
        "applied_count": applied_count,
        "audit": audit,
        "rules": doc_store.list_rules(),
    })


@app.route("/api/rules", methods=["GET", "POST"])
def api_rules() -> Any:
    if request.method == "GET":
        return jsonify({"rules": doc_store.list_rules()})
    body = request.get_json(force=True) or {}
    pattern = (body.get("pattern") or "").strip()
    category = (body.get("category") or "").strip()
    display_name = (body.get("display_name") or "").strip()
    if not pattern or category not in CATEGORIES:
        return jsonify({"error": "Provide a merchant keyword pattern and valid category."}), 400
    rule = doc_store.upsert_rule(pattern, category, display_name)
    affected = sql_store.apply_rule_to_existing(pattern, category, display_name)
    _, audit = _current_audit()
    return jsonify({"rule": rule, "applied_count": affected, "rules": doc_store.list_rules(), "audit": audit})


@app.route("/api/rules/<rule_id>", methods=["DELETE"])
def api_delete_rule(rule_id: str) -> Any:
    ok = doc_store.delete_rule(rule_id)
    if not ok:
        return jsonify({"error": "Rule not found."}), 404
    return jsonify({"deleted": True, "rules": doc_store.list_rules()})


@app.route("/api/leaks/<finding_key>/state", methods=["POST"])
def api_set_leak_state(finding_key: str) -> Any:
    body = request.get_json(force=True) or {}
    status = body.get("status", "safe")
    if status not in ("safe", "active"):
        return jsonify({"error": "Status must be 'safe' or 'active'."}), 400
    doc_store.set_leak_state(finding_key, status, note=str(body.get("note", ""))[:200])
    _, audit = _current_audit()
    return jsonify({"audit": audit})


@app.route("/api/ai/ask", methods=["POST"])
def api_ai_ask() -> Any:
    body = request.get_json(force=True) or {}
    question = (body.get("question") or "").strip()
    model = (body.get("model") or _get_ollama_model()).strip()
    _, symbol = _get_currency()
    try:
        res = ask_money_copilot(question, sql_store, host=_get_ollama_host(), model=model, currency_symbol=symbol)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": f"Query failed: {exc}"}), 400

    doc_store.add_ai_history(res["question"], res["sql"], res["answer"], res["engine"], res["row_count"])
    return jsonify({**res, "ai_history": doc_store.list_ai_history(12)})


@app.route("/api/ai/sql", methods=["POST"])
def api_ai_raw_sql() -> Any:
    """Allow power users to inspect & run custom read-only SQLite SELECT queries."""
    body = request.get_json(force=True) or {}
    sql = body.get("sql", "")
    try:
        res = sql_store.execute_readonly_sql(sql, row_limit=100)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(res)


@app.route("/api/ai/explain-merchant", methods=["POST"])
def api_explain_merchant() -> Any:
    body = request.get_json(force=True) or {}
    res = explain_unknown_merchant(
        redacted_narration=str(body.get("redacted_narration", "")),
        clean_merchant=str(body.get("clean_merchant", "")),
        host=_get_ollama_host(),
        model=_get_ollama_model(),
    )
    return jsonify(res)


@app.route("/api/settings", methods=["POST"])
def api_save_settings() -> Any:
    body = request.get_json(force=True) or {}
    if "currency" in body and body["currency"] in CURRENCY_SYMBOLS:
        sql_store.set_setting("currency", body["currency"])
    if "ollama_host" in body:
        host = str(body["ollama_host"]).strip().rstrip("/") or OLLAMA_HOST
        sql_store.set_setting("ollama_host", host)
    if "ollama_model" in body:
        sql_store.set_setting("ollama_model", str(body["ollama_model"]).strip())

    code, symbol = _get_currency()
    ollama = check_ollama_status(_get_ollama_host())
    return jsonify({
        "currency": {"code": code, "symbol": symbol, "options": CURRENCY_SYMBOLS},
        "ollama": {**ollama, "selected_model": _get_ollama_model() or ollama.get("default_model", "")},
    })


@app.route("/api/ollama/status")
def api_ollama_status() -> Any:
    host = request.args.get("host", _get_ollama_host())
    status = check_ollama_status(host)
    return jsonify({**status, "selected_model": _get_ollama_model() or status.get("default_model", "")})


@app.route("/api/export/powerbi-preview")
def api_powerbi_preview() -> Any:
    df, audit = _current_audit()
    tables = build_star_schema_tables(df, audit)
    summary = [
        {"name": name, "rows": int(len(tbl)), "columns": list(tbl.columns)}
        for name, tbl in tables.items()
    ]
    dax_path = BASE_DIR / "powerbi" / "dax_measures.dax"
    dax_text = dax_path.read_text(encoding="utf-8") if dax_path.exists() else ""
    return jsonify({"tables": summary, "dax": dax_text})


@app.route("/api/export/powerbi.zip")
def api_export_powerbi_zip() -> Any:
    df, audit = _current_audit()
    data = generate_powerbi_zip_bytes(df, audit)
    stamp = datetime.now().strftime("%Y-%m-%d")
    return send_file(
        io.BytesIO(data),
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"LeakLens_PowerBI_Pack_{stamp}.zip",
    )


@app.route("/api/export/powerbi.xlsx")
def api_export_powerbi_xlsx() -> Any:
    df, audit = _current_audit()
    data = generate_powerbi_excel_bytes(df, audit)
    stamp = datetime.now().strftime("%Y-%m-%d")
    return send_file(
        io.BytesIO(data),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"LeakLens_PowerBI_StarSchema_{stamp}.xlsx",
    )


@app.route("/api/export/transactions.csv")
def api_export_csv() -> Any:
    df = sql_store.get_all_transactions_df()
    data = generate_sanitized_csv_bytes(df)
    stamp = datetime.now().strftime("%Y-%m-%d")
    return send_file(
        io.BytesIO(data),
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"LeakLens_Sanitized_Transactions_{stamp}.csv",
    )


@app.route("/api/reset", methods=["POST"])
def api_reset() -> Any:
    sql_store.reset_all_transactions()
    doc_store.clear_all()
    _UPLOAD_STAGING.clear()
    _, audit = _current_audit()
    return jsonify({"reset": True, "audit": audit, "imports": [], "rules": [], "ai_history": []})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5055, debug=False)
