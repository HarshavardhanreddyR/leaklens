"""SQLite relational storage layer with safe read-only SQL copilot execution."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from config import SQLITE_DB_PATH

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    account_label TEXT NOT NULL,
    rows_parsed INTEGER NOT NULL,
    rows_inserted INTEGER NOT NULL,
    rows_duplicate INTEGER NOT NULL,
    date_min TEXT,
    date_max TEXT,
    imported_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    import_id INTEGER NOT NULL,
    txn_hash TEXT NOT NULL UNIQUE,
    txn_date TEXT NOT NULL,
    month TEXT NOT NULL,
    day_of_week INTEGER NOT NULL,
    is_weekend INTEGER NOT NULL,
    raw_narration TEXT NOT NULL,
    redacted_narration TEXT NOT NULL,
    clean_merchant TEXT NOT NULL,
    category TEXT NOT NULL,
    direction TEXT NOT NULL CHECK(direction IN ('debit','credit')),
    amount REAL NOT NULL,
    signed_amount REAL NOT NULL,
    balance REAL,
    account_label TEXT NOT NULL,
    source_file TEXT NOT NULL,
    FOREIGN KEY (import_id) REFERENCES imports(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_txn_date ON transactions(txn_date);
CREATE INDEX IF NOT EXISTS idx_txn_month ON transactions(month);
CREATE INDEX IF NOT EXISTS idx_txn_cat ON transactions(category);
CREATE INDEX IF NOT EXISTS idx_txn_merchant ON transactions(clean_merchant);
CREATE INDEX IF NOT EXISTS idx_txn_dir ON transactions(direction);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Public schema sent to Ollama (explicitly omits raw_narration for privacy!)
SQL_SCHEMA_FOR_AI = """
SQLite Table: transactions (read-only)
Columns:
- id (INTEGER): unique transaction ID
- txn_date (TEXT): ISO date 'YYYY-MM-DD'
- month (TEXT): 'YYYY-MM'
- day_of_week (INTEGER): 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
- is_weekend (INTEGER): 1 if Sat/Sun else 0
- redacted_narration (TEXT): PII-stripped bank narration
- clean_merchant (TEXT): normalized merchant name (e.g., 'Swiggy', 'Netflix', 'Bank SMS Alert Fee')
- category (TEXT): one of 'Income / Salary', 'Investments / SIP', 'Rent & Housing', 'Utilities & Recharge',
  'Food Delivery & Dining', 'Groceries & Quick Commerce', 'Subscriptions & OTT', 'Shopping & Retail',
  'Transport & Fuel', 'Travel & Stays', 'Healthcare & Pharmacy', 'Education & Learning',
  'Bank Fees & Charges', 'Transfers & P2P', 'Entertainment & Fitness', 'Cash Withdrawal', 'Other'
- direction (TEXT): 'debit' (money out) or 'credit' (money in)
- amount (REAL): always positive transaction amount
- signed_amount (REAL): negative for debit, positive for credit
- balance (REAL): running balance if available (may be NULL)
- account_label (TEXT): account name

