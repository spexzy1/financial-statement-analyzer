"""
Step 2: the math. Nothing in this file calls an AI model.

  integrity checks  - do the statements add up and agree with each other?
  diagnosis         - if not, which single cell most likely caused it?
  trend checks      - swings, divergences and ratio moves that deserve a question
"""
import tomllib
from pathlib import Path

import pandas as pd

from .taxonomy import FOOTING, NAME, STATEMENT

CONFIG = Path(__file__).resolve().parent.parent / "config" / "thresholds.toml"
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def load_thresholds(path=CONFIG):
    with open(path, "rb") as f:
        return tomllib.load(f)


def money(x):
    return f"({abs(x):,.0f})" if x < 0 else f"{x:,.0f}"


def make_flag(kind, group, severity, year, items, message, score=0.0, **numbers):
    return {"type": kind, "group": group, "severity": severity, "year": int(year), "items": list(items),
            "message": message, "score": round(float(score), 4),
            "numbers": {k: (round(float(v), 4) if isinstance(v, (int, float)) else v) for k, v in numbers.items()}}


# ============================================================ integrity checks
def expand(key, table, sign=1):
    """
    Break a component into the cells that are really in the file. If 'Total non-current
    assets' is not printed, use the lines that make it up.
    """
    if key in table.index:
        return {key: sign}
    cells = {}
    for child, s in FOOTING.get(key, {}).items():
        cells.update(expand(child, table, sign * s))
    return cells


def build_equations(table):
    """
    Write every rule as: sum(sign x cell) = 0, where a cell is (line, year).
    Returns a list of dicts: name, kind, year, cells, total.
    """
    eqs, years = [], list(table.columns)
    has = lambda *keys: all(k in table.index for k in keys)

    for total, parts in FOOTING.items():
        if total not in table.index:
            continue
        signs = {}
        for part, s in parts.items():
            signs.update(expand(part, table, s))
        if not signs:
            continue
        for y in years:
            cells = {(total, y): 1}
            for k, s in signs.items():
                cells[k, y] = cells.get((k, y), 0) - s
            eqs.append({"kind": "does_not_add_up", "total": total, "year": y, "cells": cells})

    if has("total_assets", "total_liabilities_and_equity"):
        for y in years:
            eqs.append({"kind": "balance_mismatch", "total": "total_assets", "year": y,
                        "cells": {("total_assets", y): 1, ("total_liabilities_and_equity", y): -1}})
    if has("net_income", "cf_net_income"):
        for y in years:
            eqs.append({"kind": "net_income_mismatch", "total": "net_income", "year": y,
                        "cells": {("net_income", y): 1, ("cf_net_income", y): -1}})
    if has("opening_cash", "closing_cash"):
        for prev, y in zip(years, years[1:]):
            if y - prev == 1:
                eqs.append({"kind": "cash_rollforward", "total": "opening_cash", "year": y,
                            "cells": {("opening_cash", y): 1, ("closing_cash", prev): -1}})
    return eqs


def equation_gap(eq, table):
    total = 0.0
    for (k, y), s in eq["cells"].items():
        v = table.at[k, y]
        total += 0 if pd.isna(v) else s * v
    return total


def describe(eq, gap):
    total, y = NAME[eq["total"]], eq["year"]
    if eq["kind"] == "balance_mismatch":
        return f"Total assets and total liabilities and equity differ by {money(gap)} in {y}."
    if eq["kind"] == "net_income_mismatch":
        return f"Net income on the income statement and the cash flow statement differ by {money(gap)} in {y}."
    if eq["kind"] == "cash_rollforward":
        return f"Opening cash in {y} differs from closing cash in {y - 1} by {money(gap)}."
    return f"{total} in {y} is {money(gap)} away from the sum of its lines."


