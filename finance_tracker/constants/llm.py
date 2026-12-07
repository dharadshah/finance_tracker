"""LLM providers used by the advisor chats and the rebalancing report."""


class LLMProvider:
    ANTHROPIC = "anthropic"
    GROQ = "groq"
    ALL = (ANTHROPIC, GROQ)


DEFAULT_PROVIDER = LLMProvider.ANTHROPIC

# Defaults; override with ANTHROPIC_MODEL / GROQ_MODEL in .env
# claude-sonnet-5-5: best quality for advice. claude-haiku-5-5: about 20x cheaper.
DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"

# Claude models think before answering (adaptive thinking cannot be switched off
# on Sonnet 5.5), and thinking tokens count toward max_tokens, so leave room.
ANTHROPIC_MAX_TOKENS = 8000
ANTHROPIC_STOP_TOOL_USE = "tool_use"   # stop_reason when the model wants a tool run
# stop_reason when a server tool (web search) ran long and the turn should be sent back to continue
ANTHROPIC_STOP_PAUSE_TURN = "pause_turn"
ANTHROPIC_SERVER_TOOL_USE = "server_tool_use"          # content block: a web search the model ran
ANTHROPIC_WEB_SEARCH_RESULT = "web_search_tool_result"  # content block: its results
MAX_SOURCES_KEPT = 60                                  # web results remembered per answer
# Automatic prompt caching: the API caches the request prefix (tools, system, messages) and
# moves the cache point forward each round, so an agent's growing conversation is re-read from
# cache at a fraction of the input price instead of being billed in full every round.
ANTHROPIC_AUTO_CACHE = {"cache_control": {"type": "ephemeral"}}
# Token counts kept from each response (usage); web searches are billed per search
USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
WEB_SEARCH_REQUESTS = "web_search_requests"
# Ask for Claude's summarized thinking (current models omit it by default). Used by
# agents that show their thinking on the page.
ANTHROPIC_SUMMARIZED_THINKING = {"type": "adaptive", "display": "summarized"}
ANTHROPIC_STOP_MAX_TOKENS = "max_tokens"   # stop_reason when the answer hit max_tokens
GROQ_FINISH_LENGTH = "length"              # finish_reason when the answer hit the limit
GROQ_REASONING_EFFORT = "medium"
LLM_TIMEOUT_SECONDS = 180


class LLMMessages:
    UNKNOWN_PROVIDER = "LLM_PROVIDER must be one of: {options} (got '{value}')."
    NO_API_KEY = "{key} is not set in .env (needed for LLM_PROVIDER={provider})."
    NOT_INSTALLED = "The '{package}' package is not installed. Run: poetry add {package}"
    CALL_FAILED = "{provider} request failed: {error}"
    EMPTY_REPLY = "{provider} returned an empty answer."
