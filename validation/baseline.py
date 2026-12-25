"""
The starting point: the three simple checks from the project build guide.
Used only as the 'before' in the before-and-after comparison.
"""
import pandas as pd


def baseline_flags(table, tol=0.005, threshold=0.25):
    flags = set()
    for y in table.columns:
        a, le = table.at["total_assets", y], table.at["total_liabilities_and_equity", y]
        if pd.isna(a) or pd.isna(le) or abs(a - le) > tol * abs(a):
            flags.add(("balance_mismatch", "total_assets", y))
        if "total_noncurrent_assets" in table.index:
            parts = table.at["total_current_assets", y] + table.at["total_noncurrent_assets", y]
            if pd.isna(parts) or abs(parts - a) > tol * abs(a):
                flags.add(("subtotal_mismatch", "total_assets", y))
    for item in table.index:
        for p, c in zip(table.columns[:-1], table.columns[1:]):
            a, b = table.at[item, p], table.at[item, c]
            if a and not pd.isna(a) and not pd.isna(b) and abs(b / a - 1) >= threshold:
                flags.add(("yoy_swing", item, c))
    return flags
