"""
Measure how well the tool works.

    python validation/run_validation.py           # test on the 9 held-out companies
    python validation/run_validation.py --tune    # search thresholds on the 9 tuning companies

Rules that keep the result honest:
  * Thresholds are chosen on the tuning companies only. The held-out companies are used once, for the result.
  * "Caught" means a flag that was NOT there on the clean file, naming the changed line in the changed year
    (or any new failed add-up check).
  * Every held-out trial goes through a real Excel file, so parsing mistakes count against the tool.
"""
import argparse
import copy
import csv
import itertools
import random
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(Path(__file__).parent))

from analyzer.checks import analyze, load_thresholds, trend_checks
from analyzer.parser import load
from baseline import baseline_flags
from inject_errors import DISGUISED_TYPES, SLIP_TYPES, plant_disguised, plant_slip, save

SEED, DRAWS, SIZES = 2026, 5, (0.02, 0.05, 0.10)


def split():
    """Random 9 / 9 split, fixed by the seed before any tuning was done."""
    files = sorted((ROOT / "data" / "sec").glob("*.xlsx"))
    names = [f.stem for f in files]
    random.Random(SEED).shuffle(names)
    half = len(names) // 2
    pick = lambda group: {n: load(ROOT / "data" / "sec" / f"{n}.xlsx") for n in sorted(group)}
    return pick(names[:half]), pick(names[half:])


def signature(flags):
    return {(f["type"], tuple(f["items"]), f["year"]) for f in flags}


def is_caught(flags, clean_signature, truth):
    """Returns 'adds up' if a new integrity flag appeared, 'trend' if a new trend flag names the line, else None."""
    new = [f for f in flags if (f["type"], tuple(f["items"]), f["year"]) not in clean_signature]
    if any(f["group"] == "integrity" for f in new):
        return "integrity"
    # A change in one year also shows up in the next year's growth, so the following year counts too
    years = truth["years"] | {y + 1 for y in truth["years"]}
    if any(set(f["items"]) & truth["items"] and f["year"] in years for f in new):
        return "trend"
    return None


def try_setting(setting):
    """Score one set of thresholds on the tuning companies: (share caught, flags per company-year)."""
    pct, gap, excess, ox, shift, cash = setting
    th = copy.deepcopy(load_thresholds())
    th["swing"].update(default_pct=pct)
    th["divergence"].update(gap_pct=gap, min_excess=excess)
    th["quality"].update(opex_ratio_move=ox, debt_shift=shift, unexplained_cash=cash)
    signatures, flags, years = [], 0, 0
    for s in CLEAN:
        f = trend_checks(s.table, th)
        signatures.append(signature(f)); flags += len(f); years += len(s.years) - 1
    hits = sum(is_caught(trend_checks(st.table, th), signatures[i], truth) is not None for i, st, truth in PLANTED)
    return (hits / len(PLANTED), flags / years) + setting


CLEAN, PLANTED = [], []


def tune():
    from multiprocessing import get_context
    tuning, _ = split()
    print("Tuning companies:", ", ".join(tuning))
    CLEAN.extend(tuning.values())
    PLANTED.extend((i, *out) for i, s in enumerate(CLEAN) for k in DISGUISED_TYPES for size in SIZES
                   if (out := plant_disguised(s, k, size)))
    print(len(PLANTED), "disguised entries on the tuning companies")
    grid = list(itertools.product((0.35, 0.50), (0.20, 0.25), (0.01, 0.02), (0.02, 0.03),
                                  (0.05, 0.10, 0.20, 0.30), (0.03, 0.05, 0.08, 0.10, 0.15)))
    with get_context("fork").Pool() as pool:
        rows = pool.map(try_setting, grid, chunksize=4)
    keep = sorted((r for r in rows if r[1] <= 5.0), key=lambda r: (-r[0], r[1]))
    text = ["Rule: catch the most disguised entries, with at most 5 flags to review per company-year.",
            f"Settings tried: {len(rows)}. Within the limit: {len(keep)}. Best first:",
            "caught  flags/yr  swing   gap    excess  opex   debt   cash"]
    text += [f"{r[0]:6.1%}  {r[1]:7.2f}  " + "  ".join(f"{x:5.3f}" for x in r[2:]) for r in keep[:8]]
    print("\n".join(text))
    (ROOT / "validation" / "tuning_latest.txt").write_text("\n".join(text) + "\n")


