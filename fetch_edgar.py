"""
Download real annual statements from SEC EDGAR and save them as Excel.

    python fetch_edgar.py AAPL --email you@example.com

Each year is taken from that year's own 10-K, so later restatements do not mix in.
The SEC asks for a contact email in every request and allows up to 10 requests per second.
"""
import argparse
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

import xlsxwriter

# (standard name, tags to try in order, sign when printed, required for the file to be useful)
BALANCE = [
    ("cash", ["CashAndCashEquivalentsAtCarryingValue"]),
    ("st_investments", ["MarketableSecuritiesCurrent", "ShortTermInvestments"]),
    ("receivables", ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"]),
    ("inventories", ["InventoryNet"]),
    ("total_current_assets", ["AssetsCurrent"]),
    ("ppe", ["PropertyPlantAndEquipmentNet"]),
    ("goodwill", ["Goodwill"]),
    ("intangibles", ["IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet"]),
    ("total_noncurrent_assets", ["AssetsNoncurrent"]),
    ("total_assets", ["Assets"]),
    ("payables", ["AccountsPayableCurrent"]),
    ("short_term_debt", ["DebtCurrent", "LongTermDebtCurrent"]),
    ("total_current_liabilities", ["LiabilitiesCurrent"]),
    ("long_term_debt", ["LongTermDebtNoncurrent"]),
    ("total_liabilities", ["Liabilities"]),
    ("mezzanine", ["TemporaryEquityCarryingAmountIncludingPortionAttributableToNoncontrollingInterests",
                   "RedeemableNoncontrollingInterestEquityCarryingAmount", "TemporaryEquityCarryingAmountAttributableToParent",
                   "RedeemableNoncontrollingInterestEquityFairValue"]),
    ("retained_earnings", ["RetainedEarningsAccumulatedDeficit"]),
    ("noncontrolling", ["MinorityInterest"]),
    ("total_equity", ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "StockholdersEquity"]),
    ("total_liabilities_and_equity", ["LiabilitiesAndStockholdersEquity"]),
]
INCOME = [
    ("revenue", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"]),
    ("cogs", ["CostOfRevenue", "CostOfGoodsAndServicesSold"]),
    ("gross_profit", ["GrossProfit"]),
    ("operating_income", ["OperatingIncomeLoss"]),
    ("pretax_income", [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"]),
    ("tax", ["IncomeTaxExpenseBenefit"]),
    ("net_income", ["ProfitLoss", "NetIncomeLoss"]),
]
CASHFLOW = [
    ("depreciation", ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization"]),
    ("op_cash_flow", ["NetCashProvidedByUsedInOperatingActivities"]),
    ("capex", ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"]),
    ("investing_cash_flow", ["NetCashProvidedByUsedInInvestingActivities"]),
    ("dividends", ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"]),
    ("buybacks", ["PaymentsForRepurchaseOfCommonStock"]),
    ("financing_cash_flow", ["NetCashProvidedByUsedInFinancingActivities"]),
    ("net_change_cash", ["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsPeriodIncreaseDecreaseIncludingExchangeRateEffect"]),
    ("closing_cash", ["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
                      "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsIncludingDisposalGroupAndDiscontinuedOperations",
                      "CashAndCashEquivalentsAtCarryingValue"]),
]
PER_YEAR = {"total_equity", "closing_cash", "mezzanine"}   # take the first tag available in each year
OUTFLOWS = {"capex", "dividends", "buybacks"}          # the SEC stores these as positive payments


def download(ticker, email):
    import requests
    headers = {"User-Agent": f"Student project {email}"}
    companies = requests.get("https://www.sec.gov/files/company_tickers.json", headers=headers, timeout=30)
    companies.raise_for_status()
    cik = next((str(c["cik_str"]).zfill(10) for c in companies.json().values() if c["ticker"] == ticker.upper()), None)
    if cik is None:
        raise SystemExit(f"Ticker {ticker} was not found on EDGAR.")
    facts = requests.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", headers=headers, timeout=60)
    facts.raise_for_status()
    return facts.json()


class Facts:
    """Looks up one number: a tag, for one fiscal year, from that year's own 10-K."""

    def __init__(self, facts, years):
        self.gaap = facts["facts"]["us-gaap"]
        latest = defaultdict(str)
        filed = {}
        for x in self.rows("Assets"):
            if x["form"] == "10-K":
                latest[x["accn"]] = max(latest[x["accn"]], x["end"])
                filed[x["accn"]] = x["filed"]
        first = {}
        for accn, end in latest.items():               # the first 10-K filed for each year end
            if end not in first or filed[accn] < filed[first[end]]:
                first[end] = accn
        self.ends = sorted(first)[-years:]
        self.accn = first
        everything = sorted(first)
        self.previous = {e: everything[i - 1] if i else None for i, e in enumerate(everything)}

    def rows(self, tag):
        return self.gaap.get(tag, {}).get("units", {}).get("USD", [])

    def label(self, tag):
        return self.gaap[tag].get("label") or tag

    def value(self, tag, end, accn=None):
        accn = accn or self.accn[end]
        for x in self.rows(tag):
            if x["accn"] == accn and x["end"] == end:
                days = (date.fromisoformat(end) - date.fromisoformat(x["start"])).days if "start" in x else 365
                if 340 < days < 385:
                    return x["val"]
        return None

    def series(self, key, tags):
        """Use the first tag reported in every year. Returns (label, tag, {year end: value})."""
        for tag in tags if key not in PER_YEAR else tags[:1]:
            vals = {e: self.value(tag, e) for e in self.ends}
            if all(v is not None for v in vals.values()):
                return self.label(tag), tag, vals
        # A company may switch tags between years: allow a mix as long as every year is covered
        mixed = {e: next((self.value(t, e) for t in tags if self.value(t, e) is not None), None) for e in self.ends}
        if key == "mezzanine" and any(mixed.values()):  # often exists in only some years; zero in the others
            mixed = {e: v or 0 for e, v in mixed.items()}
        if all(v is not None for v in mixed.values()):
            used = [t for t in tags if any(self.value(t, e) is not None for e in self.ends)]
            return self.label(used[0]), "/".join(used), mixed
        return None


def build_statements(facts, years=5):
    """
    Return the three statements as printable rows: {statement: [(label, {year end: value}, source)]}.

    EDGAR gives the main lines. The small lines in each section are grouped into one
    "All other ..." row, worked out as the section total minus the lines shown. The Source
    sheet marks those rows, because they add up by construction and are not a test of the filing.
    """
    f = Facts(facts, years)
    ends = f.ends
    got = {}
    for group in (BALANCE, INCOME, CASHFLOW):
        for key, tags in group:
            found = f.series(key, tags)
            if found:
                label, tag, vals = found
                sign = -1 if key in OUTFLOWS else 1
                got[key] = (label, {e: sign * v for e, v in vals.items()}, tag)
    needed = {"total_current_assets", "total_assets", "total_current_liabilities", "total_equity",
              "total_liabilities_and_equity", "revenue", "net_income", "pretax_income", "tax", "op_cash_flow",
              "investing_cash_flow", "financing_cash_flow", "net_change_cash", "closing_cash"}
    if needed - set(got):
        raise ValueError("missing lines: " + ", ".join(sorted(needed - set(got))))

    def v(key, e):
        return got[key][1][e] if key in got else 0

    def rest(label, total, parts, only_if=True):
        vals = {e: total(e) - sum(v(p, e) for p in parts) for e in ends}
        return (label, vals, "derived: total minus the lines shown")

    row = lambda key: got.get(key)
    bs = [row("cash"), row("st_investments"), row("receivables"), row("inventories"),
          rest("All other current assets", lambda e: v("total_current_assets", e), ["cash", "st_investments", "receivables", "inventories"]),
          row("total_current_assets"), row("ppe"), row("goodwill"), row("intangibles"),
          rest("All other non-current assets", lambda e: v("total_assets", e) - v("total_current_assets", e), ["ppe", "goodwill", "intangibles"]),
          row("total_noncurrent_assets"), row("total_assets"),
          row("payables"), row("short_term_debt"),
          rest("All other current liabilities", lambda e: v("total_current_liabilities", e), ["payables", "short_term_debt"]),
          row("total_current_liabilities"), row("long_term_debt")]
    if "total_liabilities" in got:
        non_current = lambda e: v("total_liabilities", e) - v("total_current_liabilities", e)
    else:
        non_current = lambda e: (v("total_liabilities_and_equity", e) - v("total_equity", e)
                                 - v("mezzanine", e) - v("total_current_liabilities", e))
    bs += [rest("All other non-current liabilities", non_current, ["long_term_debt"]), row("total_liabilities"),
           row("mezzanine"), row("retained_earnings"),
           rest("All other equity", lambda e: v("total_equity", e), ["retained_earnings", "noncontrolling"]),
           row("noncontrolling"), row("total_equity"), row("total_liabilities_and_equity")]

    gross = lambda e: v("gross_profit", e) if "gross_profit" in got else v("revenue", e) - v("cogs", e)
    inc = [row("revenue"), row("cogs"), row("gross_profit")]
    if "operating_income" in got:
        inc += [("All other operating expenses", {e: gross(e) - v("operating_income", e) for e in ends}, "derived: total minus the lines shown"),
                row("operating_income"),
                rest("All other non-operating items", lambda e: v("pretax_income", e), ["operating_income"])]
    else:
        inc += [("All other operating expenses", {e: gross(e) - v("pretax_income", e) for e in ends}, "derived: total minus the lines shown")]
    inc += [row("pretax_income"), row("tax"),
            ("All other after-tax items", {e: v("net_income", e) - v("pretax_income", e) + v("tax", e) for e in ends}, "derived: total minus the lines shown"),
            row("net_income")]

    closing_tag = got["closing_cash"][2].split("/")
    opening = {}
    for e in ends:
        prior = f.previous[e]
        opening[e] = next((x for x in (f.value(t, prior, f.accn[e]) for t in closing_tag if prior) if x is not None), None)
        if opening[e] is None:                         # first 10-K on file: no comparative column
            opening[e] = v("closing_cash", e) - v("net_change_cash", e)
    cf = [("Net Income (Loss)", got["net_income"][1], "same line as the income statement"),
          row("depreciation"), rest("All other operating items", lambda e: v("op_cash_flow", e), ["net_income", "depreciation"]),
          row("op_cash_flow"), row("capex"),
          rest("All other investing items", lambda e: v("investing_cash_flow", e), ["capex"]), row("investing_cash_flow"),
          row("dividends"), row("buybacks"),
          rest("All other financing items", lambda e: v("financing_cash_flow", e), ["dividends", "buybacks"]),
          row("financing_cash_flow"),
          rest("Effect of Exchange Rate on Cash", lambda e: v("net_change_cash", e),
               ["op_cash_flow", "investing_cash_flow", "financing_cash_flow"]),
          row("net_change_cash"),
          ("Cash, Beginning of Period", opening, "prior-year closing balance, as shown in the same 10-K"),
          ("Cash, End of Period", got["closing_cash"][1], got["closing_cash"][2])]

    result = {}
    for name, rows in (("Balance Sheet", bs), ("Income Statement", inc), ("Cash Flow", cf)):
        rows = [r for r in rows if r]
        # Leave out "All other" rows that are zero in every year
        result[name] = [r for r in rows if any(r[1].values()) or not r[2].startswith("derived")]
    return result, ends, f


def write_statement_file(path, company, statements, columns, unit, sources=None, note=None):
    """Write three plain sheets, newest year first, the way a 10-K prints them."""
    word = {1e3: "thousands", 1e6: "millions"}[unit]
    book = xlsxwriter.Workbook(str(path))
    font = {"font_name": "Arial", "font_size": 10}
    bold, text = book.add_format({**font, "bold": True}), book.add_format(font)
    num = book.add_format({**font, "num_format": "#,##0;(#,##0);-"})
    head = book.add_format({**font, "bold": True, "bottom": 1, "align": "right"})
    order = list(reversed(columns))
    for name, rows in statements.items():
        ws = book.add_worksheet(name)
        ws.set_column(0, 0, 62); ws.set_column(1, len(order), 14)
        ws.write(0, 0, company, bold); ws.write(1, 0, name, bold); ws.write(2, 0, f"(USD in {word})", text)
        for c, col in enumerate(order, 1):
            ws.write(3, c, str(col), head)
        for r, (label, vals, *_) in enumerate(rows, 4):
            ws.write(r, 0, label, bold if "total" in label.lower() else text)
            for c, col in enumerate(order, 1):
                ws.write_number(r, c, vals[col] / unit, num)
        ws.freeze_panes(4, 1)
    if sources:
        ws = book.add_worksheet("Source")
        ws.set_column(0, 0, 62); ws.set_column(1, 1, 90)
        for r, (a, b) in enumerate(sources):
            ws.write(r, 0, a, bold if r == 0 else text); ws.write(r, 1, b, bold if r == 0 else text)
    book.close()


def save_company(facts, path, years=5):
    statements, ends, f = build_statements(facts, years)
    values = [x for rows in statements.values() for _, vals, _ in rows for x in vals.values()]
    unit = 1e6 if all(x % 1e6 == 0 for x in values) else 1e3
    sources = [("Line", "SEC XBRL tag (us-gaap), or how the row was worked out")]
    sources += [(label, tag) for rows in statements.values() for label, _, tag in rows]
    sources += [("", ""), ("Fiscal year end", "SEC accession number of the 10-K used")]
    sources += [(e, f.accn[e]) for e in reversed(ends)]
    # Fiscal years are named by the calendar year they end in; early-January year ends belong to the year before
    label = {e: int(e[:4]) - (1 if e[5:7] == "01" and int(e[8:]) <= 7 else 0) for e in ends}
    if len(set(label.values())) < len(ends):
        raise ValueError(f"two year ends fall in the same year: {ends}")
    renamed = {n: [(l, {label[e]: x for e, x in vals.items()}, t) for l, vals, t in rows] for n, rows in statements.items()}
    write_statement_file(path, facts["entityName"], renamed, [label[e] for e in ends], unit, sources)
    return ends


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Download annual statements from SEC EDGAR.")
    ap.add_argument("ticker")
    ap.add_argument("--email", required=True, help="your email, which the SEC requires in each request")
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--out", help="output file (default: data/<ticker>.xlsx)")
    a = ap.parse_args()
    out = Path(a.out or f"data/{a.ticker.upper()}.xlsx")
    out.parent.mkdir(parents=True, exist_ok=True)
    print("Fiscal year ends:", ", ".join(save_company(download(a.ticker, a.email), out, a.years)))
    print("Saved", out)
