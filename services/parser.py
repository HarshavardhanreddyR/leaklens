"""Multi-bank CSV & Excel statement parser with smart column auto-detection."""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from services.cleaner import categorize_transaction, extract_clean_merchant, redact_pii

DATE_HINTS = ["txn date", "transaction date", "value date", "posting date", "date", "dated", "time", "timestamp"]
DESC_HINTS = ["narration", "description", "particulars", "remarks", "details", "transaction details", "merchant", "memo", "payee", "title"]
DEBIT_HINTS = ["withdrawal amt", "withdrawal", "debit amt", "debit amount", "debit", "dr amount", "dr", "paid out", "spent", "outflow"]
CREDIT_HINTS = ["deposit amt", "deposit", "credit amt", "credit amount", "credit", "cr amount", "cr", "paid in", "received", "inflow"]
AMOUNT_HINTS = ["transaction amount", "amount", "amt", "net amount", "value", "inr", "total"]
DRCR_HINTS = ["dr/cr", "cr/dr", "type", "txn type", "transaction type", "direction", "debit/credit", "indicator"]
BAL_HINTS = ["closing balance", "running balance", "balance", "bal", "available balance"]
REF_HINTS = ["chq./ref.no.", "ref no", "utr", "reference", "cheque", "txn id", "transaction id"]


def _norm_col(col: Any) -> str:
    return re.sub(r"\s+", " ", str(col).strip().lower().replace("\n", " "))


def _score_header_row(row_vals: list[Any]) -> int:
    joined = [_norm_col(v) for v in row_vals if str(v).strip() not in ("", "nan", "None")]
    if len(joined) < 2:
        return 0
    score = 0
    all_hints = DATE_HINTS + DESC_HINTS + DEBIT_HINTS + CREDIT_HINTS + AMOUNT_HINTS + BAL_HINTS + DRCR_HINTS
    for val in joined:
        if any(h == val for h in all_hints):
            score += 3
        elif any(h in val for h in all_hints):
            score += 2
    return score


def load_raw_dataframe(file_bytes: bytes, filename: str) -> pd.DataFrame:
    """Read CSV/XLS/XLSX bytes while automatically skipping bank preamble header rows."""
    ext = Path(filename).suffix.lower()

    if ext in (".xlsx", ".xls"):
        preview = pd.read_excel(io.BytesIO(file_bytes), header=None, nrows=30, dtype=str)
        header_idx = 0
        best_score = -1
        for i, row in preview.iterrows():
            s = _score_header_row(row.tolist())
            if s > best_score:
                best_score = s
                header_idx = int(i)
        df = pd.read_excel(io.BytesIO(file_bytes), header=header_idx, dtype=str)
    else:
        # Try UTF-8-SIG, UTF-8, Latin-1 fallback
        decoded = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                decoded = file_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if decoded is None:
            decoded = file_bytes.decode("utf-8", errors="ignore")

        lines = decoded.splitlines()
        best_idx = 0
        best_score = -1
        delimiter = ","
        for candidate_delim in (",", "\t", ";", "|"):
            sample_text = "\n".join(lines[:30])
            if sample_text.count(candidate_delim) > sample_text.count(delimiter):
                delimiter = candidate_delim

        for idx, line in enumerate(lines[:30]):
            parts = [p.strip().strip('"') for p in line.split(delimiter)]
            s = _score_header_row(parts)
            if s > best_score:
                best_score = s
                best_idx = idx

        clean_csv = "\n".join(lines[best_idx:])
        df = pd.read_csv(io.StringIO(clean_csv), sep=delimiter, dtype=str, on_bad_lines="skip")

    # Drop completely empty columns / unnamed ghost columns
    df.columns = [str(c).strip() if str(c).strip() else f"Column_{i+1}" for i, c in enumerate(df.columns)]
    df = df.dropna(how="all").reset_index(drop=True)
    return df


def _find_best_col(cols: list[str], hints: list[str], exclude: set[str] | None = None) -> str | None:
    exclude = exclude or set()
    normed = {c: _norm_col(c) for c in cols if c not in exclude}
    # Exact matches first
    for hint in hints:
        for col, n in normed.items():
            if n == hint:
                return col
    # Substring matches in hint priority order
    for hint in hints:
        for col, n in normed.items():
            if hint in n:
                return col
    return None


