"""Local-only Ollama AI Copilot with safe NL->SQL & smart deterministic fallback."""
from __future__ import annotations

import json
import re
from typing import Any

import requests

from config import CATEGORIES, OLLAMA_HOST, OLLAMA_MODEL
from services.sql_store import SQL_SCHEMA_FOR_AI, SQLStore


def check_ollama_status(host: str = OLLAMA_HOST) -> dict[str, Any]:
    """Probe local Ollama HTTP endpoint without failing if it is not installed/running."""
    base = (host or OLLAMA_HOST).rstrip("/")
    try:
        resp = requests.get(f"{base}/api/tags", timeout=1.5)
        if resp.status_code == 200:
            payload = resp.json()
            models = [m.get("name", "") for m in payload.get("models", []) if m.get("name")]
            return {
                "online": True,
                "host": base,
                "models": models,
                "default_model": OLLAMA_MODEL if OLLAMA_MODEL in models else (models[0] if models else ""),
            }
    except Exception:
        pass
    return {"online": False, "host": base, "models": [], "default_model": ""}


def _call_ollama(prompt: str, host: str, model: str, system: str = "", timeout: int = 25) -> str:
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.1},
    }
    if system:
        payload["system"] = system
    resp = requests.post(f"{host.rstrip('/')}/api/generate", json=payload, timeout=timeout)
    resp.raise_for_status()
    return str(resp.json().get("response", "")).strip()


def _extract_json_block(text: str) -> dict[str, Any] | None:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1)
    else:
        brace = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if brace:
            text = brace.group(0)
    try:
        return json.loads(text)
    except Exception:
        return None


