"""
Built-in explanations, used when there is no Claude reply. Plain rules: one entry per type of flag.
"""
TEXT = {
    # type: (ordinary explanation, worrying explanation, question)
    "does_not_add_up": ("A typing or copy mistake in one cell", "A figure was changed without updating the total", "Which figure is right according to the source filing?"),
    "balance_mismatch": ("A typing or copy mistake in one cell", "A figure was changed on one side only", "Can you share the signed balance sheet so the two totals can be compared?"),
    "net_income_mismatch": ("One statement uses profit before minority interest", "The two statements come from different versions", "Which version of net income is final?"),
    "cash_rollforward": ("Prior-year cash was restated or reclassified", "Cash was changed after the year was closed", "Was last year's closing cash restated, and why?"),
    "cash_mismatch": ("A different definition of cash on each statement", "Cash is overstated on the balance sheet", "Can you reconcile cash to the bank statements?"),
    "missing_value": ("The cell was skipped when the file was prepared", "The figure was left out on purpose", "What is the missing figure?"),
    "impossible_sign": ("A sign was keyed in wrong", "An offsetting entry was hidden in this line", "What explains a negative balance here?"),
    "unusual_sign": ("A refund or sale was netted in this line", "The line was misclassified", "What was the inflow?"),
    "divergence": ("Change in customer, product or supplier mix", "Timing of sales or costs was moved between years", "Can you share an aging or turnover schedule for this balance?"),
    "weak_cash_conversion": ("Growth tied up cash in receivables and inventory", "Profit was recorded before it was earned", "What are the main items between net income and operating cash flow?"),
    "high_accruals": ("Fast growth or one-off non-cash gains", "Aggressive estimates", "Which accruals changed the most, and who approved them?"),
    "unexplained_cash": ("Customers paid earlier or suppliers were paid later", "Borrowing was counted as operating cash", "Which working capital items produced the extra cash?"),
    "debt_shift": ("Debt was refinanced for a longer term", "Debt due within a year is shown as long-term", "Can you share the debt maturity schedule and the refinancing agreement?"),
    "equity_rollforward": ("Share retirements or an accounting change", "Items were booked straight to equity", "Can you share the statement of changes in equity?"),
    "negative_equity": ("Large buybacks over many years", "Accumulated losses", "How will upcoming debt be repaid or refinanced?"),
    "sign_change": ("A one-off gain or charge", "The core business weakened", "What would the figure be without one-off items?"),
    "ratio_move": ("Change in business mix or prices", "Costs were moved between lines or years", "What drove the change, split by price, volume and mix?"),
    "yoy_swing": ("An acquisition, financing or planned investment", "A misclassification or cut-off error", "What single event explains most of this move?"),
}


def interpret(statement, result, limit=15):
    flags = [{"flag_ref": f["id"], "plain_english": f["message"], "plausible_benign_explanations": [TEXT[f["type"]][0]],
              "plausible_concerning_explanations": [TEXT[f["type"]][1]], "severity": f["severity"],
              "follow_up_question": TEXT[f["type"]][2]} for f in result["flags"][:limit]]
    failed = result["checks_failed"]
    top = [d["message"] for d in result["diagnosis"]][:3]
    top += [f"{f['id']}: {f['message']}" for f in result["flags"] if f["group"] == "trend" or not result["diagnosis"]][:3 - len(top)]
    if failed:
        overall = f"{failed} of {result['checks_run']} add-up checks failed, so fix the data before relying on any ratio."
    else:
        overall = f"All {result['checks_run']} add-up checks passed, so the statements are internally consistent."
        overall += " The flags are questions about the business, not errors." if flags else " No unusual trends were found."
    return {"flags": flags, "overall_assessment": overall, "top_3_priorities": top, "warnings": [], "source": "Built-in wording, no AI used"}
