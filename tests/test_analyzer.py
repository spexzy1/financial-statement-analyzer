"""Run with: python -m pytest"""
import copy
import json
import random
import sys
from pathlib import Path

import openpyxl
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "validation")]

import llm
from analyzer import offline
from analyzer.checks import analyze, compute_ratios, same_digits_swapped
from analyzer.parser import load, to_number, to_year
from analyzer.report import write_excel
from analyzer.taxonomy import match_label
from inject_errors import DISGUISED_TYPES, plant_disguised, plant_slip

PRACTICE, CASES, SEC = ROOT / "data" / "practice", ROOT / "data" / "cases", ROOT / "data" / "sec"
CLEAN = PRACTICE / "maple_ridge_clean.xlsx"
UA = CASES / "Under_Armour_FY2014-2016.xlsx"


# ---- reading cells and headers
@pytest.mark.parametrize("cell, expected", [("(1,234)", -1234), ("$ 5,000", 5000), ("—", 0), ("-", 0), ("1,234-", -1234), ("", None), ("n/a", None), (7, 7)])
def test_to_number(cell, expected):
    assert to_number(cell) == expected


@pytest.mark.parametrize("cell, expected", [("FY2024", 2024), ("FY24", 2024), ("Dec. 31, 2016", 2016), (2023, 2023), ("Note", None), (12345, None)])
def test_to_year(cell, expected):
    assert to_year(cell) == expected


# ---- labels
@pytest.mark.parametrize("statement, label, key", [
    ("BS", "Trade debtors", "receivables"), ("BS", "Accounts receivable, net of allowance", "receivables"), ("BS", "Total current liabilities", "total_current_liabilities"),
    ("BS", "Total liabilities and stockholders' equity", "total_liabilities_and_equity"), ("BS", "Total equity and liabilities", "total_liabilities_and_equity"),
    ("IS", "Turnover", "revenue"), ("IS", "Income before income taxes", "pretax_income"), ("CF", "Purchases of property and equipment", "capex")])
def test_labels(statement, label, key):
    assert match_label(statement, label) == key


def test_same_label_in_two_sections_is_split_by_position():
    st = load(UA)
    tax = [l.key for l in st.lines if l.statement == "BS" and l.label == "Deferred income taxes"]
    assert tax == ["other_current_assets", "other_noncurrent_assets"]


def test_cash_flow_receivables_are_not_the_balance():
    st = load(UA)
    assert next(l for l in st.lines if l.statement == "CF" and l.label == "Accounts receivable").key == "other_operating_cf"


# ---- three layouts of the same company must give the same numbers
def test_units_layouts_and_signs_agree():
    a, b = load(CLEAN).table, load(PRACTICE / "maple_ridge_units.csv").table * 1000
    assert list(a.columns) == [2022, 2023, 2024]
    assert ((a - b.reindex(a.index)).abs() < 1).all().all()


# ---- integrity
@pytest.mark.parametrize("path", sorted(SEC.glob("*.xlsx")) + sorted(CASES.glob("*.xlsx")) + [CLEAN], ids=lambda p: p.stem)
def test_filed_statements_add_up(path):
    allowed = 1 if path.stem == "MRVL" else 0          # Marvell changed its rounding between two filings
    assert analyze(load(path))["checks_failed"] == allowed


def test_three_planted_mistakes_are_named():
    text = " ".join(d["message"] for d in analyze(load(PRACTICE / "maple_ridge_errors.xlsx"))["diagnosis"])
    assert "'Stocks' 2023" in text and "19,900 (two digits swapped)" in text
    assert "'Administrative expenses' 2024" in text and "wrong sign" in text
    assert "Total current liabilities 2022" in text and "24,500" in text


def test_digit_swap():
    assert same_digits_swapped(5931, 5391) and not same_digits_swapped(5391, 5392) and not same_digits_swapped(5391, 9315)


def test_small_error_in_a_huge_balance_sheet_is_caught():
    st = load(SEC / "AAPL.xlsx")                       # 500 is 0.14% of Apple's assets: a 0.5% tolerance misses it
    st.table.loc["total_assets", 2024] += 500
    r = analyze(st)
    assert any(f["type"] == "balance_mismatch" for f in r["flags"])
    assert r["diagnosis"][0]["item"] == "total_assets" and abs(r["diagnosis"][0]["suggested"] - 364980) < 1


def test_disguised_entries_still_add_up():
    st = load(SEC / "TSLA.xlsx")
    for kind in DISGUISED_TYPES:
        out = plant_disguised(st, kind, 0.05)
        if out:
            assert analyze(out[0])["checks_failed"] == 0, kind


# ---- trends and ratios
def test_under_armour_receivables_flagged_in_both_years():
    flags = analyze(load(UA))["flags"]
    assert {f["year"] for f in flags if f["type"] == "divergence" and f["items"][0] == "receivables"} == {2015, 2016}
    assert flags[0]["type"] == "weak_cash_conversion" and flags[0]["year"] == 2015


