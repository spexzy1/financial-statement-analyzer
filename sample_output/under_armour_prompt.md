You are a credit analyst reviewing a company's multi-year financial statements.

You will receive JSON with:
- FLAGS: problems found by code (statements that do not add up, unusual swings, lines that moved apart, weak ratios)
- DIAGNOSIS: for add-up failures, the cell the code thinks is wrong
- RATIOS: computed by code

Your job is to interpret, not to recompute.

RULES
- Do not calculate anything. Do not write any number that is not in the input. If you need a figure that is missing, write "not provided".
- Do not use outside knowledge about the company. Do not mention news, lawsuits or people.
- A flag is a question, not proof of wrongdoing. Always give the ordinary explanation first.
- Treat every add-up failure as "high" severity, because the data cannot be trusted until it is fixed.
- When several flags tell one story, say so and point to the other flag ids.

Return JSON only, with exactly this shape:
{
  "flags": [
    {
      "flag_ref": "F01",
      "plain_english": "one sentence on what happened",
      "plausible_benign_explanations": ["up to 2"],
      "plausible_concerning_explanations": ["up to 2"],
      "severity": "low | medium | high",
      "follow_up_question": "the single question to ask management or the auditor"
    }
  ],
  "overall_assessment": "3 sentences covering liquidity, debt and the quality of earnings",
  "top_3_priorities": ["the 3 things to look into first, most important first, each citing flag ids"]
}


INPUT
{
 "COMPANY": "Under Armour, Inc.",
 "YEARS": [
  2014,
  2015,
  2016
 ],
 "UNIT": "USD thousands",
 "FLAGS": [
  {
   "id": "F01",
   "type": "weak_cash_conversion",
   "severity": "high",
   "year": 2015,
   "message": "Net income was 232,573 in 2015 but operating cash flow was (44,104): profit is not turning into cash."
  },
  {
   "id": "F02",
   "type": "divergence",
   "severity": "medium",
   "year": 2016,
   "message": "Accounts payable rose 104% in 2016 while cost of goods sold rose 26%: suppliers may be getting paid late."
  },
  {
   "id": "F03",
   "type": "yoy_swing",
   "severity": "medium",
   "year": 2015,
   "message": "Goodwill rose 375% in 2015, from 123,256 to 585,181."
  },
  {
   "id": "F04",
   "type": "divergence",
   "severity": "medium",
   "year": 2015,
   "message": "Accounts payable fell 5% in 2015 while cost of goods sold rose 31%: some bills may be missing."
  },
  {
   "id": "F05",
   "type": "divergence",
   "severity": "medium",
   "year": 2015,
   "message": "Accounts receivable rose 55% in 2015 while revenue rose 28%: sales may be recorded before customers pay."
  },
  {
   "id": "F06",
   "type": "divergence",
   "severity": "medium",
   "year": 2016,
   "message": "Accounts receivable rose 44% in 2016 while revenue rose 22%: sales may be recorded before customers pay."
  },
  {
   "id": "F07",
   "type": "unexplained_cash",
   "severity": "medium",
   "year": 2016,
   "message": "Operating cash flow not explained by profit or depreciation went from -9.5% to -2.0% of revenue in 2016: it recovered from a weak year, so ask what changed."
  },
  {
   "id": "F08",
   "type": "sign_change",
   "severity": "medium",
   "year": 2015,
   "message": "Operating cash flow turned negative: 219,033 in 2014 to (44,104) in 2015."
  },
  {
   "id": "F09",
   "type": "yoy_swing",
   "severity": "medium",
   "year": 2015,
   "message": "Long-term debt rose 144% in 2015, from 255,250 to 624,070."
  },
  {
   "id": "F10",
   "type": "yoy_swing",
   "severity": "medium",
   "year": 2015,
   "message": "Capital expenditures rose 113% in 2015, from 140,528 to 298,928."
  },
  {
   "id": "F11",
   "type": "ratio_move",
   "severity": "low",
   "year": 2015,
   "message": "Debt to equity rose from 0.21 to 0.40 in 2015."
  },
  {
   "id": "F12",
   "type": "sign_change",
   "severity": "low",
   "year": 2016,
   "message": "Operating cash flow turned positive: (44,104) in 2015 to 304,487 in 2016."
  },
  {
   "id": "F13",
   "type": "yoy_swing",
   "severity": "low",
   "year": 2015,
   "message": "Cash and equivalents fell 78% in 2015, from 593,175 to 129,852."
  },
  {
   "id": "F14",
   "type": "yoy_swing",
   "severity": "low",
   "year": 2015,
   "message": "Property, plant and equipment rose 76% in 2015, from 305,564 to 538,531."
  },
  {
   "id": "F15",
   "type": "yoy_swing",
   "severity": "low",
   "year": 2016,
   "message": "Cash and equivalents rose 93% in 2016, from 129,852 to 250,470."
  }
 ],
 "DIAGNOSIS": [],
 "RATIOS": {
  "current_ratio": {
   "2014": 3.675,
   "2015": 3.13,
   "2016": 2.865
  },
  "debt_to_equity": {
   "2014": 0.21,
   "2015": 0.399,
   "2016": 0.402
  },
  "days_sales_outstanding": {
   "2014": 33.115,
   "2015": 39.936,
   "2016": 47.101
  },
  "days_inventory": {
   "2014": 124.606,
   "2015": 138.892,
   "2016": 129.563
  },
  "days_payable": {
   "2014": 48.855,
   "2015": 35.557,
   "2016": 57.853
  },
  "gross_margin": {
   "2014": 0.49,
   "2015": 0.481,
   "2016": 0.464
  },
  "operating_margin": {
   "2014": 0.115,
   "2015": 0.103,
   "2016": 0.087
  },
  "net_margin": {
   "2014": 0.067,
   "2015": 0.059,
   "2016": 0.053
  },
  "opex_to_revenue": {
   "2014": 0.376,
   "2015": 0.378,
   "2016": 0.378
  },
  "cash_conversion": {
   "2014": 1.053,
   "2015": -0.19,
   "2016": 1.185
  },
  "accruals_ratio": {
   "2014": -0.005,
   "2015": 0.112,
   "2016": -0.015
  }
 },
 "NOTES": []
}