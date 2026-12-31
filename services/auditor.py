"""Pandas + NumPy Silent Leak Detection Engine (6 forensic detectors)."""
from __future__ import annotations

import hashlib
from typing import Any

import numpy as np
import pandas as pd

from config import DISCRETIONARY_CATEGORIES, NON_SPEND_CATEGORIES


def _finding_key(leak_type: str, title: str, merchant: str) -> str:
    raw = f"{leak_type}|{merchant.lower()}|{title.lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _detect_subscriptions_and_hikes(debits: pd.DataFrame) -> list[dict[str, Any]]:
    """Detect recurring subscriptions by cadence & fuzzy amount, plus silent price hikes."""
    findings: list[dict[str, Any]] = []
    if debits.empty:
        return findings

    excluded_cats = {
        "Income / Salary",
        "Rent & Housing",
        "Investments / SIP",
        "Transfers & P2P",
        "Utilities & Recharge",
        "Cash Withdrawal",
        "Bank Fees & Charges",
    }
    candidates = debits[~debits["category"].isin(excluded_cats)].copy()
    if candidates.empty:
        return findings

    candidates["dt"] = pd.to_datetime(candidates["txn_date"])

    for merchant, grp in candidates.groupby("clean_merchant"):
        if len(grp) < 2:
            continue
        grp = grp.sort_values("dt")
        # Deduplicate same-day double charges so they don't skew cadence
        daily = grp.groupby("txn_date", as_index=False).agg(
            amount=("amount", "first"),
            dt=("dt", "first"),
            category=("category", "first"),
            id=("id", "first"),
        ).sort_values("dt")
        if len(daily) < 2:
            continue

        gaps = daily["dt"].diff().dt.days.dropna().to_numpy(dtype=float)
        if len(gaps) == 0:
            continue

        median_gap = float(np.median(gaps))
        gap_std = float(np.std(gaps)) if len(gaps) > 1 else 0.0
        amounts = daily["amount"].to_numpy(dtype=float)
        median_amt = float(np.median(amounts))
        rel_spread = (float(np.max(amounts) - np.min(amounts)) / median_amt) if median_amt > 0 else 1.0

        cadence = None
        annual_mult = 0.0
        is_ott_hint = daily["category"].iloc[0] in ("Subscriptions & OTT", "Entertainment & Fitness")

        # Require tighter regularity unless explicitly a known subscription merchant
        if 25 <= median_gap <= 35 and (gap_std <= 7 or len(daily) == 2 or is_ott_hint) and (rel_spread <= 0.45 or is_ott_hint):
            cadence = "Monthly"
            annual_mult = 12.0
        elif 6 <= median_gap <= 8 and gap_std <= 2.5 and rel_spread <= 0.15 and len(daily) >= 3:
            cadence = "Weekly"
            annual_mult = 52.0
        elif 82 <= median_gap <= 100 and gap_std <= 12 and rel_spread <= 0.25:
            cadence = "Quarterly"
            annual_mult = 4.0
        elif 350 <= median_gap <= 380 and rel_spread <= 0.25:
            cadence = "Annual"
            annual_mult = 1.0

        # Skip ultra-frequent daily/erratic habits like food delivery unless explicitly OTT
        if not cadence:
            continue
        if not is_ott_hint and daily["category"].iloc[0] in ("Food Delivery & Dining", "Groceries & Quick Commerce", "Transport & Fuel"):
            if rel_spread > 0.10 or gap_std > 4:
                continue

        # Ensure amount variance isn't wild random shopping
        if not is_ott_hint and rel_spread > 0.20:
            continue

        first_amt = float(amounts[0])
        latest_amt = float(amounts[-1])
        price_hike = (latest_amt > first_amt * 1.05) and (latest_amt - first_amt >= 20)
        hike_pct = round(((latest_amt - first_amt) / first_amt) * 100, 1) if first_amt > 0 else 0.0
        annual_cost = round(latest_amt * annual_mult, 2)
        next_due = (daily["dt"].iloc[-1] + pd.Timedelta(days=round(median_gap))).strftime("%Y-%m-%d")

        if price_hike:
            severity = "high"
            title = f"Price hike detected: {merchant} ({first_amt:.0f} → {latest_amt:.0f})"
            desc = (
                f"{cadence} recurring charge jumped by +{hike_pct}% "
                f"(extra {(latest_amt - first_amt) * annual_mult:.0f}/yr). "
                f"Next expected around {next_due}."
            )
            impact = round((latest_amt - first_amt) * annual_mult, 2)
            monthly_impact = round(latest_amt - first_amt, 2)
            leak_type = "price_hike"
        else:
            severity = "medium" if annual_cost >= 4000 or (is_ott_hint and len(daily) >= 3) else "low"
            title = f"Recurring {cadence.lower()} charge: {merchant}"
            desc = (
                f"{len(daily)} charges averaging {median_amt:.0f} every ~{int(round(median_gap))} days. "
                f"Estimated yearly cost: {annual_cost:.0f}. Next expected around {next_due}."
            )
            impact = annual_cost
            monthly_impact = round(annual_cost / 12.0, 2)
            leak_type = "subscription"

        findings.append({
            "finding_key": _finding_key(leak_type, title, merchant),
            "leak_type": leak_type,
            "severity": severity,
            "merchant": merchant,
            "category": daily["category"].iloc[0],
            "title": title,
            "description": desc,
            "monthly_impact": monthly_impact,
            "annual_impact": impact,
            "evidence_count": int(len(daily)),
            "txn_ids": [int(x) for x in daily["id"].tolist()],
            "meta": {
                "cadence": cadence,
                "latest_amount": latest_amt,
                "first_amount": first_amt,
                "hike_pct": hike_pct if price_hike else 0,
                "next_due": next_due,
                "total_spent": round(float(daily["amount"].sum()), 2),
            },
        })

    return findings


