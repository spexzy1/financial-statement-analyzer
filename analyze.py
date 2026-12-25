"""
Financial Statement Analyzer

    python analyze.py data/cases/Under_Armour_FY2014-2016.xlsx

Reads a multi-year statement (Excel or CSV), checks that it adds up, finds the likely wrong cell,
flags unusual trends, and writes an Excel report. Claude explains the flags; Python does all the math.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import llm
from analyzer import offline
from analyzer.checks import analyze, load_thresholds
from analyzer.parser import load
from analyzer.report import print_report, write_excel
from analyzer.taxonomy import NAME


def show_mapping(st):
    print(f"\nHow the lines in {st.name} were read. Lines without a matching rule were placed by position:")
    for l in st.lines:
        mark = {"label": " ", "position": "?", "claude": "*", "ignored": "-"}[l.how]
        print(f"  {mark} {l.statement}  {l.label[:58]:58} -> {NAME.get(l.key, '(not used)')}")
    print("  ? = placed by position   * = placed by Claude   - = not used")


def main():
    ap = argparse.ArgumentParser(description="Check a multi-year financial statement for errors and unusual trends.")
    ap.add_argument("file", help="Excel or CSV file with a balance sheet, income statement and cash flow")
    ap.add_argument("--out", help="where to save the Excel report (default: outputs/<file>_report.xlsx)")
    ap.add_argument("--yes", action="store_true", help="skip the question that confirms the label mapping")
    ap.add_argument("--offline", action="store_true", help="do not call Claude, use the built-in wording")
    ap.add_argument("--ai-labels", action="store_true", help="let Claude place labels the rules do not know")
    ap.add_argument("--prompt-out", metavar="FILE", help="save a prompt to paste into claude.ai (no API key needed)")
    ap.add_argument("--reply", metavar="FILE", help="use a saved JSON reply from Claude")
    ap.add_argument("--config", help="use a different thresholds file")
    a = ap.parse_args()

    has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    if a.ai_labels and not has_key:
        sys.exit("--ai-labels needs ANTHROPIC_API_KEY to be set.")
    try:
        st = load(a.file, llm.map_labels if a.ai_labels else None)
    except (ValueError, FileNotFoundError) as e:
        sys.exit(f"Could not read {a.file}: {e}")

    # A silent mapping mistake is worse than an error, so a person confirms it
    if not a.yes and sys.stdin.isatty():
        show_mapping(st)
        if input("\nDoes this look right? [y/n] ").strip().lower() not in ("y", "yes", ""):
            sys.exit("Stopped. Add the label to RULES in analyzer/taxonomy.py, or rename it in the file.")

    result = analyze(st, load_thresholds(a.config) if a.config else None)
    if a.prompt_out:
        llm.write_prompt(st, result, a.prompt_out)
        print(f"Prompt saved to {a.prompt_out}. Paste it into claude.ai, save the JSON answer, then run again with --reply.")

    reply = None
    if a.reply:
        try:
            reply = llm.check_reply(llm.parse_json(Path(a.reply).read_text(encoding="utf-8")), llm.build_payload(st, result))
        except (ValueError, FileNotFoundError, json.JSONDecodeError) as e:
            sys.exit(f"Could not use {a.reply}: {e}")
        reply["source"] = "Claude, from a saved reply"
    elif has_key and not a.offline and result["flags"]:
        try:
            reply = llm.interpret(st, result)
            reply["source"] = f"Claude ({llm.MODEL})"
        except Exception as e:                                # network, key or format problem: keep going
            print(f"Claude was not available ({type(e).__name__}: {str(e)[:160]}). Using the built-in wording.")
    reply = reply or offline.interpret(st, result)

    print_report(st, result, reply)
    out = Path(a.out or Path("outputs") / f"{Path(a.file).stem}_report.xlsx")
    out.parent.mkdir(parents=True, exist_ok=True)
    write_excel(out, st, result, reply)
    print(f"\nExcel report saved to {out}")


if __name__ == "__main__":
    main()