def _plan_fallback_sql(question: str) -> tuple[str, str, str]:
    """Smart local rule-based NL->SQL planner (returns sql, chart_type, summary_hint)."""
    q = question.lower().strip()

    # Specific category filter detection
    matched_cat = None
    cat_aliases = {
        "food": "Food Delivery & Dining",
        "swiggy": "Food Delivery & Dining",
        "zomato": "Food Delivery & Dining",
        "dining": "Food Delivery & Dining",
        "coffee": "Food Delivery & Dining",
        "grocery": "Groceries & Quick Commerce",
        "groceries": "Groceries & Quick Commerce",
        "blinkit": "Groceries & Quick Commerce",
        "zepto": "Groceries & Quick Commerce",
        "subscription": "Subscriptions & OTT",
        "ott": "Subscriptions & OTT",
        "netflix": "Subscriptions & OTT",
        "shopping": "Shopping & Retail",
        "amazon": "Shopping & Retail",
        "flipkart": "Shopping & Retail",
        "travel": "Travel & Stays",
        "flight": "Travel & Stays",
        "uber": "Transport & Fuel",
        "fuel": "Transport & Fuel",
        "petrol": "Transport & Fuel",
        "transport": "Transport & Fuel",
        "commute": "Transport & Fuel",
        "fee": "Bank Fees & Charges",
        "penalty": "Bank Fees & Charges",
        "charge": "Bank Fees & Charges",
        "health": "Healthcare & Pharmacy",
        "medical": "Healthcare & Pharmacy",
        "rent": "Rent & Housing",
        "utility": "Utilities & Recharge",
        "utilities": "Utilities & Recharge",
        "recharge": "Utilities & Recharge",
        "electric": "Utilities & Recharge",
        "gym": "Entertainment & Fitness",
        "movie": "Entertainment & Fitness",
        "entertainment": "Entertainment & Fitness",
        "sip": "Investments / SIP",
        "invest": "Investments / SIP",
    }
    for alias, cat in cat_aliases.items():
        if alias in q:
            matched_cat = cat
            break

    non_spend = "('Income / Salary', 'Investments / SIP', 'Transfers & P2P')"

    if any(k in q for k in ("weekend", "saturday", "sunday", "weekday")):
        if any(k in q for k in ("month", "jump", "trend", "last 3", "quarter")):
            sql = f"""
            SELECT month,
                   CASE WHEN is_weekend = 1 THEN 'Weekend' ELSE 'Weekday' END AS day_type,
                   COUNT(*) AS txns,
                   ROUND(SUM(amount), 2) AS total_spent,
                   ROUND(AVG(amount), 2) AS avg_ticket
            FROM transactions
            WHERE direction = 'debit' AND category NOT IN {non_spend}
            GROUP BY month, is_weekend
            ORDER BY month ASC, day_type ASC
            """
            return sql.strip(), "table", "Monthly weekend vs weekday living spend trend."
        sql = f"""
        SELECT CASE WHEN is_weekend = 1 THEN 'Weekend (Sat-Sun)' ELSE 'Weekday (Mon-Fri)' END AS day_type,
               COUNT(*) AS txns,
               ROUND(SUM(amount), 2) AS total_spent,
               ROUND(AVG(amount), 2) AS avg_ticket,
               ROUND(SUM(amount) / NULLIF(COUNT(DISTINCT txn_date), 0), 2) AS avg_per_active_day
        FROM transactions
        WHERE direction = 'debit' AND category NOT IN {non_spend}
        GROUP BY is_weekend
        ORDER BY total_spent DESC
        """
        return sql.strip(), "bar", "Weekend vs weekday discretionary & living spending comparison."

    if any(k in q for k in ("fee", "penalt", "charges", "gst", "sms alert", "interest charge")):
        sql = """
        SELECT clean_merchant AS fee_type,
               COUNT(*) AS occurrences,
               ROUND(SUM(amount), 2) AS total_paid,
               MIN(txn_date) AS first_seen,
               MAX(txn_date) AS last_seen
        FROM transactions
        WHERE direction = 'debit' AND category = 'Bank Fees & Charges'
        GROUP BY clean_merchant
        ORDER BY total_paid DESC
        """
        return sql.strip(), "bar", "All detected bank fees, penalties, and hidden charges."

    if any(k in q for k in ("subscri", "ott", "recurring", "price hike", "monthly plan", "membership")):
        sql = """
        SELECT clean_merchant AS merchant,
               COUNT(*) AS charges,
               ROUND(MIN(amount), 2) AS min_charge,
               ROUND(MAX(amount), 2) AS max_charge,
               ROUND(SUM(amount), 2) AS total_spent,
               MAX(txn_date) AS last_billed
        FROM transactions
        WHERE direction = 'debit' AND category IN ('Subscriptions & OTT', 'Entertainment & Fitness')
        GROUP BY clean_merchant
        ORDER BY total_spent DESC
        """
        return sql.strip(), "bar", "Subscriptions and recurring memberships showing min/max amounts (spot price hikes!)."

    if any(k in q for k in ("income", "salary", "saving", "cashflow", "cash flow", "net ", "earned")):
        sql = f"""
        SELECT month,
               ROUND(SUM(CASE WHEN direction = 'credit' AND category = 'Income / Salary' THEN amount ELSE 0 END), 2) AS income,
               ROUND(SUM(CASE WHEN direction = 'debit' AND category NOT IN {non_spend} THEN amount ELSE 0 END), 2) AS spending,
               ROUND(SUM(CASE WHEN direction = 'debit' AND category = 'Investments / SIP' THEN amount ELSE 0 END), 2) AS invested
        FROM transactions
        GROUP BY month
        ORDER BY month ASC
        """
        return sql.strip(), "bar", "Monthly income, living spend, and investment cashflow summary."

    if any(k in q for k in ("small", "micro", "chai", "tea", "coffee", "under 200", "impulse")):
        sql = f"""
        SELECT clean_merchant AS merchant,
               category,
               COUNT(*) AS small_txns,
               ROUND(AVG(amount), 2) AS avg_amount,
               ROUND(SUM(amount), 2) AS total_spent
        FROM transactions
        WHERE direction = 'debit' AND amount <= 250 AND category NOT IN {non_spend}
        GROUP BY clean_merchant, category
        HAVING COUNT(*) >= 3
        ORDER BY total_spent DESC
        LIMIT 12
        """
        return sql.strip(), "bar", "Frequent micro-transactions (≤250) compounding into silent leaks."

    if any(k in q for k in ("largest", "biggest", "highest", "top expense", "expensive", "spike", "outlier", "anomal")):
        sql = f"""
        SELECT txn_date, clean_merchant AS merchant, category, ROUND(amount, 2) AS amount
        FROM transactions
        WHERE direction = 'debit' AND category NOT IN {non_spend}
        ORDER BY amount DESC
        LIMIT 12
        """
        return sql.strip(), "bar", "Largest individual living-expense transactions."

    if any(k in q for k in ("day of week", "which day", "most active day", "monday", "friday")):
        sql = f"""
        SELECT CASE day_of_week
                 WHEN 0 THEN 'Mon' WHEN 1 THEN 'Tue' WHEN 2 THEN 'Wed'
                 WHEN 3 THEN 'Thu' WHEN 4 THEN 'Fri' WHEN 5 THEN 'Sat' ELSE 'Sun' END AS weekday,
               COUNT(*) AS txns,
               ROUND(SUM(amount), 2) AS total_spent
        FROM transactions
        WHERE direction = 'debit' AND category NOT IN {non_spend}
        GROUP BY day_of_week
        ORDER BY day_of_week ASC
        """
        return sql.strip(), "bar", "Spending distribution across days of the week."

    if any(k in q for k in ("merchant", "where do i spend", "top 10", "most frequent", "top store")):
        where_extra = f"AND category = '{matched_cat}'" if matched_cat else ""
        sql = f"""
        SELECT clean_merchant AS merchant,
               category,
               COUNT(*) AS txns,
               ROUND(SUM(amount), 2) AS total_spent,
               ROUND(AVG(amount), 2) AS avg_ticket
        FROM transactions
        WHERE direction = 'debit' AND category NOT IN {non_spend} {where_extra}
        GROUP BY clean_merchant, category
        ORDER BY total_spent DESC
        LIMIT 10
        """
        label = f"Top 10 merchants in {matched_cat}." if matched_cat else "Top 10 merchants by total living spend."
        return sql.strip(), "bar", label

    if matched_cat and any(k in q for k in ("month", "trend", "over time", "jump", "growth", "change", "last")):
        sql = f"""
        SELECT month,
               COUNT(*) AS txns,
               ROUND(SUM(amount), 2) AS total_spent,
               ROUND(AVG(amount), 2) AS avg_ticket
        FROM transactions
        WHERE direction = 'debit' AND category = '{matched_cat}'
        GROUP BY month
        ORDER BY month ASC
        """
        return sql.strip(), "bar", f"Monthly spending trend for {matched_cat}."

    if matched_cat:
        sql = f"""
        SELECT clean_merchant AS merchant,
               COUNT(*) AS txns,
               ROUND(SUM(amount), 2) AS total_spent,
               ROUND(AVG(amount), 2) AS avg_ticket,
               MAX(txn_date) AS last_date
        FROM transactions
        WHERE direction = 'debit' AND category = '{matched_cat}'
        GROUP BY clean_merchant
        ORDER BY total_spent DESC
        LIMIT 15
        """
        return sql.strip(), "bar", f"Breakdown of merchants inside {matched_cat}."

    if any(k in q for k in ("month", "monthly", "trend", "over time", "history")):
        sql = f"""
        SELECT month,
               COUNT(*) AS txns,
               ROUND(SUM(amount), 2) AS total_spent
        FROM transactions
        WHERE direction = 'debit' AND category NOT IN {non_spend}
        GROUP BY month
        ORDER BY month ASC
        """
        return sql.strip(), "bar", "Total monthly living spend trend."

    # Default: Category breakdown
    sql = f"""
    SELECT category,
           COUNT(*) AS txns,
           ROUND(SUM(amount), 2) AS total_spent,
           ROUND(AVG(amount), 2) AS avg_ticket
    FROM transactions
    WHERE direction = 'debit' AND category NOT IN {non_spend}
    GROUP BY category
    ORDER BY total_spent DESC
    """
    return sql.strip(), "bar", "Overall spending breakdown by category."