def _detect_duplicates(debits: pd.DataFrame) -> list[dict[str, Any]]:
    """Catch exact same merchant + amount debited twice within 48 hours."""
    findings: list[dict[str, Any]] = []
    if debits.empty:
        return findings

    df = debits[~debits["category"].isin({"Investments / SIP", "Transfers & P2P"})].copy()
    if df.empty:
        return findings

    df["dt"] = pd.to_datetime(df["txn_date"])
    df = df.sort_values(["clean_merchant", "amount", "dt"])

    seen_pairs: set[tuple[int, int]] = set()
    for (merchant, amount), grp in df.groupby(["clean_merchant", "amount"]):
        if len(grp) < 2 or amount < 10:
            continue
        rows = list(grp.itertuples(index=False))
        for i in range(len(rows) - 1):
            a, b = rows[i], rows[i + 1]
            delta_days = (b.dt - a.dt).days
            # Same-day double debit >= 200 (ignores morning + evening chai/coffee) or within 2 days >= 250
            is_dup = (delta_days == 0 and amount >= 200) or (delta_days <= 2 and amount >= 250)
            if is_dup:
                pair = (int(a.id), int(b.id))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                title = f"Possible duplicate debit: {merchant}"
                timing = "same day" if delta_days == 0 else f"within {delta_days} day(s)"
                desc = (
                    f"Charged {float(amount):.2f} twice {timing} "
                    f"({a.txn_date} and {b.txn_date}). Check if the retry was auto-reversed."
                )
                findings.append({
                    "finding_key": _finding_key("duplicate", f"{merchant}_{a.txn_date}_{amount}", merchant),
                    "leak_type": "duplicate",
                    "severity": "high",
                    "merchant": merchant,
                    "category": a.category,
                    "title": title,
                    "description": desc,
                    "monthly_impact": round(float(amount), 2),
                    "annual_impact": round(float(amount), 2),
                    "evidence_count": 2,
                    "txn_ids": [int(a.id), int(b.id)],
                    "meta": {"amount": float(amount), "dates": [a.txn_date, b.txn_date], "gap_days": int(delta_days)},
                })
    return findings


