"""
The shared vocabulary.

Companies label the same line differently ("Trade receivables", "Debtors",
"Accounts receivable, net"). Everything is mapped to the standard names below,
so the checks only ever deal with one set of names.
"""
import re

# key -> (statement, display name)
ITEMS = {
    # Balance sheet: assets
    "cash": ("BS", "Cash and equivalents"),
    "st_investments": ("BS", "Short-term investments"),
    "receivables": ("BS", "Accounts receivable"),
    "inventories": ("BS", "Inventories"),
    "other_current_assets": ("BS", "Other current assets"),
    "total_current_assets": ("BS", "Total current assets"),
    "ppe": ("BS", "Property, plant and equipment"),
    "goodwill": ("BS", "Goodwill"),
    "intangibles": ("BS", "Intangible assets"),
    "other_noncurrent_assets": ("BS", "Other non-current assets"),
    "total_noncurrent_assets": ("BS", "Total non-current assets"),
    "total_assets": ("BS", "Total assets"),
    # Balance sheet: liabilities and equity
    "payables": ("BS", "Accounts payable"),
    "short_term_debt": ("BS", "Short-term debt"),
    "other_current_liabilities": ("BS", "Other current liabilities"),
    "total_current_liabilities": ("BS", "Total current liabilities"),
    "long_term_debt": ("BS", "Long-term debt"),
    "other_noncurrent_liabilities": ("BS", "Other non-current liabilities"),
    "total_noncurrent_liabilities": ("BS", "Total non-current liabilities"),
    "total_liabilities": ("BS", "Total liabilities"),
    "mezzanine": ("BS", "Redeemable / mezzanine equity"),
    "retained_earnings": ("BS", "Retained earnings"),
    "other_equity": ("BS", "Other equity"),
    "noncontrolling": ("BS", "Non-controlling interest"),
    "total_equity": ("BS", "Total equity"),
    "total_liabilities_and_equity": ("BS", "Total liabilities and equity"),
    # Income statement
    "revenue": ("IS", "Revenue"),
    "cogs": ("IS", "Cost of goods sold"),
    "gross_profit": ("IS", "Gross profit"),
    "opex_detail": ("IS", "Operating expense lines"),
    "opex": ("IS", "Total operating expenses"),
    "operating_income": ("IS", "Operating income"),
    "nonoperating": ("IS", "Non-operating items"),
    "pretax_income": ("IS", "Income before tax"),
    "tax": ("IS", "Income tax expense"),
    "after_tax_other": ("IS", "Other after-tax items"),
    "net_income": ("IS", "Net income"),
    # Cash flow statement (signed the way it is printed: outflows are negative)
    "cf_net_income": ("CF", "Net income (cash flow statement)"),
    "depreciation": ("CF", "Depreciation and amortization"),
    "other_operating_cf": ("CF", "Other operating cash items"),
    "op_cash_flow": ("CF", "Operating cash flow"),
    "capex": ("CF", "Capital expenditures"),
    "other_investing_cf": ("CF", "Other investing cash items"),
    "investing_cash_flow": ("CF", "Investing cash flow"),
    "dividends": ("CF", "Dividends paid"),
    "buybacks": ("CF", "Share repurchases"),
    "other_financing_cf": ("CF", "Other financing cash items"),
    "financing_cash_flow": ("CF", "Financing cash flow"),
    "fx_effect": ("CF", "Exchange rate effect on cash"),
    "net_change_cash": ("CF", "Net change in cash"),
    "opening_cash": ("CF", "Cash at start of year"),
    "closing_cash": ("CF", "Cash at end of year"),
}
STATEMENT = {k: v[0] for k, v in ITEMS.items()}
NAME = {k: v[1] for k, v in ITEMS.items()}

