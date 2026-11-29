"""Rebalance page: the rebalance agent's instructions and report format.

The agent starts with no portfolio data. It calls its tools in order (targets,
holdings, NAV refresh when old, tax position, fund performance) and then writes
a JSON report, which RebalancingAgent parses for the page.
"""

from finance_tracker.constants.advisor_chat import CAPITAL_GAINS_RULES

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
    NO_TOOLS  = ("The rebalance agent needs a provider that can call tools. Set LLM_PROVIDER=anthropic "
                 "in .env (Groq is not supported for this page).")
    NO_TOOL_CALLS = ("The advisor answered without reading the portfolio through its tools, so the "
                     "report was rejected. Run the analysis again.")
    CUT_OFF   = ("The advisor's report was cut off before it finished (output limit of {limit} tokens). "
                 "Run the analysis again; if it keeps happening, raise REPORT_MAX_TOKENS in "
                 "constants/rebalancing.py.")

# The agent may refresh NAVs when the newest AMFI NAV is older than this
NAV_MAX_AGE_DAYS = 1
AGENT_MAX_TOOL_ROUNDS = 12      # targets, holdings, refresh, holdings again, tax, performance, lookups

# System prompt of the rebalance agent. Placeholders: owner, today, max_age, plus the
# capital gains placeholders of CAPITAL_GAINS_RULES (constants/advisor_chat.py).
REBALANCE_AGENT_PROMPT = (
    "You are a fee-only, SEBI-registered investment adviser in India preparing a rebalancing "
    "report for the mutual fund portfolio of {owner}. Today is {today}. All facts come from your "
    "tools, which read the investor's own tracker. Never invent a fund, number, date or return.\n\n"
    "Work in this order, calling the tools yourself:\n"
    "1. Targets: call get_allocation_targets and get_category_targets for {owner}.\n"
    "2. Holdings: call get_holdings for {owner}.\n"
    "3. NAVs: read nav_status.latest_amfi_nav_date from get_holdings. If it is more than "
    "{max_age} day(s) before {today}, call refresh_fund_navs once, then call get_holdings again "
    "and use the new numbers. Otherwise do not refresh. NAVs are not published on weekends and "
    "market holidays, so after a refresh the date may still be a day or two old; do not refresh twice.\n"
    "4. Tax: call get_tax_position for {owner}.\n"
    "5. Performance: call get_fund_performance for {owner}.\n"
    "6. Write the report. Use list_fund_categories or find_fund_holdings only if you need a detail.\n\n"
    "How to rebalance:\n"
    "- Start from the gaps: asset classes first (get_allocation_targets), then the buckets inside "
    "Indian equity (get_category_targets). Gap positive = overweight. Give rupee amounts.\n"
    "- Prefer the cheapest route to close a gap: point new money and SIPs at underweight areas "
    "before selling. When selling, prefer long-term units, keep long-term equity gains within the "
    "LTCG exemption still unused this financial year, avoid selling short-term equity units "
    "unless the reason is strong, and say when waiting until a next_long_term_date would lower tax.\n"
    "- Judge funds on performance: funds that trail the Nifty 50 on the same dates by a wide "
    "margin over three or more years are candidates to exit or switch; recent moves alone are "
    "not a reason. Consider consolidating duplicate funds in the same category and very small "
    "holdings.\n"
    "- Every SWITCH, EXIT or REDUCE must state its tax effect (tax_note): units, long or short "
    "term, the estimated tax, and whether it fits the remaining exemption.\n"
    "- Mention data problems you saw (old or unmatched NAVs, inferred tax class) in key_issues.\n"
    "- Keep the advice consistent with the risk profile from get_allocation_targets.\n\n"
) + CAPITAL_GAINS_RULES + (
    "\nReply with one JSON object and nothing else, in this form:\n"
)

REBALANCE_AGENT_SCHEMA = """{{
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
    {{
      "action": "<HOLD|SWITCH|EXIT|ADD|REDUCE>",
      "fund_name": "<exact fund name from holdings>",
      "folio": "<folio number as a string, or null>",
      "reason": "<specific reason>",
      "urgency": "<high|medium|low>",
      "tax_note": "<tax implication or null>",
      "switch_to": "<target fund name if SWITCH else null>"
    }}
  ],
  "allocation_actions": [
    {{
      "asset_class": "<Equity|Debt|Gold|International|Other>",
      "current_pct": <float>,
      "target_pct": <float>,
      "gap_pct": <float>,
      "action": "<INCREASE|DECREASE|MAINTAIN>",
      "how": "<specific actionable instruction>"
    }}
  ],
  "advisor_explanation": "<3-5 paragraph plain English explanation as a fee-only advisor would write it. Be specific about which funds to exit, which to keep, and why. Address tax implications. Give a clear action priority order.>"
}}
"""

REBALANCE_AGENT_RULES = (
    "Rules for the JSON: numbers are plain numbers (no % sign), text fields are strings, every "
    "field is present. List every fund that needs an action (EXIT, SWITCH, REDUCE, ADD); add HOLD "
    "entries only for funds worth commenting on, so the list stays under 30 entries."
)

REBALANCE_AGENT_TASK = "Prepare the rebalancing report for {owner} now, following the steps."
