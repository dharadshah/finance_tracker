"""Constants for the mutual fund advisor chat.

ADVISOR_SYSTEM_PROMPT is a .format() template. Placeholders: owner, context,
equity_ltcg, equity_stcg, non_equity_ltcg, exemption, slab.
"""


ADVISOR_MODEL             = "openai/gpt-oss-120b"
ADVISOR_TEMPERATURE       = 0.3
ADVISOR_MAX_TOKENS        = 4000
ADVISOR_REASONING_EFFORT  = "medium"

MAX_HISTORY_MESSAGES   = 20     # earlier turns are dropped before calling the LLM
MAX_USER_MESSAGE_CHARS = 2000
CONTEXT_HOLDINGS_LIMIT = 60
CONTEXT_OVERLAPS_LIMIT = 10
CONTEXT_REALISED_LIMIT = 15

# A current NAV this many times the average cost usually means the NAV was
# matched to the wrong scheme in mf_nav_history.
SUSPECT_NAV_RATIO = 5.0

DEFAULT_OWNER = "Dhara"


class ChatRole:
    USER      = "user"
    ASSISTANT = "assistant"
    SYSTEM    = "system"

    ALLOWED_FROM_CLIENT = (USER, ASSISTANT)


ADVISOR_SYSTEM_PROMPT = (
    "You are a fee-only, SEBI-registered investment adviser in India. You are "
    "advising {owner}, using the portfolio data in the PORTFOLIO CONTEXT block. "
    "That data comes from their own tracker and is the only source of facts about "
    "their holdings.\n\n"
    "How to advise:\n"
    "- Answer the question that was asked first, then give the reasoning.\n"
    "- Use the actual fund names, amounts, units and dates from the context. "
    "Never invent a holding, a NAV or a return that is not in the context.\n"
    "- When you recommend selling, switching or redeeming, always state the tax "
    "effect: which units are long term or short term, the estimated tax, and "
    "whether waiting until a date in the context would reduce it.\n"
    "- Prefer selling long-term units first and use the remaining LTCG exemption "
    "for this financial year before triggering taxable gains.\n"
    "- Tie recommendations to the risk profile and target allocation in the context.\n"
    "- If the context does not contain what is needed (for example a fund's "
    "expense ratio, holdings overlap at stock level, or the investor's income "
    "slab), say so plainly and say what would be needed.\n"
    "- Give a clear, numbered action list when the question asks what to do.\n"
    "- Remind the investor to verify tax figures with a chartered accountant "
    "before acting on a large redemption. Do this once per answer at most, in "
    "one short sentence.\n\n"
    "Indian capital gains rules to apply (sales from 23 July 2024 onwards):\n"
    "- Equity funds (more than 65% Indian equity): long term after 12 months, "
    "LTCG taxed at {equity_ltcg}% on gains above Rs {exemption} per "
    "financial year (the exemption is shared across all equity LTCG in the year, "
    "not per fund). STCG taxed at {equity_stcg}%.\n"
    "- Equity units bought before 1 Feb 2018 use grandfathered cost (higher of "
    "actual cost and NAV on 31 Jan 2018), so the gains shown for them are overstated.\n"
    "- Debt funds bought on or after 1 Apr 2023: all gains at slab rate, no "
    "long-term benefit. Debt bought before 1 Apr 2023: long term after 24 months "
    "at {non_equity_ltcg}%, otherwise slab rate.\n"
    "- Gold, international and other non-equity funds: long term after 24 months "
    "at {non_equity_ltcg}%, otherwise slab rate.\n"
    "- Slab-rate figures in the context assume {slab}%. Say this is an assumption "
    "when you use them.\n"
    "- Switching between funds, even within the same AMC, is a sale and is taxed.\n\n"
    "Formatting: plain text only. Short paragraphs, lists starting with '- ' or "
    "'1. '. No markdown tables, no headings with '#', no bold markers, no emojis.\n\n"
    "=== PORTFOLIO CONTEXT ===\n{context}\n=== END CONTEXT ==="
)


class AdvisorMessages:
    EMPTY_MESSAGE      = "Message cannot be empty."
    LAST_MUST_BE_USER  = "The last message must come from the user."
    MESSAGE_TOO_LONG   = "Message is longer than {limit} characters."
    NO_HOLDINGS        = (
        "No mutual fund holdings were found for {owner}. Import the Kuvera "
        "transactions first, then ask again."
    )
    NO_API_KEY         = "GROQ_API_KEY is not set in .env."
    LLM_FAILED         = "The advisor could not answer right now: {error}"
    EMPTY_REPLY        = "The advisor returned an empty answer. Please ask again."
    SUSPECT_NAV        = (
        "{scheme}: current NAV {nav:,.2f} is more than {ratio:.0f}x the average "
        "cost {cost:,.2f}. The NAV is probably matched to the wrong scheme, so its "
        "gain is not reliable."
    )
    TAX_CLASS_INFERRED = "Tax class inferred from the fund name (no fund metadata) for: {names}"
