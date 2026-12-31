"""Generate realistic 6-month Indian Bank/UPI CSV, messy Credit Card XLSX, and PWA app icons."""
from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

import openpyxl
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "sample_data"
ICON_DIR = ROOT / "static" / "icons"


def _utr(rng: random.Random) -> str:
    return "".join(str(rng.randint(0, 9)) for _ in range(12))


def generate_hdfc_upi_csv() -> Path:
    """Create 6 months (Jul 2026 - Dec 2026) of realistic messy HDFC/UPI bank transactions."""
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    out = SAMPLE_DIR / "hdfc_upi_6months.csv"
    rng = random.Random(42)

    rows: list[tuple[date, str, str, str, str, str]] = []
    # (txn_date, narration, ref, withdrawal, deposit, balance_placeholder)

    months = [(2026, 7), (2026, 8), (2026, 9), (2026, 10), (2026, 11), (2026, 12)]

    for m_idx, (yr, mo) in enumerate(months):
        last_day = 24 if (yr == 2026 and mo == 12) else (30 if mo in (9, 11) else 31)

        # Salary credit on 1st
        rows.append((date(yr, mo, 1), "NEFT/ACME TECH PVT LTD/SAL CR JULY-DEC/SBIN0004123", _utr(rng), "", "85000.00", ""))
        # Quarterly/occasional bank interest
        if mo in (9, 12):
            rows.append((date(yr, mo, 15), "INT.PD:SB INTEREST CREDIT 0019283746", _utr(rng), "", "642.50", ""))

        # Rent on 2nd
        rows.append((date(yr, mo, 2), f"UPI/DR/{_utr(rng)}/NOBROKER RENT PAY/HDFC/nobroker@ybl/FLAT402", _utr(rng), "18500.00", "", ""))

        # SIPs on 5th & 10th (Investments - not leaks!)
        rows.append((date(yr, mo, 5), f"ACH D- ZERODHA BROKING LTD SIP {_utr(rng)}", _utr(rng), "10000.00", "", ""))
        rows.append((date(yr, mo, 10), f"UPI/DR/{_utr(rng)}/GROWW MUTUAL FUND/ICIC/groww@okicici/SIP", _utr(rng), "5000.00", "", ""))

        # Utilities
        rows.append((date(yr, mo, 6), f"BIL/INFT/{_utr(rng)}/BESCOM ELECTRICITY BLR", _utr(rng), str(round(rng.uniform(1350, 1780), 2)), "", ""))
        rows.append((date(yr, mo, 8), f"UPI/DR/{_utr(rng)}/AIRTEL BROADBAND/UTIB/airtel@axisbank/BILL", _utr(rng), "942.82", "", ""))
        rows.append((date(yr, mo, 14), f"UPI/DR/{_utr(rng)}/JIO PREPAID RECHARGE/SBIN/jio@oksbi/9876543210", _utr(rng), "349.00", "", ""))

        # --- INTENTIONAL SUBSCRIPTIONS & PRICE HIKES ---
        # 1. Netflix silent price hike in Oct (499 -> 649!)
        nf_amt = "499.00" if m_idx < 3 else "649.00"
        rows.append((date(yr, mo, 4), f"POS 4111XXXXXX1234 NETFLIX.COM MUMBAI IND REF {_utr(rng)}", _utr(rng), nf_amt, "", ""))
        # 2. Spotify constant monthly
        rows.append((date(yr, mo, 12), f"UPI/DR/{_utr(rng)}/SPOTIFY INDIA/HDFC/spotify@okhdfcbank/AUTO", _utr(rng), "119.00", "", ""))
        # 3. Google One storage hike in Nov (130 -> 210!)
        g1_amt = "130.00" if m_idx < 4 else "210.00"
        rows.append((date(yr, mo, 16), f"POS 4111XXXXXX1234 GOOGLE ONE STORAGE IN", _utr(rng), g1_amt, "", ""))
        # 4. Forgotten Gym / Cult.fit subscription
        rows.append((date(yr, mo, 3), f"ACH D- CUREFIT HEALTHCARE PVT LTD CULT.FIT", _utr(rng), "1499.00", "", ""))
        # 5. OpenAI / ChatGPT subscription
        rows.append((date(yr, mo, 19), f"POS 4111XXXXXX1234 OPENAI *CHATGPT SUBSCR", _utr(rng), "1680.00", "", ""))
        # 6. Forgotten Adobe cloud (still charging!)
        rows.append((date(yr, mo, 21), f"POS 4111XXXXXX1234 ADOBE CREATIVE CLOUD IN", _utr(rng), "1675.00", "", ""))

        # --- INTENTIONAL BANK FEES ---
        rows.append((date(yr, mo, 20), f"SMS ALERT CHARGES QTR/MO {_utr(rng)}", _utr(rng), "29.50", "", ""))
        rows.append((date(yr, mo, 20), f"CGST/SGST ON SMS ALERT CHARGES", _utr(rng), "5.31", "", ""))
        if mo in (8, 10, 11):
            rows.append((date(yr, mo, 22), f"IMPS CHARGES TXN REF {_utr(rng)}", _utr(rng), "11.80", "", ""))
        if mo == 9:
            rows.append((date(yr, mo, 24), "MINIMUM BALANCE PENALTY AMB CHARGE AUG26", _utr(rng), "590.00", "", ""))
            rows.append((date(yr, mo, 24), "DEBIT CARD ANNUAL FEE RENEWAL 4111XXXXXX1234", _utr(rng), "590.00", "", ""))
        if mo == 11:
            rows.append((date(yr, mo, 18), "ATM EXCESS USAGE FEE BEYOND FREE LIMIT", _utr(rng), "23.60", "", ""))

        # --- INTENTIONAL MICRO-LEAKS (small frequent tea/coffee/snacks) ---
        for _ in range(rng.randint(10, 14)):
            day = rng.randint(1, last_day)
            rows.append((date(yr, mo, day), f"UPI/DR/{_utr(rng)}/CHAI POINT BLR/HDFC/chaipoint@okhdfcbank/9123456789", _utr(rng), f"{rng.choice([65, 85, 95, 110, 125, 140]):.2f}", "", ""))

        for _ in range(rng.randint(7, 10)):
            day = rng.randint(1, last_day)
            rows.append((date(yr, mo, day), f"UPI/DR/{_utr(rng)}/THIRD WAVE COFFEE/ICIC/twc@okicici/PAY", _utr(rng), f"{rng.choice([145, 165, 180, 195]):.2f}", "", ""))

        # --- FOOD DELIVERY (with INTENTIONAL CATEGORY CREEP in Nov & Dec + Weekend Surge!) ---
        food_orders = 7 if m_idx < 4 else 13
        for _ in range(food_orders):
            # Bias heavily toward weekends for weekend multiplier!
            day = rng.randint(1, last_day)
            dt = date(yr, mo, day)
            if rng.random() < 0.65 and dt.weekday() < 5:
                shift = 5 - dt.weekday()
                if day + shift <= last_day:
                    dt = date(yr, mo, day + shift)
            brand = rng.choice([("SWIGGY BANGALORE", "swiggy@axisbank"), ("ZOMATO ONLINE ORDER", "zomato@hdfcbank")])
            base = (320, 620) if m_idx < 4 else (520, 1050)
            if dt.weekday() >= 5:
                base = (base[0] + 180, base[1] + 350)
            rows.append((dt, f"UPI/DR/{_utr(rng)}/{brand[0]}/UTIB/{brand[1]}/PAY", _utr(rng), f"{rng.uniform(*base):.2f}", "", ""))

        # Groceries / Quick commerce
        for _ in range(rng.randint(6, 9)):
            day = rng.randint(1, last_day)
            brand = rng.choice([("BLINKIT COMMERCE", "blinkit@okicici"), ("ZEPTO GROCERIES", "zepto@ybl"), ("DMART RETAIL BLR", "dmart@okaxis")])
            rows.append((date(yr, mo, day), f"UPI/DR/{_utr(rng)}/{brand[0]}/ICIC/{brand[1]}/ORDER", _utr(rng), f"{rng.uniform(280, 1450):.2f}", "", ""))

        # Transport & Fuel
        for _ in range(rng.randint(6, 9)):
            day = rng.randint(1, last_day)
            brand = rng.choice([("UBER INDIA SYSTEMS", "uber@axisbank"), ("RAPIDO BIKE TAXI", "rapido@ybl"), ("HPCL FUEL STATION", "hpcl@okhdfcbank")])
            amt = rng.uniform(950, 1600) if "HPCL" in brand[0] else rng.uniform(110, 420)
            rows.append((date(yr, mo, day), f"UPI/DR/{_utr(rng)}/{brand[0]}/AXIS/{brand[1]}/TXN", _utr(rng), f"{amt:.2f}", "", ""))

        # Weekend Shopping & Entertainment
        for _ in range(rng.randint(2, 4)):
            day = rng.randint(1, last_day)
            dt = date(yr, mo, day)
            if dt.weekday() < 5 and day + (6 - dt.weekday()) <= last_day:
                dt = date(yr, mo, day + (6 - dt.weekday()))
            brand = rng.choice([("AMAZON PAY INDIA", "amazon@apl"), ("MYNTRA DESIGNS", "myntra@okaxis"), ("BOOKMYSHOW TICKETS", "bms@icici"), ("PVR CINEMAS BLR", "pvr@ybl")])
            rows.append((dt, f"UPI/DR/{_utr(rng)}/{brand[0]}/HDFC/{brand[1]}/PAY", _utr(rng), f"{rng.uniform(650, 2900):.2f}", "", ""))

        # Healthcare
        if mo in (8, 10, 12):
            rows.append((date(yr, mo, 13), f"UPI/DR/{_utr(rng)}/APOLLO PHARMACY/HDFC/apollo@okhdfcbank/MED", _utr(rng), f"{rng.uniform(350, 890):.2f}", "", ""))

        # Random friend P2P transfer (should NOT show up as leak!)
        rows.append((date(yr, mo, 17), f"UPI/DR/{_utr(rng)}/SELF TRANSFER SAVING/SBIN/self@oksbi/TRANSFER", _utr(rng), "3000.00", "", ""))

    # --- INTENTIONAL DUPLICATE DEBIT CHARGES ---
    rows.append((date(2026, 11, 14), f"UPI/DR/{_utr(rng)}/SWIGGY BANGALORE/UTIB/swiggy@axisbank/RETRY", _utr(rng), "748.00", "", ""))
    rows.append((date(2026, 11, 14), f"UPI/DR/{_utr(rng)}/SWIGGY BANGALORE/UTIB/swiggy@axisbank/PAY", _utr(rng), "748.00", "", ""))
    rows.append((date(2026, 12, 9), f"POS 4111XXXXXX1234 BOOKMYSHOW TICKETS MUMBAI", _utr(rng), "1120.00", "", ""))
    rows.append((date(2026, 12, 10), f"POS 4111XXXXXX1234 BOOKMYSHOW TICKETS MUMBAI", _utr(rng), "1120.00", "", ""))

    # --- INTENTIONAL STATISTICAL OUTLIER ANOMALY ---
    rows.append((date(2026, 10, 27), f"POS 4111XXXXXX1234 CROMA ELECTRONICS BLR", _utr(rng), "18999.00", "", ""))
    rows.append((date(2026, 12, 18), f"UPI/DR/{_utr(rng)}/ZOMATO PARTY ORDER/HDFC/zomato@hdfcbank/PAY", _utr(rng), "6450.00", "", ""))

    rows.sort(key=lambda r: r[0])

    running = 62450.00
    with out.open("w", newline="", encoding="utf-8") as fh:
        # Simulate real HDFC preamble rows before actual CSV header!
        fh.write("HDFC Bank Statement Export - Sample Demo Account\n")
        fh.write("Account Number: XXXX-XXXX-4821, Currency: INR\n")
        fh.write("Statement Period: 01/07/2026 to 24/12/2026\n")
        fh.write("\n")
        writer = csv.writer(fh)
        writer.writerow(["Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"])
        for dt, narr, ref, dr, cr, _ in rows:
            if dr:
                running -= float(dr)
            if cr:
                running += float(cr)
            writer.writerow([dt.strftime("%d/%m/%Y"), narr, ref, dr, cr, f"{running:.2f}"])

    return out