def integrity_checks(statement, th):
    """Return (flags, failing equations, all equations, notes)."""
    table, flags, notes = statement.table, [], []
    slack_unit = th["integrity"]["rounding_per_line"] * statement.rounding
    equations = build_equations(table)
    for eq in equations:
        eq["gap"] = equation_gap(eq, table)
        size = abs(table.at[eq["total"], eq["year"]]) if not pd.isna(table.at[eq["total"], eq["year"]]) else 0
        eq["slack"] = max(1.0, slack_unit * len(eq["cells"]), th["integrity"]["relative"] * size) + 1e-6
        eq["fails"] = abs(eq["gap"]) > eq["slack"]

    # A total that misses in every single year means the file does not list every line. Note it once.
    for total in {(e["kind"], e["total"]) for e in equations if e["kind"] == "does_not_add_up"}:
        group = [e for e in equations if (e["kind"], e["total"]) == total]
        if len(group) >= 2 and all(e["fails"] for e in group):
            notes.append(f"{NAME[total[1]]} misses the sum of its lines in every year, so the file probably "
                         "leaves out some lines. This total was not checked.")
            for e in group:
                e["fails"], e["skipped"] = False, True

    failing = [e for e in equations if e["fails"]]
    base = table.loc["total_assets"].abs().max() if "total_assets" in table.index else 1
    for eq in failing:
        flags.append(make_flag(eq["kind"], "integrity", "high", eq["year"],
                               [eq["total"]], describe(eq, eq["gap"]), 10 + abs(eq["gap"]) / base, gap=eq["gap"]))

    # A blank where every other year has a number
    for key in table.index:
        for y in table.columns[table.loc[key].isna()]:
            flags.append(make_flag("missing_value", "integrity", "high" if key in FOOTING else "medium", y, [key],
                                   f"{NAME[key]} is blank in {y} but filled in other years.", 9))

    # Lines that cannot be negative
    for key in ("cash", "st_investments", "receivables", "inventories", "total_current_assets", "ppe", "goodwill",
                "intangibles", "total_noncurrent_assets", "total_assets", "payables", "short_term_debt", "total_current_liabilities",
                "long_term_debt", "total_liabilities", "revenue", "cogs", "closing_cash", "depreciation"):
        if key in table.index:
            for y in table.columns[table.loc[key] < 0]:
                flags.append(make_flag("impossible_sign", "integrity", "high", y, [key],
                                       f"{NAME[key]} is negative in {y} ({money(table.at[key, y])}).", 10))
    for key in ("capex", "dividends", "buybacks"):          # normally outflows: a lone positive year is odd
        if key in table.index and (table.loc[key] < 0).sum() >= 2:
            for y in table.columns[table.loc[key] > 0]:
                flags.append(make_flag("unusual_sign", "integrity", "medium", y, [key],
                                       f"{NAME[key]} is an inflow in {y} but an outflow in other years.", 8))

    # Balance sheet cash cannot exceed the cash flow statement's closing cash (which may add restricted cash)
    if {"cash", "closing_cash"} <= set(table.index):
        for y in table.columns:
            bs, cf = table.at["cash", y], table.at["closing_cash", y]
            if bs - cf > slack_unit * 2 + 1:
                flags.append(make_flag("cash_mismatch", "integrity", "high", y, ["cash", "closing_cash"],
                                       f"Balance sheet cash is {money(bs - cf)} above closing cash on the cash flow statement in {y}.",
                                       10, gap=bs - cf))
    return flags, failing, equations, notes


# ================================================================== diagnosis
def same_digits_swapped(a, b):
    """True if two numbers differ only by two neighbouring digits being swapped (5,391 vs 5,931)."""
    a, b = str(int(round(abs(a)))), str(int(round(abs(b))))
    if len(a) != len(b) or a == b:
        return False
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    return len(diff) == 2 and diff[1] - diff[0] == 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]


def recognise(found, fixed, previous, slack):
    """Does the correction match a classic data-entry slip? Returns a short name or None."""
    if pd.isna(found):
        return "missing value"
    near = lambda a, b: abs(a - b) <= max(slack, 0.001 * abs(b))
    if abs(fixed) > slack * 3:
        if near(found, -fixed):
            return "wrong sign"
        if near(found, fixed * 1000) or near(found * 1000, fixed):
            return "wrong unit (off by 1,000)"
        if same_digits_swapped(found, fixed):
            return "two digits swapped"
    if previous is not None and not pd.isna(previous) and found == previous and found != 0:
        return "last year's number repeated"
    return None


