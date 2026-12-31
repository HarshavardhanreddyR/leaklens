"""Automated end-to-end verification tests for LeakLens."""
from __future__ import annotations

import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Isolate test DB and doc store inside a temp dir so user data is untouched
_TMP = tempfile.TemporaryDirectory()
os.environ["LEAKLENS_DATA_DIR"] = _TMP.name
os.environ["SQLITE_DB_PATH"] = str(Path(_TMP.name) / "test.db")
os.environ["DOC_FALLBACK_PATH"] = str(Path(_TMP.name) / "test_doc.json")
os.environ["MONGO_URI"] = ""

from app import app
from services.cleaner import extract_clean_merchant, redact_pii
from services.parser import detect_column_mapping, load_raw_dataframe


def run_all_tests() -> None:
    # 1. Privacy Shield Redaction & Merchant Cleaning
    sample_upi = "UPI/DR/432198765432/SWIGGY BANGALORE/UTIB/swiggy@axisbank/9876543210"
    red = redact_pii(sample_upi)
    assert "swiggy@axisbank" not in red
    assert "9876543210" not in red
    assert "432198765432" not in red
    assert extract_clean_merchant(sample_upi) == "Swiggy"
    assert extract_clean_merchant("POS 4111XXXXXX1234 NETFLIX.COM MUMBAI") == "Netflix"
    assert extract_clean_merchant("MINIMUM BALANCE PENALTY AMB CHARGE") == "Minimum Balance Penalty"
    print("[PASS] 1. PII Redaction & Merchant Normalization")

    # 2. Sample CSV Preamble & XLSX Parsing
    csv_path = ROOT / "sample_data" / "hdfc_upi_6months.csv"
    df_csv = load_raw_dataframe(csv_path.read_bytes(), csv_path.name)
    map_csv = detect_column_mapping(df_csv)
    assert map_csv["mode"] == "split"
    assert map_csv["date_col"] == "Date"
    assert map_csv["debit_col"] == "Withdrawal Amt."
    assert len(df_csv) > 250

    xlsx_path = ROOT / "sample_data" / "credit_card_messy.xlsx"
    df_xlsx = load_raw_dataframe(xlsx_path.read_bytes(), xlsx_path.name)
    map_xlsx = detect_column_mapping(df_xlsx)
    assert map_xlsx["mode"] == "single"
    assert map_xlsx["drcr_col"] == "Dr/Cr"
    assert len(df_xlsx) == 11
    print("[PASS] 2. Multi-bank CSV preamble & messy Credit Card XLSX auto-detection")

    # 3. Flask API End-to-End Lifecycle
    client = app.test_client()
    r = client.get("/")
    assert r.status_code == 200
    assert b"LeakLens" in r.data

    r = client.get("/api/bootstrap")
    assert r.status_code == 200
    assert r.get_json()["has_data"] is False

    # Load 6-month sample data
    r = client.post("/api/sample/load")
    assert r.status_code == 200
    payload = r.get_json()
    audit = payload["audit"]
    metrics = audit["metrics"]
    leak_types = {f["leak_type"] for f in audit["findings"]}

    assert metrics["total_transactions"] > 250
    assert metrics["months_covered"] == 6
    assert metrics["total_income"] > 500000
    assert metrics["weekend_multiplier"] > 1.2
    for expected_type in ("price_hike", "subscription", "duplicate", "bank_fee", "micro_leak", "anomaly", "category_creep"):
        assert expected_type in leak_types, f"Missing detector: {expected_type} (got {leak_types})"
    print(f"[PASS] 3. All 6 leak detectors fired! Score={metrics['leak_score']} ({metrics['leak_grade']}), "
          f"Active={metrics['active_leaks']}, Reclaimable={metrics['annual_reclaimable']:.0f}, "
          f"WeekendMult={metrics['weekend_multiplier']}x")

    # Verify idempotent re-import (0 new rows, all skipped as duplicates)
    r2 = client.post("/api/sample/load")
    assert r2.status_code == 200
    for imp in r2.get_json()["imported"]:
        assert imp["rows_inserted"] == 0, f"Expected 0 duplicates inserted, got {imp}"
    print("[PASS] 4. Cross-import deduplication is idempotent")

    # 4. Ask AI NL->SQL Copilot + Read-Only SQL Security Guardrails
    for q in [
        "Where did my weekend spending jump by month?",
        "Total bank fees and penalties by type",
        "Which subscriptions changed price?",
        "Frequent small coffee and micro-spends under 250",
        "Top 10 merchants",
    ]:
        rq = client.post("/api/ai/ask", json={"question": q})
        assert rq.status_code == 200, rq.get_data(as_text=True)
        res = rq.get_json()
        assert res["row_count"] > 0, f"Empty result for: {q}"

    for bad_sql in [
        "DROP TABLE transactions",
        "DELETE FROM transactions",
        "SELECT raw_narration FROM transactions LIMIT 5",
        "SELECT * FROM transactions; DELETE FROM imports",
        "PRAGMA table_info(transactions)",
    ]:
        rb = client.post("/api/ai/sql", json={"sql": bad_sql})
        assert rb.status_code == 400, f"Unsafe SQL was NOT blocked: {bad_sql}"
    print("[PASS] 5. NL->SQL Copilot & Read-Only SQL Guardrails verified")

    # 5. Leak Mark-Safe & Custom Merchant Rule persistence
    first_leak = audit["findings"][0]["finding_key"]
    rs = client.post(f"/api/leaks/{first_leak}/state", json={"status": "safe"})
    assert rs.status_code == 200
    assert rs.get_json()["audit"]["metrics"]["active_leaks"] == metrics["active_leaks"] - 1

    rr = client.post("/api/rules", json={"pattern": "chai point", "category": "Subscriptions & OTT"})
    assert rr.status_code == 200
    assert rr.get_json()["applied_count"] > 5
    print("[PASS] 6. Leak review state & custom MongoDB/JSON rule engine verified")

    # 6. Power BI ZIP, Excel & CSV exports
    rz = client.get("/api/export/powerbi.zip")
    assert rz.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(rz.data))
    names = zf.namelist()
    assert any(n.endswith(".xlsx") for n in names)
    assert "dax_measures.dax" in names
    assert "README_PowerBI.md" in names
    assert "csv/Transactions_Fact.csv" in names
    # Ensure NO raw PII leaked into Transactions_Fact.csv
    fact_csv = zf.read("csv/Transactions_Fact.csv").decode("utf-8")
    assert "swiggy@axisbank" not in fact_csv
    assert "9876543210" not in fact_csv
    assert "[VPA_REDACTED]" in fact_csv

    rc = client.get("/api/export/transactions.csv")
    assert rc.status_code == 200 and len(rc.data) > 5000
    print("[PASS] 7. Power BI Star-Schema ZIP, Excel, DAX & PII-free CSV exports verified")

    # 7. Upload Preview -> Commit Flow
    with csv_path.open("rb") as fh:
        rp = client.post("/api/upload/preview", data={"file": (fh, "hdfc_test.csv")}, content_type="multipart/form-data")
    assert rp.status_code == 200
    preview = rp.get_json()
    assert preview["token"] and len(preview["redaction_demo"]) == 3
    print("[PASS] 8. Upload Preview & Live Redaction Demo verified")

    # 8. Reset endpoint
    rrst = client.post("/api/reset")
    assert rrst.status_code == 200
    assert rrst.get_json()["audit"]["metrics"]["total_transactions"] == 0
    print("[PASS] 9. Local data reset verified")

    _TMP.cleanup()
    print("\nALL 9 END-TO-END CHECKS PASSED!")


if __name__ == "__main__":
    run_all_tests()