# How statements add up. total -> {component: sign}
FOOTING = {
    "total_current_assets": {"cash": 1, "st_investments": 1, "receivables": 1,
                             "inventories": 1, "other_current_assets": 1},
    "total_noncurrent_assets": {"ppe": 1, "goodwill": 1, "intangibles": 1,
                                "other_noncurrent_assets": 1},
    "total_assets": {"total_current_assets": 1, "total_noncurrent_assets": 1},
    "total_current_liabilities": {"payables": 1, "short_term_debt": 1,
                                  "other_current_liabilities": 1},
    "total_noncurrent_liabilities": {"long_term_debt": 1, "other_noncurrent_liabilities": 1},
    "total_liabilities": {"total_current_liabilities": 1, "total_noncurrent_liabilities": 1},
    "total_equity": {"retained_earnings": 1, "other_equity": 1, "noncontrolling": 1},
    "total_liabilities_and_equity": {"total_liabilities": 1, "mezzanine": 1, "total_equity": 1},
    "gross_profit": {"revenue": 1, "cogs": -1},
    "opex": {"opex_detail": 1},
    "operating_income": {"gross_profit": 1, "opex": -1},
    "pretax_income": {"operating_income": 1, "nonoperating": 1},
    "net_income": {"pretax_income": 1, "tax": -1, "after_tax_other": 1},
    "op_cash_flow": {"cf_net_income": 1, "depreciation": 1, "other_operating_cf": 1},
    "investing_cash_flow": {"capex": 1, "other_investing_cf": 1},
    "financing_cash_flow": {"dividends": 1, "buybacks": 1, "other_financing_cf": 1},
    "net_change_cash": {"op_cash_flow": 1, "investing_cash_flow": 1,
                        "financing_cash_flow": 1, "fx_effect": 1},
    "closing_cash": {"opening_cash": 1, "net_change_cash": 1},
}

_EQ = r"(stockholders|shareholders|shareowners|members|owners)"

