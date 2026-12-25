"""Turn results.csv into an Excel workbook with real PivotTables, so anyone can slice the test results."""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import xlsxwriter

from analyzer.pivot import add_pivots, write_cells

LABELS = {"balance_broken": "Total changed by 0.1% to 3%", "receivables_up_40pct": "Receivables up 40%", "sign_flipped": "Sign flipped", "subtotal_blank": "Total left blank",
          "debt_up_70pct": "Debt up 70%", "digits_swapped": "Two digits swapped", "unit_slip": "Off by 1,000", "years_swapped": "Two years swapped",
          "last_year_repeated": "Last year's number repeated", "closing_cash_wrong": "Closing cash off by 1% to 10%", "fake_sales": "Fake sales", "inflated_inventory": "Inflated inventory",
          "expenses_capitalized": "Expenses booked as assets", "short_term_debt_hidden": "Short-term debt shown as long-term", "bills_not_recorded": "Bills not recorded",
          "loan_shown_as_operating_cash": "Loan shown as operating cash"}
HEAD = ["Company", "Group", "Error type", "Size (% of revenue)", "Line changed", "Year", "Original", "Planted", "Caught by tool", "Caught by simple checks", "Right cell named"]


def main():
    rows = list(csv.DictReader(open(ROOT / "validation" / "results.csv")))
    yes = lambda r, k: 1 if r[k] == "yes" else 0
    data = [[r["company"], "One wrong cell" if r["group"] == "slip" else "Disguised", ("1 " if r["group"] == "slip" else "2 ") + LABELS[r["error_type"]],
             int(r["size_pct_of_revenue"]) if r["size_pct_of_revenue"] else 0, LABELS.get(r["line"], r["line"]), int(r["year"]),
             float(r["original"]), float(r["planted"]) if r["planted"] else 0.0, yes(r, "caught"), yes(r, "simple_checks_caught"), yes(r, "right_cell_named")] for r in rows]
    path = ROOT / "validation" / "results.xlsx"
    wb = xlsxwriter.Workbook(str(path))
    f = lambda **k: wb.add_format({"font_name": "Arial", "font_size": 10, **k})
    title, muted, text = f(bold=True, font_size=14, font_color="#1F3864"), f(font_color="#595959"), f()
    formats = (f(bold=True, bg_color="#DDEBF7"), text, f(num_format="0%"), f(bold=True, top=1, num_format="0%"))
    pivots = []
    for sheet, value, name in (("Tool", "Caught by tool", "ToolPivot"), ("Simple checks", "Caught by simple checks", "SimplePivot")):
        ws = wb.add_worksheet(sheet)
        ws.hide_gridlines(2); ws.set_column(0, 0, 38); ws.set_column(1, 11, 11); ws.set_landscape(); ws.fit_to_pages(1, 0)
        ws.write(0, 0, f"Share of planted errors caught: {sheet.lower()}", title)
        ws.write(1, 0, "Live PivotTable on the Trials sheet. 1 = one wrong cell, 2 = disguised so that totals still add up. Blank = the company has no such line.", muted)
        cover = write_cells(ws, 3, data, HEAD, "Error type", "Company", value, "average", "Share caught", formats)
        pivots.append({"sheet": sheet, "ref": cover, "source_sheet": "Trials", "source_ref": f"A1:K{len(data) + 1}", "headers": HEAD, "records": data,
                       "row": "Error type", "col": "Company", "value": value, "how": "average", "title": "Share caught", "name": name})
    ws = wb.add_worksheet("Trials")
    head, money = f(bold=True, font_color="white", bg_color="#1F3864", text_wrap=True, valign="top"), f(num_format="#,##0;(#,##0);-")
    for c, (h, w) in enumerate(zip(HEAD, (11, 16, 36, 12, 60, 8, 16, 16, 11, 12, 11))):
        ws.write(0, c, h, head); ws.set_column(c, c, w)
    for r, rec in enumerate(data, 1):
        for c, x in enumerate(rec):
            ws.write(r, c, x, money if c in (6, 7) else text)
    ws.freeze_panes(1, 0); ws.autofilter(0, 0, len(data), len(HEAD) - 1)
    wb.close()
    add_pivots(path, pivots)
    print("Saved", path.relative_to(ROOT))


if __name__ == "__main__":
    main()
