"""Rebalance page report: the task sent to the mutual fund advisor.

The advisor already has the full portfolio context (holdings with portfolio and
category, allocation vs target, FIFO tax lots, the MF Portfolio Analysis page)
and its read-only tools, so the task only says what to produce.
"""

# Room for Claude's thinking plus the JSON report (39 funds plus a long explanation).
# Only tokens actually generated are billed; a reply that hits this limit is cut off.
REPORT_MAX_TOKENS = 32000

FUND_ACTIONS       = ("HOLD", "SWITCH", "EXIT", "ADD", "REDUCE")
ALLOCATION_ACTIONS = ("INCREASE", "DECREASE", "MAINTAIN")
URGENCIES          = ("high", "medium", "low")
DEFAULT_FUND_ACTION, DEFAULT_ALLOCATION_ACTION, DEFAULT_URGENCY = "HOLD", "MAINTAIN", "medium"
DEFAULT_CONFIDENCE = 50


class RebalanceMessages:
    NO_JSON   = "The advisor's reply did not contain a JSON report."
    BAD_JSON  = "The advisor's report could not be read as JSON: {error}"
    CUT_OFF   = ("The advisor's report was cut off before it finished (output limit of {limit} tokens). "
                 "Run the analysis again; if it keeps happening, raise REPORT_MAX_TOKENS in "
                 "constants/rebalancing.py.")

REBALANCE_TASK = """Write a full rebalancing report for this mutual fund portfolio, using the
portfolio context and, where useful, your tools. For this request only, ignore the plain-text
formatting rules: reply with one JSON object and nothing else.

=== YOUR TASK ===
Respond ONLY with a valid JSON object. No preamble, no markdown, no explanation outside JSON.

{
  "confidence_score": <integer 0-100>,
  "executive_summary": "<2-3 sentence summary of the portfolio's biggest issues>",
  "key_issues": [
    "<issue 1>",
    "<issue 2>",
    "<issue 3>",
    "<issue 4>",
    "<issue 5>"
  ],
  "fund_recommendations": [
    {
      "action": "<HOLD|SWITCH|EXIT|ADD|REDUCE>",
      "fund_name": "<exact fund name from holdings>",
      "folio": "<folio number as a string, or null>",
      "reason": "<specific reason>",
      "urgency": "<high|medium|low>",
      "tax_note": "<tax implication or null>",
      "switch_to": "<target fund name if SWITCH else null>"
    }
  ],
  "allocation_actions": [
    {
      "asset_class": "<Equity|Debt|Gold|International|Other>",
      "current_pct": <float>,
      "target_pct": <float>,
      "gap_pct": <float>,
      "action": "<INCREASE|DECREASE|MAINTAIN>",
      "how": "<specific actionable instruction>"
    }
  ],
  "advisor_explanation": "<3-5 paragraph plain English explanation as a fee-only advisor would write it. Be specific about which funds to exit, which to keep, and why. Address tax implications. Give a clear action priority order.>"
}

Rules for the JSON: numbers are plain numbers (no % sign), text fields are strings, every
field is present. List every fund that needs an action (EXIT, SWITCH, REDUCE, ADD); add HOLD
entries only for funds worth commenting on, so the list stays under 30 entries.
"""
