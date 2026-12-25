"""Step 4: show the results, in the terminal and as an Excel workbook with live formulas and a PivotTable."""
import math

import pandas as pd
import xlsxwriter

from .pivot import add_pivots, col_letter, write_cells
from .taxonomy import FOOTING, NAME, STATEMENT

CHECK_NAMES = {
    "does_not_add_up": "Does not add up", "balance_mismatch": "Balance sheet mismatch", "net_income_mismatch": "Net income mismatch",
    "cash_rollforward": "Opening cash mismatch", "cash_mismatch": "Cash mismatch", "missing_value": "Missing value",
    "impossible_sign": "Impossible sign", "unusual_sign": "Unusual sign", "divergence": "Lines moved apart",
    "weak_cash_conversion": "Profit without cash", "high_accruals": "High accruals", "unexplained_cash": "Unexplained operating cash",
    "debt_shift": "Debt moved to long-term", "equity_rollforward": "Unexplained equity move", "negative_equity": "Negative equity",
    "sign_change": "Changed sign", "ratio_move": "Ratio move", "yoy_swing": "Year-over-year swing"}
RATIO_NAMES = {
    "current_ratio": ("Current ratio", "0.00"), "debt_to_equity": ("Debt to equity", "0.00"),
    "days_sales_outstanding": ("Days sales outstanding", "0.0"), "days_inventory": ("Days inventory", "0.0"),
    "days_payable": ("Days payable", "0.0"), "gross_margin": ("Gross margin", "0.0%"), "operating_margin": ("Operating margin", "0.0%"),
    "net_margin": ("Net margin", "0.0%"), "opex_to_revenue": ("Operating expenses / revenue", "0.0%"),
    "cash_conversion": ("Operating cash flow / net income", "0.00"), "accruals_ratio": ("Accruals / average total assets", "0.0%")}


# ------------------------------------------------------------------ terminal
def print_report(st, result, reply, show=12):
    from rich.console import Console
    from rich.table import Table
    console, colors = Console(), {"high": "bold red", "medium": "yellow", "low": "cyan"}
    counts = {s: sum(f["severity"] == s for f in result["flags"]) for s in colors}
    console.print(f"\n[bold]{st.name}[/bold]  {st.years[0]} to {st.years[-1]}, USD {st.unit_name}")
    failed = result["checks_failed"]
    console.print(f"Add-up checks: {result['checks_run'] - failed} of {result['checks_run']} passed", style="red" if failed else "green")
    console.print(f"Flags: {counts['high']} high, {counts['medium']} medium, {counts['low']} low\n")
    for d in result["diagnosis"]:
        console.print("[bold]Likely error:[/bold] " + d["message"], style="red")
    if result["flags"]:
        table = Table(show_lines=False, header_style="bold")
        for c in ("ID", "Severity", "Year", "What happened"):
            table.add_column(c, overflow="fold")
        for f in result["flags"][:show]:
            table.add_row(f["id"], f"[{colors[f['severity']]}]{f['severity']}[/]", str(f["year"]), f["message"])
        console.print(table)
        if len(result["flags"]) > show:
            console.print(f"{len(result['flags']) - show} more in the Excel report.")
    console.print(f"\n[bold]Assessment[/bold] ({reply.get('source', 'Claude')})\n{reply['overall_assessment']}")
    for i, p in enumerate(reply["top_3_priorities"], 1):
        console.print(f"  {i}. {p}")
    for n in result["notes"]:
        console.print(f"Note: {n}", style="dim")
    for w in reply["warnings"]:
        console.print(f"Warning about the AI text: {w}", style="yellow")


# --------------------------------------------------------------------- Excel
class Book:
    def __init__(self, path):
        self.wb = xlsxwriter.Workbook(str(path), {"nan_inf_to_errors": True})
        self.cache = {}

    def fmt(self, **kw):
        key = tuple(sorted(kw.items()))
        if key not in self.cache:
            self.cache[key] = self.wb.add_format({"font_name": "Arial", "font_size": 10, "valign": "top", **kw})
        return self.cache[key]

    def sheet(self, name, widths, landscape=True):
        ws = self.wb.add_worksheet(name)
        ws.hide_gridlines(2)
        for i, w in enumerate(widths):
            ws.set_column(i, i, w)
        if landscape:
            ws.set_landscape()
        ws.fit_to_pages(1, 0)
        return ws


NAVY, FILLS = "#1F3864", {"high": "#F8CBAD", "medium": "#FFE699", "low": "#DDEBF7"}
MONEY = "#,##0;(#,##0);-"


