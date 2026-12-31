"""Power BI Star-Schema Excel, CSV, DAX Measures, and ZIP Export Pack builder."""
from __future__ import annotations

import io
import zipfile
from datetime import datetime
from typing import Any

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from config import NON_SPEND_CATEGORIES, POWERBI_DIR


def build_star_schema_tables(df: pd.DataFrame, audit: dict[str, Any]) -> dict[str, pd.DataFrame]:
    """Produce Power BI-ready Fact and Dimension tables (PII-stripped!)."""
    if df.empty:
        empty = pd.DataFrame()
        return {
            "Transactions_Fact": empty,
            "Merchants_Dim": empty,
            "Date_Dim": empty,
            "Monthly_Summary": empty,
            "Leak_Findings": empty,
            "Category_Benchmarks": empty,
        }

    # 1. Fact table (strictly uses redacted_narration, never raw PII)
    fact = df[[
        "id", "txn_date", "month", "clean_merchant", "category", "direction",
        "amount", "signed_amount", "is_weekend", "day_of_week", "account_label",
        "redacted_narration", "source_file"
    ]].copy()
    fact.rename(columns={"id": "TransactionID", "txn_date": "Date", "month": "YearMonth",
                         "clean_merchant": "Merchant", "category": "Category", "direction": "Direction",
                         "amount": "Amount", "signed_amount": "SignedAmount", "is_weekend": "IsWeekend",
                         "day_of_week": "DayOfWeekNum", "account_label": "Account",
                         "redacted_narration": "SanitizedDescription", "source_file": "SourceFile"}, inplace=True)
    fact["IsLivingSpend"] = (
        (fact["Direction"] == "debit") & (~fact["Category"].isin(NON_SPEND_CATEGORIES))
    ).astype(int)
    fact["DayType"] = fact["IsWeekend"].map({1: "Weekend", 0: "Weekday"})

    # 2. Merchants Dimension
    m_grp = fact.groupby(["Merchant", "Category"], as_index=False).agg(
        TransactionCount=("TransactionID", "count"),
        TotalAmount=("Amount", "sum"),
        AvgTicket=("Amount", "mean"),
        FirstSeen=("Date", "min"),
        LastSeen=("Date", "max"),
    ).sort_values("TotalAmount", ascending=False)
    m_grp.insert(0, "MerchantKey", range(1, len(m_grp) + 1))

    # 3. Date Dimension
    dts = pd.to_datetime(fact["Date"])
    full_range = pd.date_range(dts.min(), dts.max(), freq="D")
    date_dim = pd.DataFrame({
        "Date": full_range.strftime("%Y-%m-%d"),
        "Year": full_range.year,
        "Quarter": "Q" + full_range.quarter.astype(str),
        "MonthNum": full_range.month,
        "MonthName": full_range.strftime("%b"),
        "YearMonth": full_range.strftime("%Y-%m"),
        "DayOfMonth": full_range.day,
        "DayName": full_range.strftime("%a"),
        "DayOfWeekNum": full_range.dayofweek,
        "IsWeekend": (full_range.dayofweek >= 5).astype(int),
        "DayType": ["Weekend" if d >= 5 else "Weekday" for d in full_range.dayofweek],
    })

    # 4. Monthly Summary
    monthly_df = pd.DataFrame(audit["charts"]["monthly"])
    if not monthly_df.empty:
        monthly_df.rename(columns={
            "month": "YearMonth", "income": "Income", "spend": "LivingSpend",
            "invested": "Invested", "fees": "BankFees", "net": "NetCashflow",
        }, inplace=True)
        monthly_df["SavingsRatePct"] = monthly_df.apply(
            lambda r: round((r["Income"] - r["LivingSpend"]) / r["Income"] * 100, 1) if r["Income"] > 0 else 0.0,
            axis=1,
        )

    # 5. Leak Findings table
    leak_rows = []
    for f in audit["findings"]:
        leak_rows.append({
            "FindingKey": f["finding_key"],
            "LeakType": f["leak_type"],
            "Severity": f["severity"].upper(),
            "Status": f["status"].upper(),
            "Merchant": f["merchant"],
            "Category": f["category"],
            "Title": f["title"],
            "MonthlyImpact": f["monthly_impact"],
            "AnnualImpact": f["annual_impact"],
            "EvidenceCount": f["evidence_count"],
            "Description": f["description"],
        })
    leaks_df = pd.DataFrame(leak_rows)

    # 6. Category Benchmarks
    living = fact[fact["IsLivingSpend"] == 1]
    cat_df = living.groupby("Category", as_index=False).agg(
        TotalSpend=("Amount", "sum"),
        TxnCount=("TransactionID", "count"),
        AvgAmount=("Amount", "mean"),
        MedianAmount=("Amount", "median"),
        MaxAmount=("Amount", "max"),
    ).sort_values("TotalSpend", ascending=False)
    total_living = cat_df["TotalSpend"].sum() if not cat_df.empty else 0.0
    cat_df["SharePct"] = (cat_df["TotalSpend"] / total_living * 100).round(2) if total_living > 0 else 0.0

    return {
        "Transactions_Fact": fact,
        "Merchants_Dim": m_grp,
        "Date_Dim": date_dim,
        "Monthly_Summary": monthly_df,
        "Leak_Findings": leaks_df,
        "Category_Benchmarks": cat_df,
    }


def _style_excel_sheet(ws: Any) -> None:
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    ws.row_dimensions[1].height = 22
    for col_idx, col_cells in enumerate(ws.columns, start=1):
        max_len = max((len(str(c.value or "")) for c in list(col_cells)[:120]), default=10)
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(12, max_len + 3), 42)


def generate_powerbi_excel_bytes(df: pd.DataFrame, audit: dict[str, Any]) -> bytes:
    tables = build_star_schema_tables(df, audit)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for name, tbl in tables.items():
            safe_df = tbl if not tbl.empty else pd.DataFrame({"Message": ["No data imported yet"]})
            safe_df.to_excel(writer, sheet_name=name[:31], index=False)
            _style_excel_sheet(writer.sheets[name[:31]])
    return buf.getvalue()


def generate_powerbi_zip_bytes(df: pd.DataFrame, audit: dict[str, Any]) -> bytes:
    tables = build_star_schema_tables(df, audit)
    excel_bytes = generate_powerbi_excel_bytes(df, audit)
    buf = io.BytesIO()
    stamp = datetime.now().strftime("%Y-%m-%d")

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"LeakLens_PowerBI_StarSchema_{stamp}.xlsx", excel_bytes)
        for name, tbl in tables.items():
            csv_bytes = tbl.to_csv(index=False).encode("utf-8-sig")
            zf.writestr(f"csv/{name}.csv", csv_bytes)
        for asset_name in ("dax_measures.dax", "README_PowerBI.md"):
            asset_path = POWERBI_DIR / asset_name
            if asset_path.exists():
                zf.writestr(asset_name, asset_path.read_text(encoding="utf-8"))
    return buf.getvalue()


def generate_sanitized_csv_bytes(df: pd.DataFrame) -> bytes:
    if df.empty:
        return b""
    cols = [
        "txn_date", "month", "clean_merchant", "category", "direction",
        "amount", "signed_amount", "is_weekend", "account_label", "redacted_narration"
    ]
    return df[cols].to_csv(index=False).encode("utf-8-sig")
