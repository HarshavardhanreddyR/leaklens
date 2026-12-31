import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.getenv("LEAKLENS_DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

SQLITE_DB_PATH = Path(os.getenv("SQLITE_DB_PATH", DATA_DIR / "leaklens.db"))
DOC_FALLBACK_PATH = Path(os.getenv("DOC_FALLBACK_PATH", DATA_DIR / "doc_store.json"))
SAMPLE_DATA_DIR = BASE_DIR / "sample_data"
POWERBI_DIR = BASE_DIR / "powerbi"

MONGO_URI = os.getenv("MONGO_URI", "").strip()
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "leaklens")

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "")

DEFAULT_CURRENCY = os.getenv("DEFAULT_CURRENCY", "INR")
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "15"))

CURRENCY_SYMBOLS = {
    "INR": "₹",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
}

CATEGORIES = [
    "Income / Salary",
    "Investments / SIP",
    "Rent & Housing",
    "Utilities & Recharge",
    "Food Delivery & Dining",
    "Groceries & Quick Commerce",
    "Subscriptions & OTT",
    "Shopping & Retail",
    "Transport & Fuel",
    "Travel & Stays",
    "Healthcare & Pharmacy",
    "Education & Learning",
    "Bank Fees & Charges",
    "Transfers & P2P",
    "Entertainment & Fitness",
    "Cash Withdrawal",
    "Other",
]

NON_SPEND_CATEGORIES = {"Income / Salary", "Investments / SIP", "Transfers & P2P"}
DISCRETIONARY_CATEGORIES = {
    "Food Delivery & Dining",
    "Shopping & Retail",
    "Subscriptions & OTT",
    "Entertainment & Fitness",
    "Travel & Stays",
}