def test_ratios_by_hand():
    r = compute_ratios(load(UA).table)
    assert r.at["current_ratio", 2016] == pytest.approx(1965153 / 685816)
    assert r.at["days_sales_outstanding", 2016] == pytest.approx(622685 / 4825335 * 365)


# ---- the AI layer
def test_reply_with_invented_number_is_reported():
    st = load(UA); payload = llm.build_payload(st, analyze(st))
    good = json.loads((ROOT / "sample_output" / "under_armour_claude_reply.json").read_text())
    assert llm.check_reply(copy.deepcopy(good), payload)["warnings"] == []
    bad = copy.deepcopy(good); bad["overall_assessment"] += " Fair value is 987,654."
    assert "987654" in llm.check_reply(bad, payload)["warnings"][0]


def test_reply_with_missing_part_is_refused():
    st = load(UA)
    with pytest.raises(ValueError):
        llm.check_reply({"flags": []}, llm.build_payload(st, analyze(st)))


# ---- the report
def test_excel_report_has_formulas_and_a_real_pivot(tmp_path):
    st = load(UA); r = analyze(st)
    write_excel(tmp_path / "r.xlsx", st, r, offline.interpret(st, r))
    wb = openpyxl.load_workbook(tmp_path / "r.xlsx")
    pivot = wb["Flag pivot"]._pivots[0]
    assert pivot.cache.cacheSource.worksheetSource.sheet == "Flags"
    assert len(pivot.cache.records.r) == len(r["flags"])
    assert str(wb["Ratios"]["B5"].value).startswith("=IF(")


def test_edgar_builder_with_a_fake_download(monkeypatch, tmp_path):
    """The SEC download is replaced by a tiny made-up company, so the test needs no internet."""
    import fetch_edgar as fe
    ends, gaap = ["2022-12-31", "2023-12-31", "2024-12-31"], {}
    values = {"AssetsCurrent": 50, "Assets": 100, "LiabilitiesCurrent": 20, "Liabilities": 60, "StockholdersEquity": 40, "RetainedEarningsAccumulatedDeficit": 30,
              "LiabilitiesAndStockholdersEquity": 100, "CashAndCashEquivalentsAtCarryingValue": 10, "Revenues": 200, "CostOfRevenue": 120, "OperatingIncomeLoss": 30, "NetIncomeLoss": 20,
              "IncomeTaxExpenseBenefit": 5, "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": 25, "NetCashProvidedByUsedInOperatingActivities": 25,
              "NetCashProvidedByUsedInInvestingActivities": -15, "NetCashProvidedByUsedInFinancingActivities": -10,
              "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsPeriodIncreaseDecreaseIncludingExchangeRateEffect": 0}
    for tag, v in values.items():
        flow = "Income" in tag or "NetCash" in tag or "Period" in tag or tag in ("Revenues", "CostOfRevenue")
        gaap[tag] = {"label": tag, "units": {"USD": [dict(form="10-K", accn=e, end=x, val=v * 1e6, filed=f"{int(e[:4]) + 1}-02-01", **({"start": x[:4] + "-01-01"} if flow else {}))
                                                     for i, e in enumerate(ends) for x in ends[max(0, i - 1):i + 1]]}}
    labels = {"AssetsCurrent": "Assets, Current", "LiabilitiesCurrent": "Liabilities, Current", "LiabilitiesAndStockholdersEquity": "Liabilities and Equity", "StockholdersEquity": "Stockholders' Equity Attributable to Parent",
              "RetainedEarningsAccumulatedDeficit": "Retained Earnings", "CashAndCashEquivalentsAtCarryingValue": "Cash", "CostOfRevenue": "Cost of Revenue", "OperatingIncomeLoss": "Operating Income (Loss)",
              "NetIncomeLoss": "Net Income (Loss) Attributable to Parent", "IncomeTaxExpenseBenefit": "Income Tax Expense (Benefit)"}
    for t, l in labels.items():
        gaap[t]["label"] = l
    gaap["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"]["label"] = "Income (Loss) before Income Taxes"
    for a in ("Operating", "Investing", "Financing"):
        gaap[f"NetCashProvidedByUsedIn{a}Activities"]["label"] = f"Net Cash Provided by (Used in) {a} Activities"
    gaap["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsPeriodIncreaseDecreaseIncludingExchangeRateEffect"]["label"] = "Cash, Period Increase (Decrease)"

    class Reply:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data
    seen = []

    def get(url, headers, timeout):
        seen.append((url, headers["User-Agent"]))
        return Reply({"0": {"cik_str": 42, "ticker": "FAKE"}} if "tickers" in url else {"entityName": "Fake Co", "facts": {"us-gaap": gaap}})
    monkeypatch.setattr("requests.get", get)
    fe.save_company(fe.download("fake", "me@example.com"), tmp_path / "f.xlsx")
    assert "CIK0000000042" in seen[1][0] and "me@example.com" in seen[1][1]
    st = load(tmp_path / "f.xlsx")
    assert st.years == [2022, 2023, 2024] and analyze(st)["checks_failed"] == 0
