"""
Step 1: read a messy Excel or CSV statement and turn it into one clean table.

Three things make real files messy, and each has its own section below:
  * layout  - title rows, merged cells, years in any order, (1,234) for negatives
  * units   - one sheet in thousands, another in millions
  * labels  - "Trade receivables" vs "Debtors" vs "Accounts receivable, net"
"""
import csv
import datetime as dt
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl
import pandas as pd

from .taxonomy import ITEMS, clean, match_label

UNITS = {"thousand": 1e3, "million": 1e6, "billion": 1e9}
STATEMENT_TITLES = [
    ("CF", r"cash ?flows?( statement)?$|statements? of (consolidated )?cash ?flows?|cash flow statement"),
    ("BS", r"balance sheets?|(statement of )?financial position"),
    ("IS", r"income statement|statements? of (consolidated )?(income|operations|earnings|profit)|profit (and|or) loss (account|statement)|^p and l$"),
]


@dataclass
class Line:
    """One printed row of the original statement."""
    sheet: str
    row: int
    statement: str
    label: str
    values: dict            # year -> number (None if the cell was blank)
    key: str = None         # standard name
    how: str = ""           # how it was mapped: "label", "position", "claude" or "ignored"


@dataclass
class Statement:
    """The normalized result handed to the checks."""
    name: str
    years: list
    table: pd.DataFrame     # rows = standard names, columns = years (oldest first)
    lines: list
    unit: float             # 1e3 = thousands, 1e6 = millions
    notes: list = field(default_factory=list)
    rounding: float = 1.0   # smallest step the figures are printed in
    switched: set = field(default_factory=set)      # rows whose sign was switched, see fix_expense_signs

    @property
    def unit_name(self):
        return {1: "units", 1e3: "thousands", 1e6: "millions", 1e9: "billions"}.get(self.unit, "units")

    def unmapped(self):
        return [l for l in self.lines if l.how == "position"]


# ---------------------------------------------------------------- cell reading
def to_number(cell):
    """'$ (1,234)' -> -1234.0, a dash -> 0.0, blank or text -> None."""
    if cell is None or isinstance(cell, bool):
        return None
    if isinstance(cell, (int, float)):
        return None if isinstance(cell, float) and math.isnan(cell) else float(cell)
    s = str(cell).strip().replace("\u2212", "-").replace("\u00a0", " ")
    if s in {"-", "–", "—", "$ -", "$-", "$ —"}:
        return 0.0
    negative = s.startswith("(") or s.startswith("$ (") or s.startswith("$(") or s.endswith("-")
    s = re.sub(r"[$€£,\s()]", "", s).rstrip("-")
    try:
        x = float(s)
    except ValueError:
        return None
    return -abs(x) if negative else x