def _summarize_rows_locally(summary_hint: str, rows: list[dict[str, Any]], currency_symbol: str) -> str:
    if not rows:
        return f"{summary_hint} No matching transactions were found in your imported data."
    first = rows[0]
    keys = list(first.keys())
    label_key = keys[0]
    num_keys = [k for k in keys[1:] if isinstance(first.get(k), (int, float))]
    if num_keys:
        # Prefer total/amount/spent column
        val_key = next((k for k in num_keys if any(w in k.lower() for w in ("total", "spent", "paid", "amount", "income", "spending"))), num_keys[0])
        top_items = sorted(rows, key=lambda r: float(r.get(val_key) or 0), reverse=True)[:3]
        parts = [f"**{r.get(label_key)}** ({currency_symbol}{float(r.get(val_key) or 0):,.0f})" for r in top_items]
        grand_total = sum(float(r.get(val_key) or 0) for r in rows)
        return f"{summary_hint} Found **{len(rows)}** row(s) totaling **{currency_symbol}{grand_total:,.2f}**. Top highlights: {', '.join(parts)}."
    return f"{summary_hint} Returned **{len(rows)}** row(s)."


def ask_money_copilot(
    question: str,
    sql_store: SQLStore,
    host: str = OLLAMA_HOST,
    model: str = "",
    currency_symbol: str = "₹",
) -> dict[str, Any]:
    """Answer a natural-language finance question using local Ollama (or smart fallback) + read-only SQL."""
    q = (question or "").strip()
    if not q:
        raise ValueError("Please enter a question.")

    status = check_ollama_status(host)
    chosen_model = model.strip() or status.get("default_model", "")
    engine = "local_planner"
    sql = ""
    chart_type = "bar"
    summary_hint = ""

    if status["online"] and chosen_model:
        prompt = f"""
Convert the user's personal finance question into ONE read-only SQLite SELECT query.
{SQL_SCHEMA_FOR_AI}
Return STRICT JSON ONLY with keys:
{{"sql": "SELECT ...", "chart_type": "bar"|"table", "explanation": "short 1-sentence plain-English title"}}

User Question: {q}
"""
        try:
            raw = _call_ollama(
                prompt,
                host=status["host"],
                model=chosen_model,
                system="You are a strict SQLite analyst. Output valid JSON only. Never modify data.",
            )
            parsed = _extract_json_block(raw)
            if parsed and parsed.get("sql"):
                candidate = sql_store.validate_readonly_sql(parsed["sql"])
                sql = candidate
                chart_type = parsed.get("chart_type", "bar") if parsed.get("chart_type") in ("bar", "table") else "bar"
                summary_hint = str(parsed.get("explanation", "")).strip() or "Query executed via local Ollama."
                engine = f"ollama:{chosen_model}"
        except Exception:
            sql = ""

    if not sql:
        sql, chart_type, summary_hint = _plan_fallback_sql(q)

    exec_result = sql_store.execute_readonly_sql(sql, row_limit=50)
    rows = exec_result["rows"]

    # Generate friendly answer (try Ollama phrasing if online, else fast deterministic summary)
    answer = ""
    if engine.startswith("ollama:") and rows:
        try:
            summarize_prompt = f"""
User question: {q}
SQL executed: {exec_result['sql']}
Result rows (JSON, up to 15): {json.dumps(rows[:15])}
Currency symbol: {currency_symbol}
Write a crisp 2-3 sentence actionable answer with exact numbers from the rows. Do not invent numbers.
"""
            answer = _call_ollama(summarize_prompt, host=status["host"], model=chosen_model, timeout=18)
        except Exception:
            answer = ""
    if not answer:
        answer = _summarize_rows_locally(summary_hint, rows, currency_symbol)

    return {
        "question": q,
        "answer": answer,
        "sql": exec_result["sql"],
        "columns": exec_result["columns"],
        "rows": rows,
        "row_count": exec_result["row_count"],
        "truncated": exec_result["truncated"],
        "chart_type": chart_type,
        "engine": engine,
        "ollama_online": status["online"],
    }