def _detect_bank_fees(debits: pd.DataFrame) -> list[dict[str, Any]]:
    """Aggregate avoidable bank charges, penalties, forex markups, and GST on fees."""
    findings: list[dict[str, Any]] = []
    if debits.empty:
        return findings

    fees = debits[debits["category"] == "Bank Fees & Charges"].copy()
    if fees.empty:
        return findings

    months_span = max(1, debits["month"].nunique())
    for merchant, grp in fees.groupby("clean_merchant"):
        total = round(float(grp["amount"].sum()), 2)
        m_low = merchant.lower()
        # Annual / rare event fees shouldn't be inflated by (12 / months_span)
        is_annual_or_event = any(k in m_low for k in ("annual fee", "joining fee", "renewal fee", "late payment", "minimum balance"))
        if is_annual_or_event:
            annual_est = total
            monthly_avg = round(total / 12.0, 2)
            severity = "high" if total >= 500 else "medium"
            desc = (
                f"{len(grp)} charge(s) totaling {total:.2f}. "
                f"Avoidable annual/penalty cost: {annual_est:.0f}."
            )
        else:
            monthly_avg = round(total / months_span, 2)
            annual_est = round(monthly_avg * 12, 2)
            severity = "high" if annual_est >= 1200 else "medium"
            desc = (
                f"{len(grp)} charge(s) totaling {total:.2f} across {months_span} month(s). "
                f"Projected annual drain: {annual_est:.0f}."
            )
        title = f"Avoidable fee: {merchant}"
        findings.append({
            "finding_key": _finding_key("bank_fee", title, merchant),
            "leak_type": "bank_fee",
            "severity": severity,
            "merchant": merchant,
            "category": "Bank Fees & Charges",
            "title": title,
            "description": desc,
            "monthly_impact": monthly_avg,
            "annual_impact": annual_est,
            "evidence_count": int(len(grp)),
            "txn_ids": [int(x) for x in grp["id"].tolist()],
            "meta": {"total_paid": total, "count": int(len(grp)), "dates": sorted(grp["txn_date"].tolist())[-5:]},
        })
    return findings


def _detect_micro_leaks(debits: pd.DataFrame) -> list[dict[str, Any]]:
    """Flag small impulse spends (<200 INR equivalent) that silently compound every month."""
    findings: list[dict[str, Any]] = []
    if debits.empty:
        return findings

    months_span = max(1, debits["month"].nunique())
    spend = debits[~debits["category"].isin(NON_SPEND_CATEGORIES | {"Bank Fees & Charges", "Utilities & Recharge", "Rent & Housing"})]
    micro = spend[spend["amount"] <= 200]
    if len(micro) < 8:
        return findings

    for merchant, grp in micro.groupby("clean_merchant"):
        per_month = len(grp) / months_span
        total = float(grp["amount"].sum())
        if per_month >= 3.5 and total >= 600:
            monthly_avg = round(total / months_span, 2)
            annual_est = round(monthly_avg * 12, 2)
            findings.append({
                "finding_key": _finding_key("micro_leak", merchant, merchant),
                "leak_type": "micro_leak",
                "severity": "medium" if annual_est >= 8000 else "low",
                "merchant": merchant,
                "category": grp["category"].mode().iloc[0],
                "title": f"Micro-spend drip: {merchant}",
                "description": (
                    f"{len(grp)} small payments (~{grp['amount'].mean():.0f} avg, {per_month:.1f}×/mo) "
                    f"quietly added up to {total:.0f} ({annual_est:.0f}/yr pace)."
                ),
                "monthly_impact": monthly_avg,
                "annual_impact": annual_est,
                "evidence_count": int(len(grp)),
                "txn_ids": [int(x) for x in grp["id"].tolist()],
                "meta": {"avg_ticket": round(float(grp["amount"].mean()), 2), "freq_per_month": round(per_month, 1)},
            })
    return findings


