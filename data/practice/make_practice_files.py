"""
Build three practice files for a made-up company, Maple Ridge Tools. Same business, three messy layouts:

  1. maple_ridge_clean.xlsx   - British labels, long-term assets first, one sheet, merged titles, text negatives
  2. maple_ridge_errors.xlsx  - the same file with three planted mistakes
  3. maple_ridge_units.csv    - US labels, FY24-style years, income statement in thousands, balance sheet in millions
"""
import csv
from pathlib import Path

import xlsxwriter

HERE = Path(__file__).parent
Y = [2022, 2023, 2024]
BS = [("Property, plant and equipment", [41200, 43900, 47100]), ("Goodwill", [12500, 12500, 12500]), ("Deferred tax", [2100, 2300, 2650]),
      ("Total non-current assets", None), ("Stocks", [18400, 19900, 21700]), ("Trade debtors", [22600, 24300, 26100]),
      ("Cash at bank and in hand", [9800, 11350, 13280]), ("Prepayments", [1900, 2050, 2200]), ("Total current assets", None), ("Total assets", None),
      ("Trade creditors", [15300, 16200, 17400]), ("Bank overdraft", [4000, 3500, 3000]), ("Accruals", [5200, 5600, 6100]), ("Total current liabilities", None),
      ("Bank loans", [24000, 22500, 21000]), ("Provisions", [1500, 1600, 1750]), ("Total non-current liabilities", None), ("Total liabilities", None),
      ("Share capital", [20000, 20000, 20000]), ("Retained profit", None), ("Total equity", None), ("Total equity and liabilities", None)]


def numbers():
    b = {k: v for k, v in BS if v}
    add = lambda *ks: [sum(b[k][i] for k in ks) for i in range(3)]
    b["Total non-current assets"] = add("Property, plant and equipment", "Goodwill", "Deferred tax")
    b["Total current assets"] = add("Stocks", "Trade debtors", "Cash at bank and in hand", "Prepayments")
    b["Total assets"] = add("Total non-current assets", "Total current assets")
    b["Total current liabilities"] = add("Trade creditors", "Bank overdraft", "Accruals")
    b["Total non-current liabilities"] = add("Bank loans", "Provisions")
    b["Total liabilities"] = add("Total current liabilities", "Total non-current liabilities")
    b["Total equity"] = [a - l for a, l in zip(b["Total assets"], b["Total liabilities"])]
    b["Retained profit"] = [e - 20000 for e in b["Total equity"]]
    b["Total equity and liabilities"] = add("Total liabilities", "Total equity")
    i = {"Turnover": [142000, 151900, 163100], "Cost of sales": [-93700, -99900, -106900]}
    i["Gross profit"] = [a + c for a, c in zip(i["Turnover"], i["Cost of sales"])]
    i["Distribution costs"], i["Administrative expenses"] = [-14200, -15100, -16200], [-22600, -23800, -25300]
    i["Operating profit"] = [sum(i[k][n] for k in ("Gross profit", "Distribution costs", "Administrative expenses")) for n in range(3)]
    i["Finance costs"] = [-1650, -1560, -1450]
    i["Profit before tax"] = [a + c for a, c in zip(i["Operating profit"], i["Finance costs"])]
    i["Taxation"] = [-round(p * 0.24) for p in i["Profit before tax"]]
    i["Profit for the year"] = [a + c for a, c in zip(i["Profit before tax"], i["Taxation"])]
    opening = [8100, 9800, 11350]
    c = {"Profit for the year": i["Profit for the year"], "Depreciation": [3900, 4100, 4400]}
    c["Purchase of property, plant and equipment"], c["Repayment of loans"] = [-6300, -6800, -7600], [-2000, -2000, -2000]
    rise = [b["Retained profit"][n] - b["Retained profit"][n - 1] if n else 5000 for n in range(3)]
    c["Dividends paid"] = [r - p for r, p in zip(rise, i["Profit for the year"])]
    c["Net increase in cash"] = [b["Cash at bank and in hand"][n] - opening[n] for n in range(3)]
    c["Movement in working capital"] = [c["Net increase in cash"][n] - sum(c[k][n] for k in ("Profit for the year", "Depreciation", "Purchase of property, plant and equipment", "Repayment of loans", "Dividends paid")) for n in range(3)]
    c["Net cash from operating activities"] = [c["Profit for the year"][n] + c["Depreciation"][n] + c["Movement in working capital"][n] for n in range(3)]
    c["Net cash used in investing activities"] = c["Purchase of property, plant and equipment"]
    c["Net cash used in financing activities"] = [c["Dividends paid"][n] + c["Repayment of loans"][n] for n in range(3)]
    c["Cash at beginning of year"], c["Cash at end of year"] = opening, b["Cash at bank and in hand"]
    order = ["Profit for the year", "Depreciation", "Movement in working capital", "Net cash from operating activities", "Purchase of property, plant and equipment",
             "Net cash used in investing activities", "Repayment of loans", "Dividends paid", "Net cash used in financing activities", "Net increase in cash",
             "Cash at beginning of year", "Cash at end of year"]
    return {k: list(b[k]) for k, _ in BS}, {k: list(v) for k, v in i.items()}, {k: list(c[k]) for k in order}


