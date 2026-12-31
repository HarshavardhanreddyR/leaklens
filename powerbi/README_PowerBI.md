# Building the LeakLens Dashboard in Power BI Desktop

This export pack contains **100% PII-sanitized** Star Schema tables (no card numbers, UTRs, phone numbers, or UPI handles).

## 1. Load the Data
1. Open **Power BI Desktop** -> **Get Data** -> **Excel Workbook**.
2. Select `LeakLens_PowerBI_StarSchema_YYYY-MM-DD.xlsx`.
3. Check all 6 tables:
   - `Transactions_Fact`
   - `Merchants_Dim`
   - `Date_Dim`
   - `Monthly_Summary`
   - `Leak_Findings`
   - `Category_Benchmarks`
4. Click **Load** (or **Transform Data** to verify `Date` columns have Date data type).

## 2. Create Star-Schema Relationships (Model View)
- `Date_Dim[Date]` **(1)** -> `Transactions_Fact[Date]` **(*)**
- `Merchants_Dim[Merchant]` **(1)** -> `Transactions_Fact[Merchant]` **(*)**

## 3. Add DAX Measures
1. On the Home ribbon click **Enter Data** -> name the table `_Measures` -> **Load**.
2. Copy measures from `dax_measures.dax` into **New Measure** formulas.
3. Format `%` measures as Percentage and monetary measures as Currency (e.g., `₹`, `$`, `€`, `£`).

## 4. Suggested 3-Page Portfolio Report
- **Page 1: Executive Cashflow** — KPI cards (`Total Income`, `Total Living Spend`, `Savings Rate %`, `Net Cashflow`), Monthly clustered bar + line chart, Category donut.
- **Page 2: Silent Leak Audit** — KPI cards (`Annualized Leak Impact`, `Total Bank Fees`, `Active Leak Count`), matrix of `Leak_Findings` sorted by `AnnualImpact`, bar chart of `LeakType` impact.
- **Page 3: Behavioral Patterns** — `Weekend Spend Multiplier` gauge, Day-of-Week spending column chart, Top 10 Merchants horizontal bar chart, Category slicer.