def _detect_anomalies(debits: pd.DataFrame) -> list[dict[str, Any]]:
    """Robust MAD-based Z-score & IQR outlier detection per spending category."""
    findings: list[dict[str, Any]] = []
    if debits.empty:
        return findings

    spend = debits[~debits["category"].isin(NON_SPEND_CATEGORIES | {"Rent & Housing", "Bank Fees & Charges"})].copy()
    if len(spend) < 12:
        return findings

    for cat, grp in spend.groupby("category"):
        if len(grp) < 6:
            continue
        vals = grp["amount"].to_numpy(dtype=float)
        med = float(np.median(vals))
        mad = float(np.median(np.abs(vals - med)))
        q1, q3 = np.percentile(vals, [25, 75])
        iqr = float(q3 - q1)
        iqr_fence = q3 + 2.4 * iqr

        # Also precompute per-merchant median so regular fuel fills aren't flagged vs small cab rides
        merchant_medians = grp.groupby("clean_merchant")["amount"].median().to_dict()
        merchant_counts = grp.groupby("clean_merchant")["amount"].count().to_dict()

        for row in grp.itertuples(index=False):
            m_med = float(merchant_medians.get(row.clean_merchant, med))
            m_cnt = int(merchant_counts.get(row.clean_merchant, 0))
            if m_cnt >= 4 and row.amount <= m_med * 2.0:
                continue

            robust_z = (0.6745 * (row.amount - med) / mad) if mad > 0 else 0.0
            is_outlier = (
                (robust_z >= 4.5 and row.amount >= max(med * 3.0, 2500))
                or (iqr > 0 and row.amount > iqr_fence and row.amount >= max(med * 3.2, 2500))
            )
            if not is_outlier:
                continue
            ratio = round(row.amount / med, 1) if med > 0 else 0.0
            findings.append({
                "finding_key": _finding_key("anomaly", f"{row.clean_merchant}_{row.txn_date}_{row.amount}", row.clean_merchant),
                "leak_type": "anomaly",
                "severity": "high" if ratio >= 4.5 else "medium",
                "merchant": row.clean_merchant,
                "category": cat,
                "title": f"Unusual spike: {row.clean_merchant} ({row.amount:.0f})",
                "description": (
                    f"{ratio}× higher than your typical {cat} transaction "
                    f"(median {med:.0f}) on {row.txn_date}."
                ),
                "monthly_impact": round(float(row.amount - med), 2),
                "annual_impact": round(float(row.amount - med), 2),
                "evidence_count": 1,
                "txn_ids": [int(row.id)],
                "meta": {"amount": float(row.amount), "category_median": round(med, 2), "ratio": ratio, "robust_z": round(robust_z, 2)},
            })
    return findings


def _detect_category_creep(debits: pd.DataFrame) -> list[dict[str, Any]]:
    """Detect discretionary categories creeping upward over recent months."""
    findings: list[dict[str, Any]] = []
    if debits.empty:
        return findings

    months = sorted(debits["month"].unique().tolist())
    if len(months) < 3:
        return findings

    split_idx = max(1, len(months) - 2) if len(months) >= 4 else len(months) - 1
    base_months = months[:split_idx]
    recent_months = months[split_idx:]

    # Exclude Subscriptions & OTT here because individual subscription price hikes are caught separately
    creep_cats = DISCRETIONARY_CATEGORIES - {"Subscriptions & OTT"}
    spend = debits[debits["category"].isin(creep_cats)].copy()
    if spend.empty:
        return findings

    pivot = spend.pivot_table(index="month", columns="category", values="amount", aggfunc="sum", fill_value=0.0)
    for cat in pivot.columns:
        base_avg = float(pivot.loc[pivot.index.isin(base_months), cat].mean()) if base_months else 0.0
        recent_avg = float(pivot.loc[pivot.index.isin(recent_months), cat].mean()) if recent_months else 0.0
        if base_avg < 600:
            continue
        delta = recent_avg - base_avg
        pct = (delta / base_avg) * 100.0
        if pct >= 22.0 and delta >= 500:
            annual_est = round(delta * 12, 2)
            findings.append({
                "finding_key": _finding_key("category_creep", f"creep_{cat}", cat),
                "leak_type": "category_creep",
                "severity": "high" if pct >= 45 else "medium",
                "merchant": cat,
                "category": cat,
                "title": f"Lifestyle creep: {cat} (+{pct:.0f}%)",
                "description": (
                    f"Recent average ({recent_avg:.0f}/mo across {', '.join(recent_months)}) "
                    f"rose from baseline ({base_avg:.0f}/mo) — an extra {delta:.0f}/mo ({annual_est:.0f}/yr pace)."
                ),
                "monthly_impact": round(delta, 2),
                "annual_impact": annual_est,
                "evidence_count": int(len(spend[(spend["category"] == cat) & (spend["month"].isin(recent_months))])),
                "txn_ids": [int(x) for x in spend[(spend["category"] == cat) & (spend["month"].isin(recent_months))]["id"].head(20).tolist()],
                "meta": {"baseline_monthly": round(base_avg, 2), "recent_monthly": round(recent_avg, 2), "growth_pct": round(pct, 1)},
            })
    return findings