def write_xlsx(path, sheets):
    wb = xlsxwriter.Workbook(str(path))
    ws, big, bold = wb.add_worksheet("Accounts"), wb.add_format({"bold": True, "font_size": 14, "align": "center"}), wb.add_format({"bold": True})
    right = wb.add_format({"align": "right"})
    ws.set_column(0, 0, 44); ws.set_column(1, 1, 7); ws.set_column(2, 4, 13)
    ws.merge_range(0, 0, 0, 4, "Maple Ridge Tools Ltd (fictional)", big)
    r = 2
    for title, rows in zip(("Statement of financial position", "Statement of profit or loss", "Statement of cash flows"), sheets):
        ws.merge_range(r, 0, r, 4, title, bold); ws.write(r + 1, 0, "$ thousands"); r += 2
        ws.write(r, 1, "Note")
        for c, y in enumerate(Y, 2):
            ws.write(r, c, f"31 Dec {y}", right)
        r += 1
        for n, (label, vals) in enumerate(rows.items()):
            ws.write(r, 0, label, bold if label.startswith("Total") else None)
            if n % 4 == 0:
                ws.write(r, 1, n // 4 + 3)
            for c, v in enumerate(vals, 2):
                ws.write_string(r, c, f"({abs(v):,})" if v < 0 else f"{v:,}", right)      # typed as text, on purpose
            r += 1
        r += 2
    wb.close()


if __name__ == "__main__":
    b, i, c = numbers()
    write_xlsx(HERE / "maple_ridge_clean.xlsx", (b, i, c))
    b2, i2, c2 = numbers()
    b2["Stocks"][1] = 19090                            # 19,900 keyed as 19,090: two digits swapped
    i2["Administrative expenses"][2] *= -1             # wrong sign
    b2["Total current liabilities"][0] += 500          # a total that no longer adds up
    write_xlsx(HERE / "maple_ridge_errors.xlsx", (b2, i2, c2))
    us = {"Stocks": "Inventories, net", "Trade debtors": "Accounts receivable, net of allowance", "Cash at bank and in hand": "Cash & cash equivalents", "Trade creditors": "Accounts payable",
          "Bank overdraft": "Notes payable to banks", "Bank loans": "Long-term debt, less current portion", "Retained profit": "Retained earnings", "Share capital": "Common stock and paid-in capital",
          "Total equity": "Total shareholders' equity", "Turnover": "Net sales", "Cost of sales": "Cost of goods sold", "Operating profit": "Income from operations", "Finance costs": "Interest expense",
          "Profit before tax": "Earnings before income taxes", "Taxation": "Provision for income taxes", "Profit for the year": "Net earnings"}
    with open(HERE / "maple_ridge_units.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Maple Ridge Tools Ltd (fictional)"])
        for title, rows, div, unit in (("Balance Sheet", b, 1000, "in millions"), ("Income Statement", i, 1, "in thousands"), ("Cash Flow Statement", c, 1, "in thousands")):
            w.writerow([title]); w.writerow([f"($ {unit})"]); w.writerow([""] + [f"FY{y % 100}" for y in reversed(Y)])
            for label, vals in rows.items():
                w.writerow([us.get(label, label)] + [f"{v / div:,.3f}" if div > 1 else f"{v:,}" for v in reversed(vals)])
            w.writerow([])
