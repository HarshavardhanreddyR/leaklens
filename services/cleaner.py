"""Privacy-first narration sanitizer, merchant normalizer, and categorizer."""
from __future__ import annotations

import re
from typing import Any

# Patterns stripped from raw narrations before AI processing or merchant grouping
_UPI_PREFIX_RE = re.compile(
    r"^(?:UPI(?:/(?:DR|CR|P2M|P2A|REV|INTENT))?|IMPS(?:/P2[AM])?|NEFT(?:/[A-Z0-9]+)?|"
    r"RTGS(?:/[A-Z0-9]+)?|POS\s+|ATM\s*(?:WDL|CASH)?\s*|ACH\s*D?-?\s*|ECS\s+|NACH\s+|"
    r"BIL/INFT/|MB:|INB/|IB\s+|VISA\s+|MC\s+)",
    re.IGNORECASE,
)
_EMAIL_OR_VPA_RE = re.compile(r"\b[\w.\-+]+@[\w.\-]+\b")
_CARD_MASK_RE = re.compile(r"\b(?:\d{4}[\s\-]?[Xx*]{2,8}[\s\-]?[Xx*\d]{2,8}|\d{4}[Xx*]+\d{2,4})\b")
_PHONE_RE = re.compile(r"(?:\+?91[\-\s]?)?\b[6-9]\d{9}\b")
_LONG_DIGITS_RE = re.compile(r"\b\d{6,}\b")
_TRAILING_REF_RE = re.compile(r"\b(?:REF|UTR|TXN|ID|NO|ORDER|INV)[\s:/#-]*[A-Z0-9]{4,}\b", re.IGNORECASE)
_BANK_CODES_RE = re.compile(
    r"\b(?:HDFC|ICICI|SBIN|SBI|UTIB|AXIS|KKBK|KOTAK|YESB|YES|BARB|BOB|PNB|CNRB|IDFB|INDUS|PYTM|PAYTM|OKAXIS|OKICICI|OKHDFCBANK|OKSBI|YBL|IBL|AXL|APL|WAICICI|PAY|UPI|DR|CR|P2M|P2A|BANGALORE|BLR|MUMBAI|MUM|DELHI|HYDERABAD|HYD|CHENNAI|PUNE|KOLKATA|GURUGRAM|NOIDA|IN|IND)\b",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9&'.+\s]")
_MULTISPACE_RE = re.compile(r"\s+")

# Order matters: more specific rules first (especially Bank Fees & Subscriptions)
CATEGORY_RULES: list[tuple[str, str, list[str]]] = [
    # (category, canonical_display_if_matched_or_empty, keywords)
    ("Bank Fees & Charges", "", [
        "sms alert", "sms chg", "sms charge", "min bal", "minimum balance", "mab penalty",
        "non maintenance", "amb charge", "amb chg", "debit card annual", "annual fee",
        "card fee", "joining fee", "renewal fee", "imps charge", "neft charge",
        "atm fee", "excess atm", "cash handling", "cheque bounce", "ecs return",
        "nach return", "late payment", "late fee", "finance charge", "interest charge",
        "overlimit", "forex markup", "currency conv", "convenience fee", "gateway fee",
        "platform fee", "service charge", "gst on", "cgst", "sgst", "igst", "folio charge",
        "account maintenance", "ledger folio", "penal interest", "penalty", "charge:",
        "charges", "bank fee", "processing fee",
    ]),
    ("Income / Salary", "", [
        "salary", "payroll", "sal cr", "stipend", "bonus credit", "dividend",
        "interest credit", "int.pd", "int pd", "sb interest", "fd interest",
        "refund", "cashback", "reimbursement", "freelance", "consulting payout",
    ]),
    ("Investments / SIP", "", [
        "zerodha", "groww", "upstox", "kuvera", "angelone", "angel one", "coin by zerodha",
        "sip ", "mutual fund", "iccl", "bse star", "cams", "kfintech", "nps ", "ppf ",
        "smallcase", "etmoney", "indmoney", "hdfc mf", "sbi mf", "paragh parikh", "parag parikh",
        "axis mf", "navi mf", "lic premium", "hdfc life", "icici pru", "max life", "sbi life",
        "digit insurance", "acko", "policybazaar",
    ]),
    ("Subscriptions & OTT", "", [
        "netflix", "spotify", "amazon prime", "prime video", "hotstar", "disney+",
        "disney plus", "jiocinema", "sonyliv", "zee5", "apple.com/bill", "apple services",
        "icloud", "google one", "google storage", "youtube premium", "yt premium",
        "chatgpt", "openai", "claude", "anthropic", "github", "adobe", "canva",
        "notion", "figma", "microsoft 365", "office 365", "linkedin premium",
        "medium", "substack", "dropbox", "nordvpn", "expressvpn", "domain", "godaddy",
        "namecheap", "audible", "kindle unlimited", "crunchyroll", "mubi", "jiosaavn",
        "gaana", "wynk", "timesprime", "times prime", "swiggy one", "zomato gold",
        "newsletter", "patreon", "cursor", "grammarly", "duolingo", "headspace",
        "calm app", "1password", "bitwarden",
    ]),
    ("Entertainment & Fitness", "", [
        "cult.fit", "cultfit", "curefit", "gold's gym", "golds gym", "anytime fitness",
        "fitness", "gym ", "bookmyshow", "pvr", "inox", "cinepolis", "movie", "concert",
        "steam", "playstation", "xbox", "riot games", "bowling", "gaming", "club ",
    ]),
    ("Food Delivery & Dining", "", [
        "swiggy", "zomato", "eatsure", "ubereats", "doordash", "dominos", "domino's",
        "pizza hut", "mcdonalds", "mcdonald's", "kfc", "burger king", "starbucks",
        "third wave", "blue tokai", "ccd", "cafe coffee", "chai point", "chaayos",
        "barbeque nation", "haldiram", "saravana", "subway", "baskin robbins", "krispy kreme",
        "restaurant", "cafe", "bakery", "biryani", "diner", "bistro", "tea stall", "coffee",
        "canteen", "juice", "sweet", "tiffin", "mess ", "snacks",
    ]),
    ("Groceries & Quick Commerce", "", [
        "blinkit", "zepto", "instamart", "bigbasket", "bbdaily", "dunzo", "jiomart",
        "dmart", "d-mart", "reliance smart", "more supermarket", "spencers", "nature's basket",
        "ratnadeep", "freshmart", "supermarket", "kirana", "grocery", "groceries",
        "milk", "country delight", "licious", "fresh", "vegetables", "mart ", "provision",
    ]),
    ("Rent & Housing", "", [
        "house rent", "monthly rent", "rent pay", "nobroker", "cred rent", "mygate",
        "apartment", "maintenance society", "flat rent", "landlord", "pg rent", "hostel",
        "housing", "interior", "urban company", "urbanclap",
    ]),
    ("Utilities & Recharge", "", [
        "electricity", "bescom", "tata power", "adani electricity", "mseb", "tsspdcl",
        "tneb", "bses", "uppcl", "water bill", "bwssb", "gas bill", "indane", "hp gas",
        "bharat gas", "mahanagar gas", "igl", "act fibernet", "airtel", "jio ", "jiofiber",
        "vi ", "vodafone", "bsnl", "broadband", "recharge", "postpaid", "prepaid",
        "dth", "tata play", "tata sky", "billdesk", "bbps", "municipal", "fastag",
    ]),
    ("Transport & Fuel", "", [
        "uber", "ola ", "olacabs", "rapido", "namma yatri", "blusmart", "meru",
        "metro", "bmrc", "dmrc", "hpcl", "bpcl", "iocl", "indian oil", "bharat petroleum",
        "shell ", "petrol", "diesel", "fuel", "auto ", "cab ", "parking", "toll", "yulu",
    ]),
    ("Travel & Stays", "", [
        "indigo", "air india", "vistara", "akasa", "spicejet", "makemytrip", "mmt",
        "goibibo", "cleartrip", "yatra", "ixigo", "irctc", "redbus", "abhibus",
        "airbnb", "oyo", "booking.com", "agoda", "marriott", "taj hotel", "hotel",
        "resort", "flight", "airlines", "lounge",
    ]),
    ("Shopping & Retail", "", [
        "amazon", "flipkart", "myntra", "ajio", "meesho", "nykaa", "tata cliq",
        "croma", "reliance digital", "vijay sales", "apple store", "ikea", "decathlon",
        "zara", "h&m", "uniqlo", "westside", "pantaloons", "lifestyle", "lenskart",
        "firstcry", "pepperfry", "zudio", "retail", "store", "mall", "electronics",
        "fashion", "apparel", "shoe", "watch", "boat ", "noise ",
    ]),
    ("Healthcare & Pharmacy", "", [
        "apollo", "medplus", "1mg", "tata 1mg", "pharmeasy", "netmeds", "practo",
        "hospital", "clinic", "diagnostic", "thyrocare", "lal path", "dr ", "doctor",
        "pharmacy", "medical", "chemist", "dental", "health", "lab ", "pathology",
    ]),
    ("Education & Learning", "", [
        "udemy", "coursera", "edx", "pluralsight", "scaler", "upgrad", "byjus",
        "unacademy", "physicswallah", "college", "university", "tuition", "school",
        "exam fee", "certification", "books", "kindle", "crossword", "sapna book",
    ]),
    ("Cash Withdrawal", "", [
        "atm wdl", "atm cash", "cash withdrawal", "self wdl", "cdm ", "nfs atm",
    ]),
    ("Transfers & P2P", "", [
        "self transfer", "own account", "transfer to", "sent to", "p2a", "family",
        "friend", "split", "cred club", "credit card bill", "cc bill", "card payment",
        "wallet load", "paytm wallet", "amazon pay balance",
    ]),
]

# Friendly canonical merchant names for well-known brands
CANONICAL_MERCHANTS: list[tuple[str, str]] = [
    ("netflix", "Netflix"),
    ("spotify", "Spotify"),
    ("youtube premium", "YouTube Premium"),
    ("yt premium", "YouTube Premium"),
    ("amazon prime", "Amazon Prime"),
    ("prime video", "Amazon Prime Video"),
    ("hotstar", "Disney+ Hotstar"),
    ("disney+", "Disney+ Hotstar"),
    ("jiocinema", "JioCinema"),
    ("sonyliv", "SonyLIV"),
    ("zee5", "ZEE5"),
    ("apple.com/bill", "Apple Services"),
    ("icloud", "Apple iCloud"),
    ("google one", "Google One"),
    ("google storage", "Google One"),
    ("openai", "OpenAI / ChatGPT"),
    ("chatgpt", "OpenAI / ChatGPT"),
    ("anthropic", "Anthropic / Claude"),
    ("github", "GitHub"),
    ("adobe", "Adobe Creative Cloud"),
    ("canva", "Canva"),
    ("notion", "Notion"),
    ("figma", "Figma"),
    ("microsoft 365", "Microsoft 365"),
    ("linkedin premium", "LinkedIn Premium"),
    ("grammarly", "Grammarly"),
    ("nordvpn", "NordVPN"),
    ("audible", "Audible"),
    ("swiggy one", "Swiggy One"),
    ("swiggy instamart", "Swiggy Instamart"),
    ("instamart", "Swiggy Instamart"),
    ("swiggy", "Swiggy"),
    ("zomato gold", "Zomato Gold"),
    ("zomato", "Zomato"),
    ("blinkit", "Blinkit"),
    ("zepto", "Zepto"),
    ("bigbasket", "BigBasket"),
    ("bbdaily", "BB Daily"),
    ("jiomart", "JioMart"),
    ("dmart", "DMart"),
    ("d-mart", "DMart"),
    ("amazon", "Amazon"),
    ("flipkart", "Flipkart"),
    ("myntra", "Myntra"),
    ("ajio", "Ajio"),
    ("meesho", "Meesho"),
    ("nykaa", "Nykaa"),
    ("starbucks", "Starbucks"),
    ("blue tokai", "Blue Tokai"),
    ("third wave", "Third Wave Coffee"),
    ("chai point", "Chai Point"),
    ("chaayos", "Chaayos"),
    ("dominos", "Domino's Pizza"),
    ("domino's", "Domino's Pizza"),
    ("mcdonalds", "McDonald's"),
    ("kfc", "KFC"),
    ("uber", "Uber"),
    ("ola", "Ola"),
    ("rapido", "Rapido"),
    ("namma yatri", "Namma Yatri"),
    ("blusmart", "BluSmart"),
    ("cult.fit", "Cult.fit"),
    ("cultfit", "Cult.fit"),
    ("curefit", "Cult.fit"),
    ("bookmyshow", "BookMyShow"),
    ("pvr", "PVR Cinemas"),
    ("inox", "INOX"),
    ("airtel", "Airtel"),
    ("jiofiber", "JioFiber"),
    ("act fibernet", "ACT Fibernet"),
    ("bescom", "BESCOM Electricity"),
    ("tata power", "Tata Power"),
    ("zerodha", "Zerodha"),
    ("groww", "Groww"),
    ("upstox", "Upstox"),
    ("kuvera", "Kuvera"),
    ("apollo", "Apollo Pharmacy"),
    ("medplus", "MedPlus"),
    ("pharmeasy", "PharmEasy"),
    ("1mg", "Tata 1mg"),
    ("irctc", "IRCTC"),
    ("indigo", "IndiGo Airlines"),
    ("makemytrip", "MakeMyTrip"),
    ("hpcl", "HPCL Fuel"),
    ("bpcl", "BPCL Fuel"),
    ("iocl", "Indian Oil"),
    ("urban company", "Urban Company"),
    ("croma", "Croma"),
    ("decathlon", "Decathlon"),
    ("lenskart", "Lenskart"),
    ("ikea", "IKEA"),
    ("fastag", "FASTag"),
    ("tata play", "Tata Play"),
    ("cred", "CRED"),
]


def redact_pii(text: str) -> str:
    """Strip account numbers, card digits, UPI handles, phone numbers, and ref IDs."""
    if not text:
        return ""
    s = str(text)
    s = _EMAIL_OR_VPA_RE.sub("[VPA_REDACTED]", s)
    s = _CARD_MASK_RE.sub("[CARD_REDACTED]", s)
    s = _PHONE_RE.sub("[PHONE_REDACTED]", s)
    s = _TRAILING_REF_RE.sub("[REF_REDACTED]", s)
    s = _LONG_DIGITS_RE.sub("[ID_REDACTED]", s)
    return _MULTISPACE_RE.sub(" ", s).strip()


def extract_clean_merchant(raw_narration: str) -> str:
    """Normalize a messy bank/UPI narration into a clean merchant name."""
    if not raw_narration:
        return "Unknown Merchant"

    original_lower = str(raw_narration).lower()

    # Check specific bank fee descriptions first so fees keep meaningful names
    if any(k in original_lower for k in ("sms alert", "sms chg", "sms charge")):
        return "Bank SMS Alert Fee"
    if any(k in original_lower for k in ("min bal", "minimum balance", "mab penalty", "non maintenance", "amb charge")):
        return "Minimum Balance Penalty"
    if any(k in original_lower for k in ("debit card annual", "annual fee", "card fee")):
        return "Card Annual Fee"
    if any(k in original_lower for k in ("imps charge", "neft charge")):
        return "Bank Transfer Fee"
    if any(k in original_lower for k in ("excess atm", "atm fee")):
        return "ATM Excess Usage Fee"
    if "forex markup" in original_lower or "currency conv" in original_lower:
        return "Forex Markup Fee"
    if "late payment" in original_lower or "late fee" in original_lower:
        return "Late Payment Fee"
    if "convenience fee" in original_lower or "platform fee" in original_lower:
        return "Convenience Fee"
    if any(k in original_lower for k in ("gst on", "cgst", "sgst", "igst")):
        return "GST on Bank Fee"
    if "interest credit" in original_lower or "sb interest" in original_lower or "int.pd" in original_lower:
        return "Savings Interest Credit"
    if "salary" in original_lower or "payroll" in original_lower or "sal cr" in original_lower:
        return "Monthly Salary"

    # Match canonical well-known merchant names
    for keyword, canonical in CANONICAL_MERCHANTS:
        # Handle short words carefully with boundary check
        if len(keyword) <= 3:
            if re.search(rf"\b{re.escape(keyword)}\b", original_lower):
                return canonical
        elif keyword in original_lower:
            return canonical

    # Otherwise strip UPI/POS wrappers, PII, bank codes, and noise
    cleaned = redact_pii(raw_narration)
    cleaned = cleaned.replace("[VPA_REDACTED]", " ")
    cleaned = cleaned.replace("[CARD_REDACTED]", " ")
    cleaned = cleaned.replace("[PHONE_REDACTED]", " ")
    cleaned = cleaned.replace("[REF_REDACTED]", " ")
    cleaned = cleaned.replace("[ID_REDACTED]", " ")

    # Split UPI slash-delimited fields and pick most descriptive chunk
    if "/" in cleaned:
        parts = [p.strip() for p in cleaned.split("/") if p.strip()]
        candidates = []
        for part in parts:
            p_clean = _BANK_CODES_RE.sub(" ", part)
            p_clean = _NON_ALNUM_RE.sub(" ", p_clean)
            p_clean = _MULTISPACE_RE.sub(" ", p_clean).strip()
            alpha_chars = sum(c.isalpha() for c in p_clean)
            if alpha_chars >= 3:
                candidates.append(p_clean)
        if candidates:
            cleaned = max(candidates, key=lambda x: (sum(c.isalpha() for c in x), -len(x.split())))
        else:
            cleaned = parts[0] if parts else cleaned

    cleaned = _UPI_PREFIX_RE.sub("", cleaned).strip()
    cleaned = _BANK_CODES_RE.sub(" ", cleaned)
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned)
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip(" -._")

    # Trim overly long trailing fragments
    words = [w for w in cleaned.split() if len(w) > 1 or w in {"&"}]
    if not words:
        return "Unknown Merchant"
    merchant = " ".join(words[:4])
    return merchant.title()