def run_full_audit(transactions_df: pd.DataFrame, dismissed_keys: set[str] | None = None) -> dict[str, Any]:
    """Run all 6 Silent Leak detectors plus executive dashboard metrics."""
    dismissed_keys = dismissed_keys or set()
    if transactions_df is None or transactions_df.empty:
        return {
            "findings": [],
            "metrics": {
                "total_transactions": 0,
                "months_covered": 0,
                "total_income": 0.0,
                "total_spend": 0.0,
                "total_invested": 0.0,
                "net_cashflow": 0.0,
                "savings_rate": 0.0,
                "leak_score": 100,
                "leak_grade": "A+",
                "annual_reclaimable": 0.0,
                "monthly_reclaimable": 0.0,
                "active_leaks": 0,
                "subscription_monthly": 0.0,
                "subscription_count": 0,
                "bank_fees_total": 0.0,
                "duplicate_total": 0.0,
                "weekend_multiplier": 1.0,
                "avg_weekday_spend": 0.0,
                "avg_weekend_spend": 0.0,
            },
            "charts": {
                "monthly": [],
                "categories": [],
                "weekend_vs_weekday": [],
                "leak_breakdown": [],
                "top_merchants": [],
                "dow_profile": [],
            },
        }

    df = transactions_df.copy()
    debits = df[df["direction"] == "debit"].copy()
    credits = df[df["direction"] == "credit"].copy()

    # Run all 6 detectors
    raw_findings: list[dict[str, Any]] = []
    raw_findings.extend(_detect_subscriptions_and_hikes(debits))
    raw_findings.extend(_detect_duplicates(debits))
    raw_findings.extend(_detect_bank_fees(debits))
    raw_findings.extend(_detect_micro_leaks(debits))
    raw_findings.extend(_detect_anomalies(debits))
    raw_findings.extend(_detect_category_creep(debits))

    # Attach review state & sort by severity then annual impact
    severity_rank = {"high": 0, "medium": 1, "low": 2}
    for f in raw_findings:
        f["status"] = "safe" if f["finding_key"] in dismissed_keys else "active"
    raw_findings.sort(key=lambda x: (0 if x["status"] == "active" else 1, severity_rank.get(x["severity"], 3), -x["annual_impact"]))

    # Core financial metrics (exclude Investments/Transfers from pure living spend)
    income_df = credits[credits["category"] == "Income / Salary"]
    total_income = float(income_df["amount"].sum()) if not income_df.empty else float(credits["amount"].sum())
    total_invested = float(debits[debits["category"] == "Investments / SIP"]["amount"].sum())
    living_spend_df = debits[~debits["category"].isin(NON_SPEND_CATEGORIES)].copy()
    total_spend = float(living_spend_df["amount"].sum())
    net_cashflow = total_income - total_spend - total_invested
    savings_rate = ((total_income - total_spend) / total_income * 100.0) if total_income > 0 else 0.0

    # Active leaks summary
    active_findings = [f for f in raw_findings if f["status"] == "active"]
    # Avoid double-counting subscription price_hike vs base subscription in headline reclaimable
    reclaimable_annual = sum(
        f["annual_impact"] for f in active_findings
        if f["leak_type"] in ("price_hike", "duplicate", "bank_fee", "micro_leak", "category_creep")
    )
    # Add 35% conservative "auditable unused" portion of recurring subscriptions? Actually show exact subscription total separately
    sub_findings = [f for f in active_findings if f["leak_type"] in ("subscription", "price_hike")]
    sub_monthly = sum(f["meta"]["latest_amount"] / (12 if f["meta"]["cadence"] == "Annual" else 3 if f["meta"]["cadence"] == "Quarterly" else (1 / 4.33) if f["meta"]["cadence"] == "Weekly" else 1) for f in sub_findings)
    fee_total = float(debits[debits["category"] == "Bank Fees & Charges"]["amount"].sum())
    dup_total = sum(f["annual_impact"] for f in active_findings if f["leak_type"] == "duplicate")

    # Weekend vs Weekday discretionary spend multiplier (normalized per day count!)
    disc = living_spend_df[living_spend_df["category"].isin(DISCRETIONARY_CATEGORIES)]
    all_dates = pd.to_datetime(df["txn_date"])
    date_range = pd.date_range(all_dates.min(), all_dates.max(), freq="D")
    n_weekends = max(1, int((date_range.dayofweek >= 5).sum()))
    n_weekdays = max(1, int((date_range.dayofweek < 5).sum()))
    wknd_sum = float(disc[disc["is_weekend"] == 1]["amount"].sum())
    wkdy_sum = float(disc[disc["is_weekend"] == 0]["amount"].sum())
    avg_wknd = wknd_sum / n_weekends
    avg_wkdy = wkdy_sum / n_weekdays
    wknd_mult = round(avg_wknd / avg_wkdy, 2) if avg_wkdy > 0 else 1.0

    # Leak Health Score (0–100; 100 = airtight zero leaks)
    months_covered = max(1, int(df["month"].nunique()))
    penalty = 0.0
    for f in active_findings:
        if f["leak_type"] == "duplicate":
            penalty += 6.0
        elif f["leak_type"] == "price_hike":
            penalty += 5.0
        elif f["leak_type"] == "bank_fee":
            penalty += 2.2 if f["severity"] == "high" else 1.0
        elif f["leak_type"] == "category_creep":
            penalty += 4.5
        elif f["leak_type"] == "micro_leak":
            penalty += 3.0
        elif f["leak_type"] == "anomaly":
            penalty += 1.5
        elif f["leak_type"] == "subscription":
            penalty += 0.8
    if wknd_mult >= 1.8:
        penalty += 3.5
    leak_score = int(max(15, min(98, round(100 - penalty))))
    if leak_score >= 85:
        grade = "A"
    elif leak_score >= 70:
        grade = "B"
    elif leak_score >= 55:
        grade = "C"
    elif leak_score >= 40:
        grade = "D"
    else:
        grade = "F"

    # Chart 1: Monthly Income vs Living Spend vs Investments
    months = sorted(df["month"].unique().tolist())
    monthly_series = []
    for m in months:
        m_inc = float(income_df[income_df["month"] == m]["amount"].sum()) if not income_df.empty else 0.0
        m_spd = float(living_spend_df[living_spend_df["month"] == m]["amount"].sum())
        m_inv = float(debits[(debits["month"] == m) & (debits["category"] == "Investments / SIP")]["amount"].sum())
        m_fee = float(debits[(debits["month"] == m) & (debits["category"] == "Bank Fees & Charges")]["amount"].sum())
        monthly_series.append({
            "month": m,
            "income": round(m_inc, 2),
            "spend": round(m_spd, 2),
            "invested": round(m_inv, 2),
            "fees": round(m_fee, 2),
            "net": round(m_inc - m_spd - m_inv, 2),
        })

    # Chart 2: Category Breakdown (living spend)
    cat_grp = (
        living_spend_df.groupby("category", as_index=False)
        .agg(amount=("amount", "sum"), count=("id", "count"))
        .sort_values("amount", ascending=False)
    )
    categories_chart = [
        {
            "category": r.category,
            "amount": round(float(r.amount), 2),
            "count": int(r.count),
            "pct": round(float(r.amount) / total_spend * 100.0, 1) if total_spend > 0 else 0.0,
        }
        for r in cat_grp.itertuples(index=False)
    ]

    # Chart 3: Leak breakdown by type
    type_labels = {
        "price_hike": "Price Hikes",
        "subscription": "Subscriptions",
        "duplicate": "Duplicates",
        "bank_fee": "Bank Fees",
        "micro_leak": "Micro-Leaks",
        "anomaly": "Anomalies",
        "category_creep": "Category Creep",
    }
    leak_breakdown = []
    for ltype, label in type_labels.items():
        subset = [f for f in active_findings if f["leak_type"] == ltype]
        if subset:
            leak_breakdown.append({
                "type": ltype,
                "label": label,
                "count": len(subset),
                "annual_impact": round(sum(f["annual_impact"] for f in subset), 2),
            })
    leak_breakdown.sort(key=lambda x: -x["annual_impact"])

    # Chart 4: Top merchants (living spend)
    top_m = (
        living_spend_df.groupby(["clean_merchant", "category"], as_index=False)
        .agg(amount=("amount", "sum"), count=("id", "count"))
        .sort_values("amount", ascending=False)
        .head(10)
    )
    top_merchants = [
        {"merchant": r.clean_merchant, "category": r.category, "amount": round(float(r.amount), 2), "count": int(r.count)}
        for r in top_m.itertuples(index=False)
    ]

    # Chart 5: Day-of-week profile
    dow_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    dow_grp = living_spend_df.groupby("day_of_week")["amount"].sum().to_dict()
    dow_profile = [
        {"day": dow_names[d], "amount": round(float(dow_grp.get(d, 0.0)), 2), "is_weekend": d >= 5}
        for d in range(7)
    ]

    return {
        "findings": raw_findings,
        "metrics": {
            "total_transactions": int(len(df)),
            "months_covered": months_covered,
            "date_min": df["txn_date"].min(),
            "date_max": df["txn_date"].max(),
            "total_income": round(total_income, 2),
            "total_spend": round(total_spend, 2),
            "total_invested": round(total_invested, 2),
            "net_cashflow": round(net_cashflow, 2),
            "savings_rate": round(savings_rate, 1),
            "leak_score": leak_score,
            "leak_grade": grade,
            "annual_reclaimable": round(reclaimable_annual, 2),
            "monthly_reclaimable": round(reclaimable_annual / 12.0, 2),
            "active_leaks": len(active_findings),
            "safe_leaks": len(raw_findings) - len(active_findings),
            "subscription_monthly": round(sub_monthly, 2),
            "subscription_count": len(sub_findings),
            "bank_fees_total": round(fee_total, 2),
            "duplicate_total": round(dup_total, 2),
            "weekend_multiplier": wknd_mult,
            "avg_weekday_spend": round(avg_wkdy, 2),
            "avg_weekend_spend": round(avg_wknd, 2),
        },
        "charts": {
            "monthly": monthly_series,
            "categories": categories_chart,
            "weekend_vs_weekday": [
                {"label": "Weekday Avg/Day", "amount": round(avg_wkdy, 2)},
                {"label": "Weekend Avg/Day", "amount": round(avg_wknd, 2)},
            ],
            "leak_breakdown": leak_breakdown,
            "top_merchants": top_merchants,
            "dow_profile": dow_profile,
        },
    }