def generate_messy_credit_card_xlsx() -> Path:
    """Create a realistic messy Credit Card .xlsx statement with preamble & single Amount column."""
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    out = SAMPLE_DIR / "credit_card_messy.xlsx"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Statement"
    ws.append(["ICICI Coral Credit Card - Sample Unbilled/Past Statement"])
    ws.append(["Card Holder: Demo User", "Card: 4315 XXXX XXXX 9012"])
    ws.append([])
    ws.append(["Transaction Date", "Details", "Amount", "Dr/Cr"])

    txns = [
        ("2026-10-05", "AMAZON.IN RETAIL SHOPPING 4315XXXXXX9012", "₹ 2,499.00", "Dr"),
        ("2026-10-11", "CONVENIENCE FEE IRCTC TICKET", "₹ 59.00", "Dr"),
        ("2026-10-12", "FOREX MARKUP FEE USD SUBSCRIPTION", "₹ 148.50", "Dr"),
        ("2026-10-18", "INDIGO AIRLINES BOOKING BLR-DEL", "₹ 5,840.00", "Dr"),
        ("2026-10-25", "CASHBACK CREDIT REWARDS", "₹ 350.00", "Cr"),
        ("2026-11-04", "AMAZON.IN RETAIL SHOPPING 4315XXXXXX9012", "₹ 1,899.00", "Dr"),
        ("2026-11-09", "LATE PAYMENT FEE INTEREST CHARGE", "₹ 750.00", "Dr"),
        ("2026-11-22", "SWIGGY INSTAMART BLR", "₹ 685.00", "Dr"),
        ("2026-12-03", "AMAZON PRIME ANNUAL RENEWAL", "₹ 1,499.00", "Dr"),
        ("2026-12-12", "FOREX MARKUP FEE USD SUBSCRIPTION", "₹ 152.00", "Dr"),
        ("2026-12-19", "STARBUCKS COFFEE BLR", "₹ 485.00", "Dr"),
    ]
    for row in txns:
        ws.append(list(row))

    wb.save(out)
    return out


