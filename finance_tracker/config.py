from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path

from finance_tracker.constants.llm import DEFAULT_ANTHROPIC_MODEL, DEFAULT_GROQ_MODEL, DEFAULT_PROVIDER
from finance_tracker.constants.stock_rebalance import DEFAULT_CHAT_WEB_SEARCH_MAX_USES, DEFAULT_WEB_SEARCH_MAX_USES


class Settings(BaseSettings):
    """
    Application-wide settings loaded from environment variables or .env file.
    All configuration lives here — no scattered os.getenv() calls elsewhere.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    database_url: str = "sqlite:///./data/finance_tracker.db"
    app_env: str = "development"
    log_level: str = "INFO"
    # AI provider for the advisor chats and the rebalancing report: anthropic | groq
    llm_provider: str = DEFAULT_PROVIDER
    anthropic_api_key: str = ""
    anthropic_model: str = DEFAULT_ANTHROPIC_MODEL
    groq_api_key: str = ""
    groq_model: str = DEFAULT_GROQ_MODEL
    # Stock Rebalance agent: research online with Anthropic's web search tool
    stock_agent_web_search: bool = True
    stock_agent_web_search_max_uses: int = DEFAULT_WEB_SEARCH_MAX_USES
    stock_agent_chat_web_search_max_uses: int = DEFAULT_CHAT_WEB_SEARCH_MAX_USES

    @property
    def is_development(self) -> bool:
        return self.app_env == "development"

    @property
    def db_path(self) -> Path:
        """Resolve the local file path from the SQLite URL."""
        raw = self.database_url.replace("sqlite:///", "")
        return Path(raw).resolve()


settings = Settings()