def diagnose(statement, equations):
    """
    Find the cell whose correction would clear the failed checks.

    A wrong cell breaks every rule it appears in, and by a matching amount. So a cell is a suspect
    only if (1) all of its rules fail and (2) they all agree on the same corrected value.
    """
    table, results = statement.table, []
    years = list(table.columns)
    active = [e for e in equations if not e.get("skipped")]
    remaining = [e for e in active if e["fails"]]
    while remaining:
        suspects = []
        for cell in {c for e in remaining for c in e["cells"] if e["cells"][c]}:
            mine = [e for e in active if e["cells"].get(cell)]
            if any(e not in remaining for e in mine):
                continue                               # this cell also sits in a rule that works
            fixes = [-e["gap"] / e["cells"][cell] for e in mine]
            slack = sum(e["slack"] for e in mine)
            if max(fixes) - min(fixes) > slack:
                continue
            key, y = cell
            found = table.at[key, y]
            change = sorted(fixes)[len(fixes) // 2]
            fixed = (0 if pd.isna(found) else found) + change
            i = years.index(y)
            previous = table.at[key, years[i - 1]] if i else None
            slip, label = recognise(found, fixed, previous, slack), None
            for line in [l for l in statement.lines if l.key == key]:      # several printed lines can share one name
                v = line.values.get(y)
                before = line.values.get(years[i - 1]) if i else None
                line_slip = None if v is None else recognise(v, v + change, before, slack)
                if line_slip:
                    slip, label, found_line = line_slip, line.label, v
            # Tie-break: prefer the fix that brings the line closest to its neighbouring years
            near = [abs(table.at[key, years[j]]) for j in (i - 1, i + 1) if 0 <= j < len(years) and not pd.isna(table.at[key, years[j]])]
            typical = sum(near) / len(near) if near else abs(fixed)
            strange = abs(abs(fixed) - typical) / (typical + 1) - abs(abs(0 if pd.isna(found) else found) - typical) / (typical + 1)
            suspects.append({"item": key, "year": int(y), "found": None if pd.isna(found) else float(found),
                             "suggested": float(fixed), "slip": slip,
                             "label": label, "printed": found_line if label else None, "clears": mine, "_rank": (-len(mine), slip is None, strange)})
        if not suspects:
            break
        suspects.sort(key=lambda s: s["_rank"])
        best = suspects[0]
        rivals = [s for s in suspects[1:] if s["_rank"][:2] == best["_rank"][:2] and
                  {id(e) for e in s["clears"]} == {id(e) for e in best["clears"]}]
        best["confidence"] = "strong" if best["slip"] or not rivals else "one of several"
        best["also_possible"] = [s["item"] for s in rivals][:5]
        done = {id(e) for e in best["clears"]}
        best["clears"] = len(best["clears"])
        best.pop("_rank")
        results.append(best)
        remaining = [e for e in remaining if id(e) not in done]
    for r in results:
        if r["label"]:                                 # we know the exact printed line
            fixed = r["printed"] + r["suggested"] - (r["found"] or 0)
            as_shown = -1 if r["item"] in statement.switched else 1
            text = f"'{r['label']}' {r['year']} is the likely source: {money(r['printed'] * as_shown)} should be about {money(fixed * as_shown)}"
        else:
            found = "blank" if r["found"] is None else money(r["found"])
            text = f"{NAME[r['item']]} {r['year']} is the likely source: {found} should be about {money(r['suggested'])}"
        text += f" ({r['slip']})." if r["slip"] else "."
        if r["confidence"] != "strong":
            text += " Other lines in the same section would also explain it: " + ", ".join(NAME[k] for k in r["also_possible"]) + "."
        r["message"] = text
    return results


# =============================================================== trend checks
def compute_ratios(table):
    """Ratios by year. A ratio is left blank when a line it needs is missing."""
    get = lambda k: table.loc[k] if k in table.index else None
    out = {}

    def ratio(name, top, bottom, positive_bottom=True):
        if top is not None and bottom is not None:
            out[name] = top / bottom.where(bottom > 0) if positive_bottom else top / bottom.where(bottom != 0)

    debt_parts = [get(k) for k in ("short_term_debt", "long_term_debt") if get(k) is not None]
    debt = sum(d.fillna(0) for d in debt_parts) if debt_parts else None
    rev, cogs, ni, cfo, ta = get("revenue"), get("cogs"), get("net_income"), get("op_cash_flow"), get("total_assets")
    ratio("current_ratio", get("total_current_assets"), get("total_current_liabilities"))
    ratio("debt_to_equity", debt, get("total_equity"))
    ratio("days_sales_outstanding", get("receivables") * 365 if get("receivables") is not None else None, rev)
    ratio("days_inventory", get("inventories") * 365 if get("inventories") is not None else None, cogs)
    ratio("days_payable", get("payables") * 365 if get("payables") is not None else None, cogs)
    if rev is not None:
        if cogs is not None:
            ratio("gross_margin", rev - cogs, rev)
        ratio("operating_margin", get("operating_income"), rev)
        ratio("net_margin", ni, rev)
        ratio("opex_to_revenue", get("opex") if get("opex") is not None else get("opex_detail"), rev)
    ratio("cash_conversion", cfo, ni)
    if ni is not None and cfo is not None and ta is not None:
        average = (ta + ta.shift(1)) / 2
        ratio("accruals_ratio", ni - cfo, average.fillna(ta))
    return pd.DataFrame(out, index=table.columns).T


def scaled(size, limit):
    """How far past its limit something is decides low or medium."""
    return "medium" if size >= 2 * limit else "low"


def moved(change):
    return f"{'rose' if change >= 0 else 'fell'} {abs(change):.0%}"


def trend_checks(table, th):
    flags, years = [], list(table.columns)
    cells = table.to_dict()
    v = lambda key, y: cells[y][key]
    has = lambda *keys: all(k in table.index for k in keys)
    ratios = compute_ratios(table)
    base = lambda key, y: v("total_assets" if STATEMENT[key] == "BS" else "revenue", y)
    sw, dv, q = th["swing"], th["divergence"], th["quality"]
    # Totals are left out of the swing test: they only repeat what their own lines already show.
    skip = {k for k in FOOTING if k not in ("opex", "operating_income", "net_income", "op_cash_flow")}
    skip |= {"other_operating_cf", "other_investing_cf", "other_financing_cf", "fx_effect", "net_change_cash", "opening_cash",
            "closing_cash", "cf_net_income", "nonoperating", "after_tax_other", "gross_profit", "pretax_income", "investing_cash_flow",
            "financing_cash_flow", "total_liabilities_and_equity", "opex_detail" if has("opex") else ""}
    for prev, y in zip(years, years[1:]):
        growth = {}
        for key in table.index:
            p, c = v(key, prev), v(key, y)
            if pd.isna(p) or pd.isna(c):
                continue
            if p > 0:
                growth[key] = c / p - 1
        sales_growth = growth.get("revenue", 0)
        diverged = set()

        # Divergence: a balance growing faster than the activity that should drive it
        for key, driver, reason in (("receivables", "revenue", "sales may be recorded before customers pay"),
                                    ("inventories", "cogs", "goods may not be selling, or costs may be parked in inventory"),
                                    ("payables", "cogs", "")):
            if key in growth and driver in growth and has("revenue") and v("revenue", y) > 0:
                gap = growth[key] - growth[driver]
                excess = v(key, prev) * gap / v("revenue", y)
                if (gap >= dv["gap_pct"] or (key == "payables" and gap <= -dv["gap_pct"])) and abs(excess) >= dv["min_excess"]:
                    if key == "payables":
                        reason = "suppliers may be getting paid late" if gap > 0 else "some bills may be missing"
                    diverged.add(key)
                    flags.append(make_flag("divergence", "trend", "medium", y, [key, driver],
                                           f"{NAME[key]} {moved(growth[key])} in {y} while {NAME[driver].lower()} {moved(growth[driver])}: {reason}.",
                                           2 + abs(gap), growth_pct=growth[key] * 100, driver_growth_pct=growth[driver] * 100))

        for key in table.index:
            p, c = v(key, prev), v(key, y)
            if pd.isna(p) or pd.isna(c) or key in diverged:
                continue
            if key in skip or not has("total_assets", "revenue"):
                continue
            b = abs(base(key, y))
            share = abs(c - p) / b if b else 0
            if share < sw["min_share_of_base"] or p == 0:
                continue
            if (p > 0) != (c > 0) and key in ("net_income", "operating_income", "op_cash_flow", "total_equity"):
                word = "turned negative" if c < 0 else "turned positive"
                flags.append(make_flag("sign_change", "trend", "medium" if c < 0 else "low", y, [key],
                                       f"{NAME[key]} {word}: {money(p)} in {prev} to {money(c)} in {y}.", 1 + share, before=p, after=c))
                continue
            outflow = p < 0 and c < 0 and key in ("capex", "dividends", "buybacks")
            change, limit = (c - p) / (p if outflow else abs(p)), sw["items"].get(key, sw["default_pct"])
            # A line that grows in step with sales is not a surprise, so measure the part sales do not explain
            unusual = min(abs(change), abs(change - sales_growth)) if sw["relative_to_sales"] and key != "revenue" else abs(change)
            if unusual >= limit:
                flags.append(make_flag("yoy_swing", "trend", scaled(unusual, limit), y, [key],
                                       f"{NAME[key]} {moved(change)} in {y}, from {money(abs(p) if outflow else p)} to {money(abs(c) if outflow else c)}.",
                                       min(unusual, 3) * min(share * 5, 1), before=p, after=c, change_pct=change * 100))

        # Margins and ratios
        for name, limit, items, label in (("gross_margin", q["gross_margin_move"], ["cogs", "revenue"], "Gross margin"),
                                          ("opex_to_revenue", q["opex_ratio_move"], ["opex" if has("opex") else "opex_detail", "revenue"], "Operating expenses as a share of revenue")):
            if name in ratios.index:
                a, b = ratios.at[name, prev], ratios.at[name, y]
                if not pd.isna(a) and not pd.isna(b) and abs(b - a) >= limit:
                    flags.append(make_flag("ratio_move", "trend", scaled(abs(b - a), limit), y, items,
                                           f"{label} moved from {a:.1%} to {b:.1%} in {y}.", 1 + abs(b - a) * 5, before_pct=a * 100, after_pct=b * 100))
        if "current_ratio" in ratios.index:
            a, b = ratios.at["current_ratio", prev], ratios.at["current_ratio", y]
            if a and b < a * (1 - q["current_ratio_drop"]):
                flags.append(make_flag("ratio_move", "trend", "medium" if b < 1 else "low", y, ["total_current_assets", "total_current_liabilities"],
                                       f"Current ratio fell from {a:.2f} to {b:.2f} in {y}.", 1.5, before=a, after=b))
        if "debt_to_equity" in ratios.index:
            a, b = ratios.at["debt_to_equity", prev], ratios.at["debt_to_equity", y]
            if a and a > 0.1 and b > a * (1 + q["debt_to_equity_rise"]):
                flags.append(make_flag("ratio_move", "trend", "medium" if b > 1 else "low", y, ["long_term_debt", "total_equity"],
                                       f"Debt to equity rose from {a:.2f} to {b:.2f} in {y}.", 1.5, before=a, after=b))

        # Debt moved from short-term to long-term without much new borrowing flatters the current ratio
        if has("short_term_debt", "long_term_debt", "revenue"):
            s0, l0, s1, l1 = v("short_term_debt", prev), v("long_term_debt", prev), v("short_term_debt", y), v("long_term_debt", y)
            before, after = s0 + l0, s1 + l1
            if before > 0 and after > 0 and v("revenue", y) > 0:
                fall = s0 / before - s1 / after
                if fall >= q["debt_shift"] and (s0 - s1) / v("revenue", y) >= dv["min_excess"] and after >= before * 0.85:
                    flags.append(make_flag("debt_shift", "trend", "medium", y, ["short_term_debt", "long_term_debt"],
                                           f"Short-term debt fell from {s0 / before:.0%} to {s1 / after:.0%} of all debt in {y} while total debt did not fall much: "
                                           "check that nothing due within a year was moved to long-term.", 2, before_pct=s0 / before * 100, after_pct=s1 / after * 100))

        # Operating cash that jumps without profit or depreciation behind it
        if has("op_cash_flow", "net_income", "revenue") and v("revenue", prev) > 0 and v("revenue", y) > 0:
            extra = {k: (v("op_cash_flow", k) - v("net_income", k) - (v("depreciation", k) if has("depreciation") else 0)) / v("revenue", k) for k in (prev, y)}
            if extra[y] - extra[prev] >= q["unexplained_cash"]:
                flags.append(make_flag("unexplained_cash", "trend", "medium", y, ["op_cash_flow", "other_operating_cf"],
                                       f"Operating cash flow not explained by profit or depreciation went from {extra[prev]:.1%} to {extra[y]:.1%} of revenue in {y}: "
                                       + ("check that no borrowing was counted as operating cash." if extra[y] > 0 else "it recovered from a weak year, so ask what changed."), 2, before_pct=extra[prev] * 100, after_pct=extra[y] * 100))

    # Earnings quality, checked in every year
    if has("net_income", "op_cash_flow", "total_assets", "revenue"):
        for y in years:
            ni, cfo = v("net_income", y), v("op_cash_flow", y)
            if ni > 0 and cfo < ni * q["cash_conversion_min"] and (ni - cfo) / v("revenue", y) >= dv["min_excess"]:
                flags.append(make_flag("weak_cash_conversion", "trend", "high" if cfo < 0 else "medium", y, ["op_cash_flow", "net_income"],
                                       f"Net income was {money(ni)} in {y} but operating cash flow was {money(cfo)}: profit is not turning into cash.",
                                       4 if cfo < 0 else 3, net_income=ni, op_cash_flow=cfo))
            elif "accruals_ratio" in ratios.index and ratios.at["accruals_ratio", y] >= q["accruals_max"]:
                flags.append(make_flag("high_accruals", "trend", "medium", y, ["net_income", "op_cash_flow"],
                                       f"Accruals were {ratios.at['accruals_ratio', y]:.1%} of average total assets in {y}.", 2.5,
                                       accruals_pct=ratios.at["accruals_ratio", y] * 100))
            if has("total_equity") and v("total_equity", y) < 0:
                flags.append(make_flag("negative_equity", "trend", "medium", y, ["total_equity"],
                                       f"Equity is negative in {y} ({money(v('total_equity', y))}): liabilities exceed assets.", 2))
    # Retained earnings roll-forward: opening + net income - payouts = closing
    if has("retained_earnings", "net_income", "dividends", "buybacks", "total_assets"):
        for prev, y in zip(years, years[1:]):
            move = v("retained_earnings", y) - v("retained_earnings", prev)
            plain = move - v("net_income", y) - v("dividends", y)
            with_buybacks = plain - v("buybacks", y)
            low, high = sorted((plain, with_buybacks))      # some companies charge buybacks here, some elsewhere
            gap = 0 if low <= 0 <= high else min(low, high, key=abs)
            if abs(gap) / v("total_assets", y) >= q["unexplained_equity"]:
                flags.append(make_flag("equity_rollforward", "trend", "medium", y, ["retained_earnings"],
                                       f"Retained earnings moved by {money(gap)} more than income and payouts explain in {y}.", 2.2, gap=gap))
    return flags


# ==================================================================== run all
def analyze(statement, thresholds=None):
    """Run everything. Returns a dict with flags (worst first), diagnosis, ratios and notes."""
    th = thresholds or load_thresholds()
    integrity, failing, equations, notes = integrity_checks(statement, th)
    diagnosis = diagnose(statement, equations)
    flags = integrity + trend_checks(statement.table, th)
    flags.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], -f["score"], -f["year"]))
    for i, f in enumerate(flags, 1):
        f["id"] = f"F{i:02d}"
    tested = [e for e in equations if not e.get("skipped")]
    return {"flags": flags, "diagnosis": diagnosis, "ratios": compute_ratios(statement.table), "equations": equations,
            "checks_run": len(tested), "checks_failed": len(failing), "notes": statement.notes + notes}
