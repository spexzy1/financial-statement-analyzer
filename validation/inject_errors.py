"""
Plant one known error in a clean statement.

SLIPS     - one wrong cell, the kind that happens when figures are keyed or copied.
DISGUISED - changes on both sides, posted like a journal entry, so every total still adds up.
            These are the hard ones: only the trend checks can notice them.
"""
import copy
import random

from analyzer.taxonomy import FOOTING

SLIP_TYPES = ["balance_broken", "receivables_up_40pct", "sign_flipped", "subtotal_blank", "debt_up_70pct",
              "digits_swapped", "unit_slip", "years_swapped", "last_year_repeated", "closing_cash_wrong"]
DISGUISED_TYPES = ["fake_sales", "inflated_inventory", "expenses_capitalized", "short_term_debt_hidden",
                   "bills_not_recorded", "loan_shown_as_operating_cash"]
TOTALS = set(FOOTING)


def printed(st, key):
    return next((l for l in st.lines if l.key == key), None)


def rebuild(st):
    from analyzer.parser import build_table
    st.table = build_table(st.lines, st.years)
    return st


def swap_digits(x, rng):
    """Swap two neighbouring digits that differ, e.g. 5,391 -> 5,931."""
    s = str(int(abs(x)))
    spots = [i for i in range(len(s) - 1) if s[i] != s[i + 1] and not (i == 0 and s[1] == "0")]
    if not spots:
        return None
    i = rng.choice(spots)
    y = float(s[:i] + s[i + 1] + s[i] + s[i + 2:])
    return -y if x < 0 else y


def plant_slip(clean, kind, rng):
    """Return (changed statement, truth) or None if this company has no suitable line."""
    st = copy.deepcopy(clean)
    lines = [l for l in st.lines if l.key]
    year = rng.choice(st.years)

    def pick(test):
        options = [(l, y) for l in lines for y in st.years if l.values.get(y) and test(l, y)]
        return rng.choice(options) if options else (None, None)

    if kind == "balance_broken":
        line = printed(st, rng.choice(["total_assets", "total_liabilities_and_equity"]))
        new = line.values[year] * (1 + rng.choice([-1, 1]) * rng.uniform(0.001, 0.03))
    elif kind == "receivables_up_40pct":
        line = printed(st, "receivables")
        new = line.values[year] * 1.4 if line else None
    elif kind == "sign_flipped":
        line, year = pick(lambda l, y: True)
        new = -line.values[year]
    elif kind == "subtotal_blank":
        line, year = pick(lambda l, y: l.key in TOTALS)
        new = None
    elif kind == "debt_up_70pct":
        line, year = pick(lambda l, y: l.key in ("short_term_debt", "long_term_debt"))
        new = line.values[year] * 1.7 if line else None
    elif kind == "digits_swapped":
        line, year = pick(lambda l, y: swap_digits(l.values[y], random.Random(0)) is not None)
        new = swap_digits(line.values[year], rng)
    elif kind == "unit_slip":
        line, year = pick(lambda l, y: True)
        new = line.values[year] * rng.choice([1000, 0.001])
    elif kind == "years_swapped":
        line, year = pick(lambda l, y: y != st.years[0] and l.values.get(y - 1) not in (None, l.values[y]))
        other = line.values[year - 1]
        line.values[year - 1], new = line.values[year], other
    elif kind == "last_year_repeated":
        line, year = pick(lambda l, y: y != st.years[0] and l.values.get(y - 1) not in (None, l.values[y]))
        new = line.values[year - 1]
    elif kind == "closing_cash_wrong":
        line = printed(st, "closing_cash")
        new = line.values[year] * (1 + rng.choice([-1, 1]) * rng.uniform(0.01, 0.10))
    if line is None:
        return None
    old = line.values[year]
    line.values[year] = round(new) if new is not None and kind != "unit_slip" else new
    if line.values[year] == old:
        return None
    years = {year, year - 1} if kind == "years_swapped" else {year}
    return rebuild(st), {"items": {line.key}, "years": years, "label": line.label, "old": old, "new": line.values[year]}


def post(st, key, amount, year):
    """Change a line and carry the change up through every printed total above it."""
    line = printed(st, key)
    if line:
        line.values[year] = (line.values.get(year) or 0) + amount
    for total, parts in FOOTING.items():
        if key in parts:
            post(st, total, parts[key] * amount, year)


def plant_disguised(clean, kind, size):
    """Post a balanced entry in the latest year. size is a share of revenue."""
    st, year = copy.deepcopy(clean), clean.years[-1]
    t = clean.table
    has = lambda *keys: all(k in t.index for k in keys)
    x = round(size * t.at["revenue", year])
    if kind == "fake_sales" and has("receivables", "retained_earnings"):
        entry = {"receivables": x, "revenue": x, "retained_earnings": x, "cf_net_income": x, "other_operating_cf": -x}
    elif kind == "inflated_inventory" and has("inventories", "cogs", "retained_earnings"):
        entry = {"inventories": x, "cogs": -x, "retained_earnings": x, "cf_net_income": x, "other_operating_cf": -x}
    elif kind == "expenses_capitalized" and has("ppe", "capex", "opex_detail", "retained_earnings"):
        entry = {"ppe": x, "opex_detail": -x, "retained_earnings": x, "cf_net_income": x, "capex": -x}
    elif kind == "short_term_debt_hidden" and has("short_term_debt", "long_term_debt") and t.at["short_term_debt", year] > 0:
        x = min(x, t.at["short_term_debt", year])
        entry = {"short_term_debt": -x, "long_term_debt": x}
    elif kind == "bills_not_recorded" and has("payables", "cogs", "retained_earnings") and t.at["payables", year] > x:
        entry = {"payables": -x, "cogs": -x, "retained_earnings": x, "cf_net_income": x, "other_operating_cf": -x}
    elif kind == "loan_shown_as_operating_cash":
        entry = {"other_operating_cf": x, "other_financing_cf": -x}
    else:
        return None
    for key, amount in entry.items():
        post(st, key, amount, year)
    return rebuild(st), {"items": set(entry), "years": {year}, "label": kind, "old": 0, "new": x}


def save(st, path):
    """Write the changed statement back to Excel so the test runs the whole tool, parser included."""
    import xlsxwriter
    word = st.unit_name
    book = xlsxwriter.Workbook(str(path))
    for code, title in (("BS", "Balance Sheet"), ("IS", "Income Statement"), ("CF", "Cash Flow")):
        ws = book.add_worksheet(title)
        ws.write(0, 0, st.name); ws.write(1, 0, title); ws.write(2, 0, f"(USD in {word})")
        order = list(reversed(st.years))
        for c, y in enumerate(order, 1):
            ws.write(3, c, y)
        for r, l in enumerate([l for l in st.lines if l.statement == code], 4):
            ws.write(r, 0, l.label)
            for c, y in enumerate(order, 1):
                if l.values.get(y) is not None:
                    ws.write_number(r, c, l.values[y])
    book.close()