def detect_column_mapping(df: pd.DataFrame) -> dict[str, Any]:
    """Auto-detect likely bank statement columns and layout mode."""
    cols = list(df.columns)
    used: set[str] = set()

    date_col = _find_best_col(cols, DATE_HINTS, used)
    if date_col:
        used.add(date_col)

    desc_col = _find_best_col(cols, DESC_HINTS, used)
    if desc_col:
        used.add(desc_col)

    balance_col = _find_best_col(cols, BAL_HINTS, used)
    if balance_col:
        used.add(balance_col)

    ref_col = _find_best_col(cols, REF_HINTS, used)
    if ref_col:
        used.add(ref_col)

    debit_col = _find_best_col(cols, DEBIT_HINTS, used)
    credit_col = _find_best_col(cols, CREDIT_HINTS, used)
    if debit_col and credit_col and debit_col != credit_col:
        mode = "split"
        amount_col = None
        drcr_col = None
    else:
        amount_col = _find_best_col(cols, AMOUNT_HINTS, used)
        drcr_col = _find_best_col(cols, DRCR_HINTS, used | ({amount_col} if amount_col else set()))
        mode = "single"
        debit_col = None
        credit_col = None

    return {
        "columns": cols,
        "mode": mode,
        "date_col": date_col,
        "desc_col": desc_col,
        "debit_col": debit_col,
        "credit_col": credit_col,
        "amount_col": amount_col,
        "drcr_col": drcr_col,
        "balance_col": balance_col,
        "ref_col": ref_col,
        "credit_card_positive_is_debit": False,
        "row_count": int(len(df)),
        "sample_rows": df.head(6).fillna("").to_dict(orient="records"),
    }


def _parse_amount(val: Any) -> float:
    """Parse messy INR/USD currency strings like '₹ 1,25,000.50 Cr' or '(499.00)'."""
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return 0.0
    s = str(val).strip()
    if s == "" or s.lower() in ("nan", "none", "-", "--", "nil", "null"):
        return 0.0
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1]
    if s.lower().endswith("dr") or s.lower().startswith("dr"):
        negative = True
    s = re.sub(r"(?i)(cr|dr|inr|rs\.?|usd|eur|gbp|₹|\$|€|£|,|\s)", "", s)
    if s.startswith("+"):
        s = s[1:]
    try:
        num = float(s)
        return -abs(num) if negative and num > 0 else num
    except ValueError:
        return 0.0


def _parse_dates(series: pd.Series) -> pd.Series:
    """Parse mixed bank date strings cleanly (dayfirst-aware for Indian statements)."""
    raw = series.astype(str).str.strip()
    # Try explicit ISO format detection first
    iso_ratio = raw.str.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}").mean()
    if iso_ratio > 0.6:
        parsed = pd.to_datetime(raw, errors="coerce", format="mixed")
    else:
        parsed = pd.to_datetime(raw, errors="coerce", dayfirst=True, format="mixed")
    # Retry any failed rows without dayfirst
    mask = parsed.isna() & raw.ne("") & ~raw.str.lower().isin(["nan", "none"])
    if mask.any():
        parsed.loc[mask] = pd.to_datetime(raw.loc[mask], errors="coerce", dayfirst=False, format="mixed")
    return parsed