def generate_pwa_icons() -> None:
    """Create crisp minimalist LeakLens app icons (radar/drop shield mark)."""
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    for size, filename, pad in [(192, "icon-192.png", 26), (512, "icon-512.png", 68)]:
        img = Image.new("RGBA", (size, size), (15, 23, 42, 255))
        draw = ImageDraw.Draw(img)

        # Subtle outer rounded badge ring
        r_outer = size - pad
        draw.ellipse([pad, pad, r_outer, r_outer], fill=(16, 185, 129, 32), outline=(16, 185, 129, 210), width=max(4, size // 36))

        # Stylized magnifying lens + water drop accent representing "LeakLens"
        cx, cy = int(size * 0.46), int(size * 0.46)
        lens_r = int(size * 0.21)
        draw.ellipse(
            [cx - lens_r, cy - lens_r, cx + lens_r, cy + lens_r],
            fill=(15, 23, 42, 255),
            outline=(52, 211, 153, 255),
            width=max(6, size // 28),
        )
        # Handle
        hx1, hy1 = cx + int(lens_r * 0.72), cy + int(lens_r * 0.72)
        hx2, hy2 = cx + int(lens_r * 1.48), cy + int(lens_r * 1.48)
        draw.line([(hx1, hy1), (hx2, hy2)], fill=(52, 211, 153, 255), width=max(8, size // 24))

        # Coral leak dot inside lens
        dot_r = int(lens_r * 0.36)
        draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=(244, 63, 94, 255))
        img.save(ICON_DIR / filename)


if __name__ == "__main__":
    p1 = generate_hdfc_upi_csv()
    p2 = generate_messy_credit_card_xlsx()
    generate_pwa_icons()
    print(f"Generated: {p1}")
    print(f"Generated: {p2}")
    print(f"Generated icons in: {ICON_DIR}")