Notes:
- Always exclude 'Income / Salary', 'Investments / SIP', 'Transfers & P2P' when computing living spending.
- Never reference raw_narration.
- Use standard SQLite SQL syntax only.
"""

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|BEGIN|COMMIT|ROLLBACK|SAVEPOINT|LOAD_EXTENSION|raw_narration)\b",
    re.IGNORECASE,
)


class SQLStore:
    def __init__(self, db_path: Path = SQLITE_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def insert_import(self, df: pd.DataFrame, filename: str, account_label: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO imports (filename, account_label, rows_parsed, rows_inserted, rows_duplicate, date_min, date_max, imported_at)
                VALUES (?, ?, ?, 0, 0, ?, ?, ?)
                """,
                (filename, account_label, int(len(df)), df["txn_date"].min(), df["txn_date"].max(), now),
            )
            import_id = int(cur.lastrowid)

            inserted = 0
            duplicates = 0
            for r in df.itertuples(index=False):
                res = conn.execute(
                    """
                    INSERT OR IGNORE INTO transactions (
                        import_id, txn_hash, txn_date, month, day_of_week, is_weekend,
                        raw_narration, redacted_narration, clean_merchant, category,
                        direction, amount, signed_amount, balance, account_label, source_file
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        import_id,
                        r.txn_hash,
                        r.txn_date,
                        r.month,
                        int(r.day_of_week),
                        int(r.is_weekend),
                        r.raw_narration,
                        r.redacted_narration,
                        r.clean_merchant,
                        r.category,
                        r.direction,
                        float(r.amount),
                        float(r.signed_amount),
                        None if pd.isna(r.balance) else float(r.balance),
                        r.account_label,
                        r.source_file,
                    ),
                )
                if res.rowcount > 0:
                    inserted += 1
                else:
                    duplicates += 1

            conn.execute(
                "UPDATE imports SET rows_inserted = ?, rows_duplicate = ? WHERE id = ?",
                (inserted, duplicates, import_id),
            )
            return {
                "import_id": import_id,
                "filename": filename,
                "account_label": account_label,
                "rows_parsed": int(len(df)),
                "rows_inserted": inserted,
                "rows_duplicate": duplicates,
                "date_min": df["txn_date"].min(),
                "date_max": df["txn_date"].max(),
            }

    def list_imports(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM imports ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def delete_import(self, import_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM imports WHERE id = ?", (import_id,))
            return cur.rowcount > 0

    def reset_all_transactions(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM transactions")
            conn.execute("DELETE FROM imports")

    def get_all_transactions_df(self) -> pd.DataFrame:
        with self._connect() as conn:
            return pd.read_sql_query("SELECT * FROM transactions ORDER BY txn_date DESC, id DESC", conn)

    def query_transactions(
        self,
        search: str = "",
        category: str = "",
        month: str = "",
        direction: str = "",
        account: str = "",
        sort_by: str = "txn_date",
        sort_dir: str = "desc",
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        allowed_sorts = {
            "txn_date": "txn_date",
            "amount": "amount",
            "clean_merchant": "clean_merchant",
            "category": "category",
            "direction": "direction",
        }
        col = allowed_sorts.get(sort_by, "txn_date")
        direction_sql = "ASC" if sort_dir.lower() == "asc" else "DESC"

        clauses = ["1=1"]
        params: list[Any] = []
        if search.strip():
            s = f"%{search.strip()}%"
            clauses.append("(clean_merchant LIKE ? OR redacted_narration LIKE ? OR category LIKE ?)")
            params.extend([s, s, s])
        if category.strip():
            clauses.append("category = ?")
            params.append(category.strip())
        if month.strip():
            clauses.append("month = ?")
            params.append(month.strip())
        if direction.strip() in ("debit", "credit"):
            clauses.append("direction = ?")
            params.append(direction.strip())
        if account.strip():
            clauses.append("account_label = ?")
            params.append(account.strip())

        where_sql = " AND ".join(clauses)
        offset = max(0, (page - 1) * per_page)

        with self._connect() as conn:
            total = int(conn.execute(f"SELECT COUNT(*) FROM transactions WHERE {where_sql}", params).fetchone()[0])
            rows = conn.execute(
                f"""
                SELECT id, txn_date, month, day_of_week, is_weekend, raw_narration,
                       redacted_narration, clean_merchant, category, direction,
                       amount, signed_amount, balance, account_label, source_file
                FROM transactions
                WHERE {where_sql}
                ORDER BY {col} {direction_sql}, id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, per_page, offset],
            ).fetchall()

            months = [r[0] for r in conn.execute("SELECT DISTINCT month FROM transactions ORDER BY month DESC").fetchall()]
            accounts = [r[0] for r in conn.execute("SELECT DISTINCT account_label FROM transactions ORDER BY account_label ASC").fetchall()]
            cats = [r[0] for r in conn.execute("SELECT DISTINCT category FROM transactions ORDER BY category ASC").fetchall()]

            return {
                "rows": [dict(r) for r in rows],
                "total": total,
                "page": page,
                "per_page": per_page,
                "total_pages": max(1, (total + per_page - 1) // per_page),
                "filters": {"months": months, "accounts": accounts, "categories": cats},
            }

    def update_transaction(self, txn_id: int, category: str | None = None, clean_merchant: str | None = None) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM transactions WHERE id = ?", (txn_id,)).fetchone()
            if not row:
                return None
            new_cat = category if category is not None else row["category"]
            new_merch = clean_merchant if clean_merchant is not None else row["clean_merchant"]
            conn.execute(
                "UPDATE transactions SET category = ?, clean_merchant = ? WHERE id = ?",
                (new_cat, new_merch, txn_id),
            )
            updated = conn.execute("SELECT * FROM transactions WHERE id = ?", (txn_id,)).fetchone()
            return dict(updated)

    def apply_rule_to_existing(self, pattern: str, category: str, display_name: str | None = None) -> int:
        """Re-tag existing transactions matching a saved merchant rule."""
        pat = pattern.strip().lower()
        if not pat:
            return 0
        like_pat = f"%{pat}%"
        with self._connect() as conn:
            if display_name and display_name.strip():
                cur = conn.execute(
                    """
                    UPDATE transactions
                    SET category = ?, clean_merchant = ?
                    WHERE lower(clean_merchant) LIKE ? OR lower(raw_narration) LIKE ?
                    """,
                    (category, display_name.strip(), like_pat, like_pat),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE transactions
                    SET category = ?
                    WHERE lower(clean_merchant) LIKE ? OR lower(raw_narration) LIKE ?
                    """,
                    (category, like_pat, like_pat),
                )
            return int(cur.rowcount)

    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def validate_readonly_sql(self, sql: str) -> str:
        """Ensure AI- or user-submitted SQL is a single safe SELECT/WITH query."""
        cleaned = (sql or "").strip()
        # Strip markdown fences if any slipped through
        cleaned = re.sub(r"^```(?:sql)?\s*", "", cleaned, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()
        cleaned = cleaned.rstrip(";").strip()
        if not cleaned:
            raise ValueError("Empty SQL query.")
        if ";" in cleaned:
            raise ValueError("Multiple SQL statements are not allowed.")
        if not re.match(r"^(SELECT|WITH)\b", cleaned, flags=re.IGNORECASE):
            raise ValueError("Only read-only SELECT queries are permitted.")
        if _FORBIDDEN_SQL_RE.search(cleaned):
            raise ValueError("Query blocked: unsafe keyword or private column referenced.")
        if "transactions" not in cleaned.lower():
            raise ValueError("Query must read from the transactions table.")
        return cleaned

    def execute_readonly_sql(self, sql: str, row_limit: int = 100) -> dict[str, Any]:
        safe_sql = self.validate_readonly_sql(sql)
        # Open SQLite in strict read-only URI mode for defense-in-depth
        uri = f"file:{self.db_path.resolve()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            conn.execute("PRAGMA query_only = ON;")
            conn.row_factory = sqlite3.Row
            cur = conn.execute(safe_sql)
            cols = [d[0] for d in cur.description] if cur.description else []
            fetched = cur.fetchmany(row_limit + 1)
            truncated = len(fetched) > row_limit
            rows = [dict(r) for r in fetched[:row_limit]]
            return {
                "sql": safe_sql,
                "columns": cols,
                "rows": rows,
                "row_count": len(rows),
                "truncated": truncated,
            }
        finally:
            conn.close()