def evaluate():
    _, held_out = split()
    th, log = load_thresholds(), []
    tmp = Path(tempfile.mkdtemp())
    print("Held-out companies:", ", ".join(held_out))
    clean = {}
    checks = false_alarms = trend = years = base_flags = 0
    for name, s in held_out.items():
        r = analyze(s, th)
        clean[name] = (signature(r["flags"]), baseline_flags(s.table))
        integrity = [f for f in r["flags"] if f["group"] == "integrity"]
        checks += r["checks_run"]; false_alarms += len(integrity)
        trend += len(r["flags"]) - len(integrity); years += len(s.years) - 1
        base_flags += len(clean[name][1])

    seen = set()

    def trial(name, group, kind, size, out):
        changed, truth = out
        same = (name, kind, size, truth["label"], tuple(truth["years"]), truth["new"])
        if same in seen:                               # the random draw repeated an earlier trial
            return
        seen.add(same)
        path = tmp / "trial.xlsx"
        save(changed, path)
        st = load(path)
        r = analyze(st, th)
        how = is_caught(r["flags"], clean[name][0], truth)
        years_ = truth["years"] | {y + 1 for y in truth["years"]}
        new_base = baseline_flags(st.table) - clean[name][1]
        base = any(k != "yoy_swing" or (item in truth["items"] and y in years_) for k, item, y in new_base)
        first = r["diagnosis"][0] if r["diagnosis"] else None
        right = bool(first and first["item"] in truth["items"] and first["year"] in truth["years"])
        log.append({"company": name, "group": group, "error_type": kind, "size_pct_of_revenue": size,
                    "line": truth["label"], "year": max(truth["years"]), "original": truth["old"], "planted": truth["new"],
                    "caught": "yes" if how else "no", "caught_by": how or "", "simple_checks_caught": "yes" if base else "no",
                    "add_up_check_failed": "yes" if r["checks_failed"] else "no",
                    "right_cell_named": "yes" if right else "no"})

    for name, s in held_out.items():
        for kind in SLIP_TYPES:
            for d in range(DRAWS):
                out = plant_slip(s, kind, random.Random(f"{SEED}-{name}-{kind}-{d}"))
                if out:
                    trial(name, "slip", kind, "", out)
        for kind in DISGUISED_TYPES:
            for size in SIZES:
                out = plant_disguised(s, kind, size)
                if out:
                    trial(name, "disguised", kind, int(size * 100), out)

    with open(ROOT / "validation" / "results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(log[0])); w.writeheader(); w.writerows(log)

    rate = lambda rows, col="caught": f"{sum(r[col] == 'yes' for r in rows)}/{len(rows)} ({sum(r[col] == 'yes' for r in rows) / len(rows):.1%})" if rows else "n/a"
    lines = []
    say = lambda t="": (print(t), lines.append(t))
    say("CLEAN FILES (held-out, as filed with the SEC)")
    say(f"  Add-up checks run: {checks}. False alarms: {false_alarms} ({false_alarms / checks:.2%}).")
    say(f"  Trend flags to review: {trend} over {years} company-years ({trend / years:.1f} each). Simple checks: {base_flags} ({base_flags / years:.1f} each).")
    for group, kinds in (("slip", SLIP_TYPES), ("disguised", DISGUISED_TYPES)):
        rows = [r for r in log if r["group"] == group]
        say(f"\n{'ONE WRONG CELL' if group == 'slip' else 'DISGUISED (all totals still add up)'}: tool caught {rate(rows)}, simple checks {rate(rows, 'simple_checks_caught')}")
        for k in kinds:
            sub = [r for r in rows if r["error_type"] == k]
            say(f"  {k:30} tool {rate(sub):>16}   simple {rate(sub, 'simple_checks_caught'):>16}")
        if group == "slip":
            located = [r for r in rows if r["add_up_check_failed"] == "yes"]
            say(f"  When an add-up check failed, the first suggestion was the right cell: {rate(located, 'right_cell_named')}")
        else:
            for size in SIZES:
                say(f"  size {size:.0%} of revenue: {rate([r for r in rows if r['size_pct_of_revenue'] == int(size * 100)])}")
    (ROOT / "validation" / "results.txt").write_text("\n".join(lines) + "\n")
    return log


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tune", action="store_true")
    tune() if ap.parse_args().tune else evaluate()