def categorize_transaction(
    raw_narration: str,
    clean_merchant: str,
    direction: str,
    custom_rules: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Return (category, matched_merchant_override) using custom rules + built-in rules."""
    haystack = f"{clean_merchant} {raw_narration}".lower()

    # 1. User-saved custom rules (highest priority)
    if custom_rules:
        for rule in custom_rules:
            pattern = str(rule.get("pattern", "")).strip().lower()
            if pattern and pattern in haystack:
                cat = rule.get("category") or "Other"
                display = rule.get("display_name") or clean_merchant
                return cat, display

    # 2. Credit defaults for income/refunds unless obviously a specific non-income reversal
    if direction == "credit":
        if any(k in haystack for k in ("salary", "payroll", "sal cr", "stipend", "dividend", "interest", "int.pd", "bonus", "freelance", "payout")):
            return "Income / Salary", clean_merchant
        if any(k in haystack for k in ("refund", "cashback", "reversal", "reimbursement")):
            return "Income / Salary", clean_merchant
        if any(k in haystack for k in ("transfer", "from ", "neft", "imps", "upi")):
            # P2P credit vs refund
            for cat, _, keywords in CATEGORY_RULES:
                if cat in ("Income / Salary", "Investments / SIP"):
                    if any(k in haystack for k in keywords):
                        return cat, clean_merchant
            return "Transfers & P2P", clean_merchant

    # 3. Built-in rule matching
    for category, _, keywords in CATEGORY_RULES:
        for kw in keywords:
            if len(kw) <= 4 and kw.strip() == kw:
                if re.search(rf"\b{re.escape(kw)}\b", haystack):
                    return category, clean_merchant
            elif kw in haystack:
                return category, clean_merchant

    # 4. Credit fallback
    if direction == "credit":
        return "Income / Salary", clean_merchant

    return "Other", clean_merchant