def normalize_statement(
    df: pd.DataFrame,
    mapping: dict[str, Any],
    source_file: str,
    account_label: str = "Primary Account",
    custom_rules: list[dict[str, Any]] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Convert a raw bank DataFrame into the clean canonical LeakLens schema."""
    date_col = mapping.get("date_col")
    desc_col = mapping.get("desc_col")
    if not date_col or date_col not in df.columns:
        raise ValueError("Please select a valid Date column.")
    if not desc_col or desc_col not in df.columns:
        raise ValueError("Please select a valid Narration / Description column.")

    mode = mapping.get("mode", "split")
    cc_pos_debit = bool(mapping.get("credit_card_positive_is_debit", False))

    parsed_dates = _parse_dates(df[date_col])
    raw_descs = df[desc_col].fillna("").astype(str).str.strip()
    balances = (
        df[mapping["balance_col"]].apply(_parse_amount)
        if mapping.get("balance_col") and mapping["balance_col"] in df.columns
        else pd.Series([np.nan] * len(df))
    )

    records: list[dict[str, Any]] = []
    skipped_rows = 0

    for i in range(len(df)):
        dt = parsed_dates.iloc[i]
        desc = raw_descs.iloc[i]
        if pd.isna(dt) or not desc or desc.lower() in ("nan", "opening balance", "closing balance", "total"):
            skipped_rows += 1
            continue

        direction = "debit"
        amount = 0.0

        if mode == "split":
            dr_col = mapping.get("debit_col")
            cr_col = mapping.get("credit_col")
            dr_val = abs(_parse_amount(df[dr_col].iloc[i])) if dr_col and dr_col in df.columns else 0.0
            cr_val = abs(_parse_amount(df[cr_col].iloc[i])) if cr_col and cr_col in df.columns else 0.0
            if dr_val > 0 and cr_val == 0:
                direction = "debit"
                amount = dr_val
            elif cr_val > 0 and dr_val == 0:
                direction = "credit"
                amount = cr_val
            elif dr_val > cr_val and dr_val > 0:
                direction = "debit"
                amount = dr_val - cr_val
            elif cr_val > dr_val and cr_val > 0:
                direction = "credit"
                amount = cr_val - dr_val
            else:
                skipped_rows += 1
                continue
        else:
            amt_col = mapping.get("amount_col")
            if not amt_col or amt_col not in df.columns:
                raise ValueError("Please select a valid Amount column.")
            raw_amt_str = str(df[amt_col].iloc[i]).strip()
            signed = _parse_amount(raw_amt_str)
            if signed == 0:
                skipped_rows += 1
                continue

            drcr_col = mapping.get("drcr_col")
            drcr_val = str(df[drcr_col].iloc[i]).strip().lower() if drcr_col and drcr_col in df.columns else ""

            if drcr_val in ("cr", "credit", "c", "deposit", "in", "income", "refund"):
                direction = "credit"
            elif drcr_val in ("dr", "debit", "d", "withdrawal", "out", "spend", "purchase"):
                direction = "debit"
            elif raw_amt_str.lower().endswith("cr") or raw_amt_str.lower().startswith("cr"):
                direction = "credit"
            elif raw_amt_str.lower().endswith("dr") or raw_amt_str.lower().startswith("dr"):
                direction = "debit"
            elif signed < 0:
                direction = "debit" if not cc_pos_debit else "credit"
            else:
                # Positive without Dr/Cr marker
                direction = "debit" if cc_pos_debit else "credit"

            amount = round(abs(signed), 2)

        date_str = dt.strftime("%Y-%m-%d")
        month_str = dt.strftime("%Y-%m")
        dow = int(dt.dayofweek)
        is_weekend = 1 if dow >= 5 else 0

        redacted = redact_pii(desc)
        clean_merchant = extract_clean_merchant(desc)
        category, final_merchant = categorize_transaction(desc, clean_merchant, direction, custom_rules)

        bal_val = balances.iloc[i]
        bal_clean = round(float(bal_val), 2) if pd.notna(bal_val) else None

        # Stable dedupe fingerprint across re-imports of overlapping statements
        ref_val = ""
        if mapping.get("ref_col") and mapping["ref_col"] in df.columns:
            ref_val = str(df[mapping["ref_col"]].iloc[i]).strip()
        fp_src = f"{account_label}|{date_str}|{direction}|{amount:.2f}|{desc.lower()}|{ref_val}|{i if not ref_val else 'r'}"
        # Note: include row index only when ref is absent? Better: count duplicate occurrences within same file!
        row_hash = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()[:24]

        records.append({
            "txn_hash": row_hash,
            "txn_date": date_str,
            "month": month_str,
            "day_of_week": dow,
            "is_weekend": is_weekend,
            "raw_narration": desc[:300],
            "redacted_narration": redacted[:300],
            "clean_merchant": final_merchant[:80],
            "category": category,
            "direction": direction,
            "amount": round(float(amount), 2),
            "signed_amount": round(float(amount if direction == "credit" else -amount), 2),
            "balance": bal_clean,
            "account_label": account_label.strip() or "Primary Account",
            "source_file": source_file,
        })

    if not records:
        raise ValueError("No valid transactions found with the selected column mapping.")

    clean_df = pd.DataFrame(records)
    # Build stable cross-file dedupe hash using occurrence rank of (account, date, direction, amount, desc)
    key_cols = ["account_label", "txn_date", "direction", "amount", "raw_narration"]
    occ_rank = clean_df.groupby(key_cols).cumcount()
    clean_df["txn_hash"] = [
        hashlib.sha256(f"{r.account_label}|{r.txn_date}|{r.direction}|{r.amount:.2f}|{r.raw_narration.lower()}|{int(rank)}".encode("utf-8")).hexdigest()[:24]
        for r, rank in zip(clean_df.itertuples(index=False), occ_rank)
    ]

    summary = {
        "rows_in_file": int(len(df)),
        "parsed_rows": int(len(clean_df)),
        "skipped_rows": int(skipped_rows),
        "date_min": clean_df["txn_date"].min(),
        "date_max": clean_df["txn_date"].max(),
        "debits": int((clean_df["direction"] == "debit").sum()),
        "credits": int((clean_df["direction"] == "credit").sum()),
    }
    return clean_df, summary
