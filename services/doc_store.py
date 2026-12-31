"""Document store backed by MongoDB (pymongo) with automatic private JSON fallback."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import DOC_FALLBACK_PATH, MONGO_DB_NAME, MONGO_URI


class DocStore:
    """Stores flexible schemas: custom merchant rules, leak review states, AI query history."""

    def __init__(self, mongo_uri: str = MONGO_URI, db_name: str = MONGO_DB_NAME, fallback_path: Path = DOC_FALLBACK_PATH) -> None:
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.fallback_path = Path(fallback_path)
        self.fallback_path.parent.mkdir(parents=True, exist_ok=True)
        self.mode = "local_json"
        self.db = None
        self.status_message = "Using private local JSON document store (set MONGO_URI in .env for MongoDB)."
        self._connect_mongo()

    def _connect_mongo(self) -> None:
        if not self.mongo_uri:
            return
        try:
            from pymongo import MongoClient

            client = MongoClient(self.mongo_uri, serverSelectionTimeoutMS=2000)
            client.admin.command("ping")
            self.db = client[self.db_name]
            self.mode = "mongodb"
            self.status_message = f"Connected to MongoDB database '{self.db_name}'."
        except Exception as exc:
            self.db = None
            self.mode = "local_json"
            self.status_message = f"MongoDB unreachable ({type(exc).__name__}); safely using local JSON document store."

    def _load_json(self) -> dict[str, Any]:
        if not self.fallback_path.exists():
            return {"rules": [], "leak_states": {}, "ai_history": []}
        try:
            data = json.loads(self.fallback_path.read_text(encoding="utf-8"))
            data.setdefault("rules", [])
            data.setdefault("leak_states", {})
            data.setdefault("ai_history", [])
            return data
        except Exception:
            return {"rules": [], "leak_states": {}, "ai_history": []}

    def _save_json(self, data: dict[str, Any]) -> None:
        self.fallback_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def get_status(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "connected_mongo": self.mode == "mongodb",
            "database": self.db_name if self.mode == "mongodb" else self.fallback_path.name,
            "message": self.status_message,
        }

    # --- Custom Merchant Rules ---
    def list_rules(self) -> list[dict[str, Any]]:
        if self.mode == "mongodb" and self.db is not None:
            docs = list(self.db.merchant_rules.find({}, {"_id": 0}).sort("created_at", -1))
            return docs
        return list(reversed(self._load_json()["rules"]))

    def upsert_rule(self, pattern: str, category: str, display_name: str = "") -> dict[str, Any]:
        pat = pattern.strip().lower()
        doc = {
            "id": uuid.uuid4().hex[:12],
            "pattern": pat,
            "category": category.strip(),
            "display_name": display_name.strip(),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if self.mode == "mongodb" and self.db is not None:
            self.db.merchant_rules.update_one({"pattern": pat}, {"$set": doc}, upsert=True)
            return doc
        data = self._load_json()
        data["rules"] = [r for r in data["rules"] if r.get("pattern") != pat]
        data["rules"].append(doc)
        self._save_json(data)
        return doc

    def delete_rule(self, rule_id: str) -> bool:
        if self.mode == "mongodb" and self.db is not None:
            res = self.db.merchant_rules.delete_one({"id": rule_id})
            return res.deleted_count > 0
        data = self._load_json()
        before = len(data["rules"])
        data["rules"] = [r for r in data["rules"] if r.get("id") != rule_id]
        self._save_json(data)
        return len(data["rules"]) < before

    # --- Leak Review States ---
    def get_dismissed_keys(self) -> set[str]:
        if self.mode == "mongodb" and self.db is not None:
            docs = self.db.leak_states.find({"status": "safe"}, {"finding_key": 1, "_id": 0})
            return {d["finding_key"] for d in docs}
        states = self._load_json()["leak_states"]
        return {k for k, v in states.items() if v.get("status") == "safe"}

    def set_leak_state(self, finding_key: str, status: str, note: str = "") -> dict[str, Any]:
        entry = {
            "finding_key": finding_key,
            "status": status,  # "safe" | "active"
            "note": note,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if self.mode == "mongodb" and self.db is not None:
            self.db.leak_states.update_one({"finding_key": finding_key}, {"$set": entry}, upsert=True)
            return entry
        data = self._load_json()
        data["leak_states"][finding_key] = entry
        self._save_json(data)
        return entry

    # --- AI Query History ---
    def add_ai_history(self, question: str, sql: str, answer: str, engine: str, row_count: int) -> dict[str, Any]:
        entry = {
            "id": uuid.uuid4().hex[:12],
            "question": question,
            "sql": sql,
            "answer": answer,
            "engine": engine,
            "row_count": int(row_count),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if self.mode == "mongodb" and self.db is not None:
            self.db.ai_history.insert_one(dict(entry))
            return entry
        data = self._load_json()
        data["ai_history"].append(entry)
        data["ai_history"] = data["ai_history"][-40:]
        self._save_json(data)
        return entry

    def list_ai_history(self, limit: int = 12) -> list[dict[str, Any]]:
        if self.mode == "mongodb" and self.db is not None:
            return list(self.db.ai_history.find({}, {"_id": 0}).sort("created_at", -1).limit(limit))
        items = self._load_json()["ai_history"]
        return list(reversed(items[-limit:]))

    def clear_all(self) -> None:
        if self.mode == "mongodb" and self.db is not None:
            self.db.merchant_rules.delete_many({})
            self.db.leak_states.delete_many({})
            self.db.ai_history.delete_many({})
            return
        self._save_json({"rules": [], "leak_states": {}, "ai_history": []})
