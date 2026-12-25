# Financial Statement Analyzer

A command-line tool that checks a multi-year financial statement before anyone relies on it. It reads a messy Excel or CSV file, tests whether the statements add up, names the cell that is probably wrong, flags unusual trends, and writes an Excel report. **Python does all the math. Claude only explains the results.**

![Summary sheet for Under Armour](images/under_armour_summary.png)

## Results

Tested on 9 companies the thresholds were never tuned on (Boeing, Alphabet, Coca-Cola, Lyft, Mastercard, Microsoft, Nvidia, Sprouts, Tesla), five years each, by planting known errors in their real SEC figures.

| Test | This tool | Simple checks* |
|---|---|---|
| One wrong cell (408 trials) | **100%** caught | 42% |
| Disguised entry, all totals still add up (101 trials) | **68%** caught | 55% |
| False alarms on clean filings (781 add-up checks) | **0** | 0 (2 rules only) |
| Trend flags to review per company-year | **4.1** | 17.4 |

*Simple checks: balance sheet balances within 0.5%, plus a flag for any line that moves 25% in a year.

**How to read this.** The 100% is mostly arithmetic: in a complete statement, any single wrong cell breaks a sum. The more useful part is that the tool named the right cell first in 390 of 408 cases (96%). The disguised entries are the hard test, because both sides were changed the way a real journal entry would. All results, including every miss, are in [`validation/results.xlsx`](validation/results.xlsx) (with PivotTables).

| Disguised entry | Caught |
|---|---|
| Expenses booked as assets | 12 of 12 |
| Inflated inventory | 14 of 15 |
| Fake sales | 22 of 24 |
| Bills not recorded | 9 of 11 |
| Loan shown as operating cash | 12 of 27 |
| Short-term debt shown as long-term | **0 of 12** |

## Case study: Under Armour, 2014 to 2016

In 2021 the SEC charged Under Armour with failing to disclose that it had pulled forward about $408 million of orders over six quarters, starting in the third quarter of 2015 ([press release](https://www.sec.gov/news/press-release/2021-78), [order](https://www.sec.gov/files/litigation/admin/2021/33-10940.pdf)). The company settled without admitting or denying the findings. The case was about disclosure.

Using only the annual statements, with thresholds tuned on other companies, the tool flagged:

- Receivables up 55% against revenue up 28% in 2015, and up 44% against 22% in 2016
- A 2015 profit of $233 million with operating cash flow of minus $44 million
- Days sales outstanding rising from 33 to 47 in two years

These are questions a reviewer would ask, not proof. Annual figures alone cannot show a pull-forward.

A second case, Super Micro Computer (fiscal 2022 to 2024), is in `data/cases`. Its auditor resigned in October 2024. A special committee of the board later [reported](https://www.businesswire.com/news/home/20241202905643/en) no evidence of misconduct and no expected restatement. The tool's top flag is fiscal 2024 net income of $1.15 billion against operating cash flow of minus $2.49 billion.

## Run it

Needs Python 3.11 or newer.

```bash
pip install -r requirements.txt
python analyze.py data/practice/maple_ridge_errors.xlsx     # a made-up company with 3 planted mistakes
python -m pytest                                            # 56 tests
```

The tool shows how it read each label and asks you to confirm. The report is saved in `outputs/`.

![Three planted mistakes marked in red](images/error_report_statements.png)

**Claude explanations** are optional:

```bash
# With an API key (set ANTHROPIC_API_KEY first)
python analyze.py data/cases/Under_Armour_FY2014-2016.xlsx

# Without a key: paste the prompt into claude.ai, save the JSON answer, load it back
python analyze.py data/cases/Under_Armour_FY2014-2016.xlsx --prompt-out prompt.md
python analyze.py data/cases/Under_Armour_FY2014-2016.xlsx --reply reply.json
```

**Get another company** from SEC EDGAR: `python fetch_edgar.py AAPL --email you@example.com`

## How it works

```
Excel / CSV -> parser.py -> checks.py -> llm.py -> report.py -> terminal + Excel
```

1. **Read** (`analyzer/parser.py`). Finds the years, units and statements, then maps each label to a standard name ("Trade debtors" and "Accounts receivable, net" are the same line). If no rule fits, it uses the line's position: anything printed above "Total current assets" is a current asset.
2. **Check** (`analyzer/checks.py`). Writes every add-up rule as an equation. A wrong cell breaks every equation it is in, by a matching amount, so the tool looks for the one cell whose correction clears the failures. It also recognizes typical slips: swapped digits, a wrong sign, off by 1,000, last year's number repeated.
3. **Flag trends.** A move must be large in percent, large in money, and not explained by sales growth. The most useful checks compare lines that should move together, such as receivables and revenue.
4. **Explain** (`llm.py`). Claude receives only flags and ratios, never the spreadsheet. Its reply is scanned for any number that was not in the input, and the report shows a warning if one appears.
5. **Report** (`analyzer/report.py`). An Excel workbook with live formulas for every check and ratio, and a real PivotTable of flags.

All thresholds are in [`config/thresholds.toml`](config/thresholds.toml).

## How the test was kept honest

- 18 companies were split at random, 9 for tuning and 9 held out, before any tuning.
- Thresholds were picked by a fixed rule: catch the most disguised entries with at most 5 flags to review per company-year. The searches are in [`validation/tuning_log.txt`](validation/tuning_log.txt).
- The held-out companies were run in two rounds. Round one caught 56% of disguised entries. The tuning companies showed the same two blind spots, so two checks were added and tuned on those companies only. Round two caught 68%.
- "Caught" means a new flag that names the changed line, or a new failed add-up check. Flags already present on the clean file do not count.

- One caveat: the general design of the trend checks (for example, ignoring moves that keep pace with sales) was shaped while looking at how many flags all 18 companies produced. Only the thresholds are strictly out-of-sample.

Repeat it with `python validation/run_validation.py`.

## Limitations

- **It misses short-term debt moved to long-term** (0 of 12). Annual totals look like an ordinary refinancing. The fix is the debt maturity note, which this tool does not read.
- **The SEC files group small lines.** EDGAR provides the main lines, so the rest of each section is one "All other" row, worked out as total minus lines shown. Those sections add up by construction, so the zero-false-alarm result is partly built in. The tuning files had one false alarm: Marvell changed its rounding between two filings. The two case studies use the full printed statements.
- **Planted errors are not real fraud.** Disguised entries were posted in the latest year at 2%, 5% and 10% of revenue.
- **Not for banks, insurers or real estate trusts**, which do not split current from non-current items.
- If a total misses the sum of its lines in every year, the tool assumes the file leaves lines out, and notes it instead of flagging it.

**Next steps:** read quarterly data (a pull-forward shows up within quarters), add the debt maturity table, and set thresholds by industry.

## Data

- **18 companies:** SEC EDGAR XBRL company facts, as recorded between March and November 2026 in the test files of the open-source [edgartools](https://github.com/dgunning/edgartools) project (MIT license). Each year comes from that year's own 10-K. Every file has a Source sheet with tags and accession numbers.
- **Under Armour and Super Micro:** copied from the financial statements in their 10-K filings on SEC.gov, December 2026. Links are on each Source sheet.
- **Maple Ridge Tools:** made up.

The sample Claude text in `sample_output/` was written by Claude in a chat from the exported prompt, then loaded with `--reply`. The code was also developed with help from Claude.

*Educational project. Not investment advice.*