def to_year(cell):
    """Read a column header such as 2024, 'FY2024', 'Dec. 31, 2024' or a date."""
    if isinstance(cell, (dt.datetime, dt.date)):
        return cell.year
    if isinstance(cell, (int, float)) and not isinstance(cell, bool):
        return int(cell) if float(cell).is_integer() and 1980 <= cell <= 2100 else None
    if isinstance(cell, str) and len(cell) < 45:
        found = set(re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", cell))
        if len(found) == 1:
            return int(found.pop())
        short = re.fullmatch(r"\s*FY\s?'?(\d\d)\s*", cell, re.I)
        if short:
            return 2000 + int(short[1])
    return None


def read_grids(path):
    """Return [(sheet name, list of rows)] for an Excel or CSV file."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with open(path, newline="", encoding="utf-8-sig") as f:
            return [(path.stem, [row for row in csv.reader(f)])]
    book = openpyxl.load_workbook(path, data_only=True)
    return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)])
            for ws in book.worksheets if ws.sheet_state == "visible"]


# -------------------------------------------------------------- layout reading
def find_statement(text):
    text = clean(text)
    for name, pattern in STATEMENT_TITLES:
        if re.search(pattern, text):
            return name
    return None


def find_unit(text):
    m = re.search(r"\b(?:in|usd|\$|us\$)?\s*(thousand|million|billion)s?\b", text.lower())
    if m:
        return UNITS[m[1]]
    if re.search(r"\$\s?000s?|'000|\b000s\b", text):
        return 1e3
    if re.search(r"\$\s?mm?\b|\busd ?m\b", text.lower()):
        return 1e6
    return None


def read_lines(path):
    """Walk every sheet and collect the printed rows with their year and unit."""
    lines, units, name = [], {}, None
    for sheet, rows in read_grids(path):
        statement, unit, columns = find_statement(sheet), None, {}
        for r, row in enumerate(rows, start=1):
            filled = [(c, v) for c, v in enumerate(row) if v is not None and str(v).strip() != ""]
            if not filled:
                continue
            years = {c: to_year(v) for c, v in filled[-12:] if to_year(v)}
            words = " ".join(str(v) for _, v in filled if isinstance(v, str))
            unit = find_unit(words) or unit if len(words) < 200 else unit
            # A header row holds at least two different years and nothing else but text
            if len(set(years.values())) >= 2 and len(filled) - len(years) <= 1:
                columns = years
                statement = find_statement(words) or statement
                continue
            first_col = min(columns) if columns else 10**6
            label = next((str(v).strip() for c, v in filled if c < first_col and isinstance(v, str)), None)
            numbers = {y: to_number(row[c]) if c < len(row) else None for c, y in columns.items()}
            if not columns or all(v is None for v in numbers.values()):
                title = find_statement(words)
                if title and title != statement:
                    statement, columns = title, {}     # a new statement starts on this sheet
                if name is None and not title and not find_unit(words) and r <= 3:
                    name = words.strip()
                elif label and statement and columns:
                    lines.append(Line(sheet, r, statement, label, {}, how="heading"))
                continue
            if label and statement:
                lines.append(Line(sheet, r, statement, label, numbers))
                units[sheet, statement] = unit
    if not any(l.values for l in lines):
        raise ValueError(
            "No statements found. The file needs a title containing 'Balance Sheet', 'Income Statement' "
            "or 'Cash Flow', and a header row with at least two years.")
    return lines, units, name


def convert_units(lines, units):
    """Put every sheet in the same unit as the balance sheet."""
    notes = []
    known = {k: u for k, u in units.items() if u}
    if not known:
        return 1.0, 1.0, ["No unit (thousands or millions) was stated in the file, so figures are used as printed."]
    base = next((u for (_, st), u in known.items() if st == "BS"), next(iter(known.values())))
    for key, unit in units.items():
        if unit is None:
            notes.append(f"Sheet '{key[0]}' does not state a unit. It is assumed to match the balance sheet.")
        elif unit != base:
            factor = unit / base
            name = {"BS": "balance sheet", "IS": "income statement", "CF": "cash flow statement"}[key[1]]
            notes.append(f"The {name} is in a different unit from the balance sheet. Its figures were multiplied by {factor:g}.")
            for line in lines:
                if (line.sheet, line.statement) == key:
                    line.values = {y: v if v is None else v * factor for y, v in line.values.items()}
    # Rounding slack: a sheet printed in millions is only accurate to 1 million
    return base, max(max(known.values()) / base, 1.0), notes


# --------------------------------------------------------------- label mapping
def next_total(rows, i, totals):
    return next((r.key for r in rows[i + 1:] if r.key in totals), None)


def map_balance_sheet(rows):
    totals = {"total_current_assets", "total_noncurrent_assets", "total_assets",
              "total_current_liabilities", "total_noncurrent_liabilities", "total_liabilities",
              "total_equity", "total_liabilities_and_equity"}
    other = {"total_current_assets": "other_current_assets", "total_noncurrent_assets": "other_noncurrent_assets",
             "total_assets": "other_noncurrent_assets", "total_current_liabilities": "other_current_liabilities",
             "total_noncurrent_liabilities": "other_noncurrent_liabilities",
             "total_liabilities": "other_noncurrent_liabilities"}
    in_equity = False
    for i, line in enumerate(rows):
        text = clean(line.label)
        if line.how == "heading":
            # "Equity" or "Stockholders' equity" as a heading starts the equity section
            if re.search(r"^(total )?(stockholders|shareholders|shareowners|members|owners)? ?(equity|deficit)( deficit)?$", text):
                in_equity = True
            elif re.search(r"liabilities$|assets$", text) and "equity" not in text:
                in_equity = False
            continue
        if line.key in totals:
            in_equity = in_equity and line.key != "total_equity"
            continue
        if line.key in ("_equity_other", "retained_earnings"):
            in_equity = True
        section = next_total(rows, i, totals)
        if in_equity or section is None:
            if line.key == "_equity_other" or line.key is None or line.key == "_debt":
                line.how = "label" if line.key else "position"
                line.key = "other_equity"
            continue
        # Not equity: the next total printed below tells us which section we are in
        bucket = other.get(section, "other_noncurrent_liabilities")
        if line.key == "_debt":
            line.key = "short_term_debt" if section == "total_current_liabilities" else "long_term_debt"
            if "assets" in bucket:
                line.key, line.how = bucket, "position"
        elif line.key in (None, "_equity_other") or not fits_section(line.key, bucket):
            line.key, line.how = bucket, "position"


def fits_section(key, bucket):
    """Stop, for example, a long-term receivable being counted as a current one."""
    home = {"other_current_assets": {"cash", "st_investments", "receivables", "inventories"},
            "other_noncurrent_assets": {"ppe", "goodwill", "intangibles"},
            "other_current_liabilities": {"payables"}, "other_noncurrent_liabilities": set()}
    return key in home[bucket] or key in ("mezzanine", "noncontrolling")


def map_income_statement(rows):
    printed = {r.key for r in rows}
    if "net_income" not in printed:                    # some files only print the parent's share
        for r in rows:
            if r.key == "_parent_income":
                r.key = "net_income"
                break
    stage = "revenue"
    for i, line in enumerate(rows):
        if line.how == "heading":
            continue
        if line.key in ("_ignore", "_parent_income"):
            line.how, line.key = "ignored", None
        elif stage == "done":
            line.how, line.key = "ignored", None
        elif line.key in ("revenue", "cogs", "gross_profit", "operating_income", "pretax_income", "tax", "net_income"):
            if line.key != "revenue":
                stage = {"cogs": "opex", "gross_profit": "opex", "operating_income": "nonop",
                         "pretax_income": "after", "tax": "after", "net_income": "done"}[line.key]
            else:
                stage = "opex"
        elif line.key == "opex" and stage == "opex":
            pass
        else:
            above_revenue = stage == "revenue" and any(r.key == "revenue" for r in rows[i:])
            above_cogs = stage == "opex" and any(r.key == "cogs" for r in rows[i:])
            if above_revenue or above_cogs:            # product / service split above the total
                line.how, line.key = "ignored", None
            else:
                line.how = "position"
                line.key = {"opex": "opex_detail", "nonop": "nonoperating", "after": "after_tax_other"}.get(stage, "opex_detail")


def map_cash_flow(rows):
    stage = "operating"
    allowed = {"operating": {"cf_net_income", "depreciation", "opening_cash"},
               "investing": {"capex"}, "financing": {"dividends", "buybacks"},
               "cash": {"fx_effect", "net_change_cash", "opening_cash", "closing_cash"}, "done": set()}
    after = {"op_cash_flow": "investing", "investing_cash_flow": "financing", "financing_cash_flow": "cash"}
    seen_closing = False
    for line in rows:
        if line.how == "heading":
            continue
        if line.key in after:
            stage = after[line.key]
        elif stage == "cash" and (seen_closing or line.key not in allowed["cash"]):
            line.how, line.key = "ignored", None       # supplemental disclosures
        elif line.key not in allowed[stage]:
            line.how, line.key = "position", {"operating": "other_operating_cf", "investing": "other_investing_cf",
                                              "financing": "other_financing_cf"}[stage]
        elif line.key == "closing_cash":
            seen_closing = True


def map_labels(lines):
    """Rules first. If no rule fits, use where the line sits in the statement."""
    for line in lines:
        if line.how != "heading":
            line.key, line.how = match_label(line.statement, line.label), "label"
    for statement, mapper in (("BS", map_balance_sheet), ("IS", map_income_statement), ("CF", map_cash_flow)):
        rows = [l for l in lines if l.statement == statement]
        # When a total appears twice (parent only, then including minority), the last one is the full total
        for key in ("total_equity", "revenue"):
            repeats = [r for r in rows if r.key == key]
            for extra in repeats[:-1] if key == "total_equity" else [r for r in repeats if len(repeats) > 1 and not clean(r.label).startswith("total")][:len(repeats) - 1]:
                extra.key, extra.how = "_memo", "ignored"
        mapper([r for r in rows if r.how != "ignored"])
    for line in lines:
        if line.how == "ignored":
            line.key = None


# ------------------------------------------------------------------ the result
def build_table(lines, years):
    """Add up lines that share a standard name. A cell is blank only if all its lines are blank."""
    data = {}
    for key in ITEMS:
        rows = [l for l in lines if l.key == key]
        if rows:
            data[key] = [sum_or_none([l.values.get(y) for l in rows]) for y in years]
    return pd.DataFrame.from_dict(data, orient="index", columns=years, dtype=float)


def sum_or_none(values):
    present = [v for v in values if v is not None]
    return sum(present) if present else float("nan")


def fix_expense_signs(lines, table, notes, switched_rows):
    """
    Some companies print expenses as negatives, e.g. tax of (63,294). The standard here is that cost of
    sales, operating expenses and tax are positive numbers that get subtracted. For each of those rows, keep
    whichever sign makes the statement add up in more years. The whole row is switched or none of it,
    so a single wrong sign still shows up as an error.
    """
    zero = pd.Series(0.0, index=table.columns)
    row = lambda k: table.loc[k].fillna(0) if k in table.index else None
    for key in ("cogs", "opex", "opex_detail", "tax"):
        if key not in table.index:
            continue
        gross = row("gross_profit")
        if gross is None and row("revenue") is not None:
            gross = row("revenue") - (row("cogs") if row("cogs") is not None else zero)
        start, end = {"cogs": (row("revenue"), row("gross_profit")), "opex": (gross, row("operating_income")),
                      "opex_detail": (zero, None if row("opex") is None else -row("opex")) if "opex" in table.index else (gross, row("operating_income")),
                      "tax": (row("pretax_income"), row("net_income"))}[key]
        if key == "tax" and start is not None and row("after_tax_other") is not None:
            start = start + row("after_tax_other")
        as_printed = switched = 0
        if start is not None and end is not None:
            slack = start.abs() * 0.001 + 1
            as_printed = ((start - row(key) - end).abs() <= slack).sum()
            switched = ((start + row(key) - end).abs() <= slack).sum()
        if switched > as_printed or (switched == as_printed and key != "tax" and (table.loc[key].dropna() < 0).all()):
            table.loc[key] *= -1
            switched_rows.add(key)
            for l in lines:
                if l.key == key:
                    l.values = {y: v if v is None else -v for y, v in l.values.items()}
            notes.append(f"{ITEMS[key][1]}: the file prints these as negatives, so the sign was switched.")


def load(path, label_mapper=None):
    """Read a file and return a Statement. label_mapper is the optional Claude fallback."""
    lines, units, name = read_lines(path)
    unit, rounding, notes = convert_units(lines, units)
    map_labels(lines)
    if label_mapper:
        label_mapper([l for l in lines if l.how == "position"])
    years = sorted({y for l in lines for y in l.values})
    table = build_table(lines, years)
    switched = set()
    fix_expense_signs(lines, table, notes, switched)
    lines = [l for l in lines if l.how != "heading"]
    result = Statement(name or Path(path).stem, years, table, lines, unit, notes)
    result.rounding, result.switched = rounding, switched
    return result