# Label rules, tried in order. First match wins. Labels are cleaned first (see clean()).
RULES = {
    "BS": [
        ("total_liabilities_and_equity",
         rf"^(total )?(liabilities|equity)( redeemable.*)?( and|,).*(equity|liabilities|deficit)( total)?$"),
        ("total_noncurrent_assets", r"^total (non current|noncurrent|fixed|long term) assets|^assets noncurrent"),
        ("total_current_assets", r"^total current assets|^assets current"),
        ("total_noncurrent_liabilities", r"^total (non current|noncurrent|long term) liabilities|^liabilities noncurrent"),
        ("total_current_liabilities", r"^total current liabilities|^liabilities current|^creditors due within"),
        ("total_assets", r"^(total )?assets( total)?$"),
        ("total_liabilities", r"^(total )?liabilities( total)?$"),
        ("mezzanine", r"redeemable|temporary equity|mezzanine"),
        ("total_equity", rf"^{_EQ} equity including"),
        ("noncontrolling", r"^(total )?(non controlling|noncontrolling|minority) interests?|attributable to (non controlling|noncontrolling)"),
        ("total_equity", rf"^total .*(equity|deficit|deficiency)$|{_EQ} (equity|deficit)( deficit)? (including|attributable)|^total equity|^{_EQ} equity( total)?$|^{_EQ} (deficit|equity deficit)$"),
        ("receivables", r"receivable|^debtors|^trade debtors"),
        ("payables", r"accounts payable|trade payable|^trade creditors|^payables$"),
        ("cash", r"^cash\b|^cash$"),
        ("st_investments", r"marketable securities|short term investments?|short term deposits"),
        ("inventories", r"^(total )?(merchandise )?(inventor|stocks?$|stock in trade)"),
        ("ppe", r"^(net )?(property|plant|pp ?e\b|tangible (fixed )?assets|fixed assets)"),
        ("goodwill", r"^goodwill( net)?$"),
        ("intangibles", r"intangible"),
        ("_debt", r"\bdebt|borrowing|term loans?|\bloans?\b|convertible notes|senior notes|notes payable|lines? of credit|revolving credit|bank overdraft|commercial paper|bonds payable"),
        ("retained_earnings", r"retained (earnings|profit|deficit)|accumulated (deficit|earnings)|reinvested earnings|profit and loss (account|reserve)"),
        ("_equity_other", r"common stock|ordinary shares|share capital|paid in capital|share premium|treasury|comprehensive (income|loss)|preferred stock|reserves?$"),
    ],
    "IS": [
        ("net_income", r"^net (income|earnings|profit|loss).*including portion"),
        ("_ignore", r"per share|per common share|weighted average|shares outstanding|^basic|^diluted|dividends? declared"),
        ("_parent_income", r"(net|profit|income|loss|earnings).*(attributable|available) to (?!non)(?!.*minority)"),
        ("_ignore", r"attributable to (non controlling|noncontrolling|minority)|^less .*(noncontrolling|minority)"),
        ("gross_profit", r"^(total )?gross (profit|margin|loss)"),
        ("pretax_income", r"(income|loss|earnings|profit).*before.*tax"),
        ("operating_income", r"^(total )?(operating (income|profit|loss|earnings)|(income|loss|earnings|profit).* from operations)"),
        ("opex", r"^total (operating )?expenses|^total operating (costs|expenses)|^operating expenses( total)?$"),
        ("revenue", r"^(total |net )*(revenues?|sales|turnover)( net)?$|^net sales|^net revenue|^total (net )?(revenue|sales)|^revenue from contract"),
        ("cogs", r"^(total )?costs? of (goods|sales|revenue|product|merchandise)|^cogs$|^merchandise costs"),
        ("tax", r"income tax|tax(es)? (expense|provision|on)|provision for (income )?tax|^taxation|^tax$"),
        ("net_income", r"^(consolidated )?net (income|earnings|loss|profit)|^profit (loss )?(for|after)|^(profit|loss) for the"),
    ],
    "CF": [
        ("_supplemental", r"^cash paid|non ?cash|supplemental"),
        ("op_cash_flow", r"net cash.*operating|^cash (generated )?(from|provided by|used in).*operati(ng|ons)|^operating cash flow"),
        ("investing_cash_flow", r"net cash.*investing|^cash (from|used in|provided by).*investing"),
        ("financing_cash_flow", r"net cash.*financing|^cash (from|used in|provided by).*financing"),
        ("net_change_cash", r"^(net )?(increase|decrease|change).*(cash)|cash.*period increase"),
        ("fx_effect", r"exchange rate.*cash|foreign (currency|exchange).*on cash|exchange rate effect"),
        ("opening_cash", r"\b(beginning|start|opening)\b"),
        ("closing_cash", r"\bend of\b|\bclosing\b|\bending\b|^cash cash equivalents.*restricted cash( equivalents)?$"),
        ("cf_net_income", r"^(consolidated )?net (income|earnings|loss|profit)|^profit (loss )?(for|after)"),
        ("depreciation", r"^depreciation|^amorti[sz]ation and depreciation"),
        ("capex", r"(purchases?|payments?|additions?|acquisitions?) .*(property|plant|equipment|productive)|^capital expenditures?"),
        ("dividends", r"dividends?"),
        ("buybacks", r"repurchases?|buy ?backs?|purchases? of treasury"),
    ],
}
RULES = {s: [(k, re.compile(p)) for k, p in rules] for s, rules in RULES.items()}


def clean(label):
    """Lowercase, drop note references, brackets and punctuation."""
    s = str(label).lower().replace("’", "'").replace("'s", "s").replace("s'", "s").replace("&", " and ")
    s = re.sub(r"\((see )?note.*?\)|\(note.*?\)", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def match_label(statement, label):
    """Return the standard key for a label, or None if no rule fits."""
    text = clean(label)
    for key, pattern in RULES[statement]:
        if pattern.search(text):
            return key
    return None