def explain_unknown_merchant(
    redacted_narration: str,
    clean_merchant: str,
    host: str = OLLAMA_HOST,
    model: str = "",
) -> dict[str, Any]:
    """Use local Ollama (with heuristic fallback) to suggest clean name & category for weird narrations."""
    status = check_ollama_status(host)
    chosen_model = model.strip() or status.get("default_model", "")
    if status["online"] and chosen_model:
        prompt = f"""
Identify this PII-redacted bank/UPI narration and classify it into ONE category from:
{json.dumps(CATEGORIES)}

Narration: {redacted_narration}
Current guess: {clean_merchant}

Return strict JSON only: {{"display_name": "...", "category": "...", "reason": "short 1 sentence"}}
"""
        try:
            raw = _call_ollama(prompt, host=status["host"], model=chosen_model, timeout=15)
            parsed = _extract_json_block(raw)
            if parsed and parsed.get("category") in CATEGORIES:
                return {
                    "display_name": str(parsed.get("display_name") or clean_merchant)[:60],
                    "category": parsed["category"],
                    "reason": str(parsed.get("reason", "")),
                    "engine": f"ollama:{chosen_model}",
                }
        except Exception:
            pass

    return {
        "display_name": clean_merchant,
        "category": "Other",
        "reason": "Ollama is offline — start Ollama locally for AI merchant guessing, or pick a category manually and save it as a permanent rule.",
        "engine": "local_fallback",
    }