def write_excel(path, st, result, reply):
    b = Book(path)
    text, wrap, bold = b.fmt(), b.fmt(text_wrap=True), b.fmt(bold=True)
    head = b.fmt(bold=True, font_color="white", bg_color=NAVY, text_wrap=True)
    head_r = b.fmt(bold=True, font_color="white", bg_color=NAVY, align="right")
    title = b.fmt(bold=True, font_size=14, font_color=NAVY)
    muted = b.fmt(font_color="#595959", text_wrap=True)
    flags, years, table = result["flags"], st.years, st.table
    notes_by_flag = {f["flag_ref"]: f for f in reply["flags"]}

    summary = b.sheet("Summary", [26, 100], landscape=False)
    flag_ws = b.sheet("Flags", [7, 10, 12, 26, 8, 30, 58, 40, 40, 44])
    pivot_ws = b.sheet("Flag pivot", [30] + [10] * (len(years) + 2)) if flags else None
    state = b.sheet("Statements", [36] + [15] * len(years))
    checks = b.sheet("Checks", [44, 44] + [13] * len(years))
    ratio_ws = b.sheet("Ratios", [36] + [13] * len(years))
    mapping = b.sheet("Label mapping", [18, 60, 34, 14, 18, 8])

    # ---- Statements: the numbers everything else points to
    state.write(0, 0, st.name, title)
    state.write(1, 0, f"USD {st.unit_name}. Blue = figure from the source file. Shaded = flagged; point at the cell to see why.", b.fmt(font_color="#595959"))
    where, r = {}, 3
    worst = {}
    for f in flags:
        for k in f["items"]:
            worst.setdefault((k, f["year"]), []).append(f)
    suspects = {(d["item"], d["year"]): d for d in result["diagnosis"]}
    for code, label in (("BS", "Balance sheet"), ("IS", "Income statement"), ("CF", "Cash flow statement")):
        keys = [k for k in NAME if STATEMENT[k] == code and k in table.index]
        if not keys:
            continue
        state.write(r, 0, label, head)
        for c, y in enumerate(years, 1):
            state.write(r, c, str(y), head_r)
        r += 1
        for k in keys:
            is_total = k in FOOTING
            state.write(r, 0, NAME[k], bold if is_total else text)
            where[k] = r
            for c, y in enumerate(years, 1):
                x, found = table.at[k, y], worst.get((k, y), [])
                style = {"num_format": MONEY, "font_color": "#0000FF", "bold": is_total}
                if is_total:
                    style["top"] = 1
                if (k, y) in suspects:
                    style.update(bg_color="#FF7C80")
                elif found:
                    style.update(bg_color=FILLS[found[0]["severity"]])
                if pd.isna(x):
                    state.write_blank(r, c, None, b.fmt(**style))
                else:
                    state.write_number(r, c, x, b.fmt(**style))
                note = [suspects[k, y]["message"]] if (k, y) in suspects else []
                note += [f"{f['id']}: {f['message']}" for f in found[:4]]
                if note:
                    state.write_comment(r, c, "\n".join(note), {"x_scale": 2.6, "y_scale": 0.6 + 0.35 * len(note), "font_name": "Arial"})
            r += 1
        r += 1
    state.freeze_panes(3, 1)
    ref = lambda k, c: f"Statements!{col_letter(c)}{where[k] + 1}"

    # ---- Checks: every add-up rule as a live formula
    checks.write(0, 0, "Add-up checks", title)
    checks.write(1, 0, "Each cell is a live formula: total minus its parts. It should be zero, or within rounding.", b.fmt(font_color="#595959"))
    for c, h in enumerate(["Check", "Parts added"] + [str(y) for y in years]):
        checks.write(3, c, h, head if c < 2 else head_r)
    rules, r = {}, 4
    for e in result["equations"]:
        rules.setdefault((e["kind"], e["total"]), []).append(e)
    first_check = r
    for (kind, total), eqs in rules.items():
        parts = [(k, s) for (k, y), s in eqs[0]["cells"].items() if k != total or kind == "cash_rollforward"]
        name = {"does_not_add_up": f"{NAME[total]} = sum of its lines", "balance_mismatch": "Total assets = total liabilities and equity",
                "net_income_mismatch": "Net income agrees on both statements", "cash_rollforward": "Opening cash = last year's closing cash"}[kind]
        checks.write(r, 0, name + (" (not tested: lines missing)" if eqs[0].get("skipped") else ""), wrap)
        shown = "" if kind == "cash_rollforward" else ", ".join(("less " if s > 0 else "") + NAME[k] for k, s in parts)
        checks.write(r, 1, shown, muted)
        for e in eqs:
            formula = "=" + "".join(("+" if s > 0 else "-") + ref(k, years.index(y) + 1) for (k, y), s in e["cells"].items() if s).lstrip("+")
            checks.write_formula(r, years.index(e["year"]) + 2, formula, b.fmt(num_format=MONEY), round(e["gap"], 6))
        rules[kind, total] = (r, eqs)
        for e in eqs:
            if e["fails"]:
                c = years.index(e["year"]) + 2
                checks.conditional_format(r, c, r, c, {"type": "formula", "criteria": f"=ABS({col_letter(c)}{r + 1})>{e['slack']:.2f}",
                                                       "format": b.wb.add_format({"bg_color": "#FF7C80", "bold": True})})
        r += 1
    checks.freeze_panes(4, 1)

    # ---- Ratios: live formulas again
    ratio_ws.write(0, 0, "Ratios", title)
    ratio_ws.write(1, 0, "Live formulas that read from the Statements sheet. Blank = a line is missing or the ratio has no meaning.", b.fmt(font_color="#595959"))
    ratio_ws.write(3, 0, "Ratio", head)
    for c, y in enumerate(years, 1):
        ratio_ws.write(3, c, str(y), head_r)
    opex = "opex" if "opex" in table.index else "opex_detail"
    r = 4
    for name, row in result["ratios"].iterrows():
        label, nf = RATIO_NAMES[name]
        ratio_ws.write(r, 0, label, text)
        for c, y in enumerate(years, 1):
            g = lambda k: ref(k, c)
            debt = "+".join(g(k) for k in ("short_term_debt", "long_term_debt") if k in where)
            prev = f"Statements!{col_letter(c - 1)}{where['total_assets'] + 1}" if c > 1 else None
            top, bottom, test = {
                "current_ratio": lambda: (g("total_current_assets"), g("total_current_liabilities"), ">0"),
                "debt_to_equity": lambda: (f"({debt})", g("total_equity"), ">0"),
                "days_sales_outstanding": lambda: (g("receivables") + "*365", g("revenue"), ">0"),
                "days_inventory": lambda: (g("inventories") + "*365", g("cogs"), ">0"),
                "days_payable": lambda: (g("payables") + "*365", g("cogs"), ">0"),
                "gross_margin": lambda: (f"({g('revenue')}-{g('cogs')})", g("revenue"), ">0"),
                "operating_margin": lambda: (g("operating_income"), g("revenue"), ">0"),
                "net_margin": lambda: (g("net_income"), g("revenue"), ">0"),
                "opex_to_revenue": lambda: (g(opex), g("revenue"), ">0"),
                "cash_conversion": lambda: (g("op_cash_flow"), g("net_income"), ">0"),
                "accruals_ratio": lambda: (f"({g('net_income')}-{g('op_cash_flow')})", f"AVERAGE({prev},{g('total_assets')})" if prev else g("total_assets"), ">0"),
            }[name]()
            x = row[y]
            ratio_ws.write_formula(r, c, f'=IF({bottom}{test},{top}/({bottom}),"")', b.fmt(num_format=nf + (";(" + nf + ")" if "%" in nf else "")),
                                   "" if pd.isna(x) or math.isinf(x) else float(x))
        r += 1
    ratio_ws.freeze_panes(4, 1)

    # ---- Flags
    heads = ["ID", "Severity", "Kind", "Check", "Year", "Line", "What happened", "Ordinary explanation", "Worrying explanation", "Question to ask"]
    for c, h in enumerate(heads):
        flag_ws.write(0, c, h, head)
    records = []
    for r, f in enumerate(flags, 1):
        rec = [f["id"], f["severity"].title(), "Add-up check" if f["group"] == "integrity" else "Trend check",
               CHECK_NAMES[f["type"]], f["year"], NAME[f["items"][0]]]
        records.append(rec)
        for c, x in enumerate(rec):
            flag_ws.write(r, c, x, b.fmt(bg_color=FILLS[f["severity"]]) if c == 1 else b.fmt(align="left") if c == 4 else wrap)
        note = notes_by_flag.get(f["id"], {})
        flag_ws.write(r, 6, note.get("plain_english") or f["message"], wrap)
        flag_ws.write(r, 7, "; ".join(note.get("plausible_benign_explanations", [])), wrap)
        flag_ws.write(r, 8, "; ".join(note.get("plausible_concerning_explanations", [])), wrap)
        flag_ws.write(r, 9, note.get("follow_up_question", ""), wrap)
    flag_ws.freeze_panes(1, 0)
    if flags:
        flag_ws.autofilter(0, 0, len(flags), len(heads) - 1)

    # ---- PivotTable
    pivots = []
    if flags:
        pivot_ws.write(0, 0, "Flags by check and year", title)
        pivot_ws.write(1, 0, "This is a live PivotTable built on the Flags sheet. Click inside it to change the fields.", b.fmt(font_color="#595959"))
        formats = (b.fmt(bold=True, bg_color="#DDEBF7"), text, text, b.fmt(bold=True, top=1))
        cover = write_cells(pivot_ws, 3, records, heads[:6], "Check", "Year", "ID", "count", "Number of flags", formats)
        pivots.append({"sheet": "Flag pivot", "ref": cover, "source_sheet": "Flags", "source_ref": f"A1:F{len(flags) + 1}", "headers": heads[:6],
                       "records": records, "row": "Check", "col": "Year", "value": "ID", "how": "count", "title": "Number of flags", "name": "FlagPivot"})

    # ---- Label mapping: how every printed line was read
    for c, h in enumerate(["Statement", "Printed label", "Read as", "Decided by", "Sheet", "Row"]):
        mapping.write(0, c, h, head)
    names = {"BS": "Balance sheet", "IS": "Income statement", "CF": "Cash flow"}
    how = {"label": "Label rule", "position": "Position", "claude": "Claude", "ignored": "Not used"}
    for r, l in enumerate(st.lines, 1):
        shade = b.fmt(bg_color="#FFF2CC") if l.how in ("position", "claude") else text
        for c, x in enumerate([names[l.statement], l.label, NAME.get(l.key, "(not used)"), how[l.how], l.sheet, l.row]):
            mapping.write(r, c, x, shade if c == 3 else text)
    mapping.freeze_panes(1, 0)
    mapping.autofilter(0, 0, len(st.lines), 5)

    # ---- Summary
    summary.write(0, 0, f"{st.name}: statement review", title)
    summary.write(1, 0, f"{years[0]} to {years[-1]}, USD {st.unit_name}", b.fmt(font_color="#595959"))
    failed, r = result["checks_failed"], 3
    n = len(flags) + 1
    summary.write(r, 0, "Result", head); summary.write(r, 1, "", head); r += 1
    summary.write(r, 0, "Add-up checks", bold)
    summary.write(r, 1, f"{result['checks_run'] - failed} of {result['checks_run']} passed", b.fmt(bold=True, font_color="#C00000" if failed else "#548235")); r += 1
    for sev in ("High", "Medium", "Low"):
        summary.write(r, 0, f"{sev} flags", bold)
        count = sum(f["severity"] == sev.lower() for f in flags)
        summary.write_formula(r, 1, f'=COUNTIF(Flags!$B$2:$B${max(n, 2)},"{sev}")', b.fmt(align="left"), count); r += 1
    if result["diagnosis"]:
        r += 1
        summary.write(r, 0, "Likely errors", head); summary.write(r, 1, "", head); r += 1
        for d in result["diagnosis"]:
            summary.write(r, 0, f"{NAME[d['item']]}, {d['year']}", b.fmt(bold=True, text_wrap=True)); summary.write(r, 1, d["message"], wrap); r += 1
    r += 1
    summary.write(r, 0, "Look into first", head); summary.write(r, 1, "", head); r += 1
    for i, p in enumerate(reply["top_3_priorities"], 1):
        summary.write(r, 0, f"Priority {i}", bold); summary.write(r, 1, p, wrap); r += 1
    r += 1
    summary.write(r, 0, "Assessment", head); summary.write(r, 1, "", head); r += 1
    summary.write(r, 0, "Written by", bold); summary.write(r, 1, reply.get("source", "Claude"), wrap); r += 1
    summary.write(r, 0, "Overall", bold); summary.write(r, 1, reply["overall_assessment"], wrap)
    summary.set_row(r, 15 * max(2, math.ceil(len(reply["overall_assessment"]) / 95))); r += 1
    for w in reply["warnings"]:
        summary.write(r, 0, "Check this text", b.fmt(bold=True, font_color="#C00000")); summary.write(r, 1, w, wrap); r += 1
    if result["notes"]:
        r += 1
        summary.write(r, 0, "Notes on the file", head); summary.write(r, 1, "", head); r += 1
        for x in result["notes"]:
            summary.write(r, 1, x, wrap); r += 1
    r += 1
    summary.write(r, 0, "Educational project. Not investment advice. A flag is a question to ask, not proof of a problem.", b.fmt(italic=True, font_color="#595959"))
    b.wb.close()
    if pivots:
        add_pivots(path, pivots)
