"""Settings, read from environment variables or a .env file."""

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

Provider = Literal["google", "openai", "anthropic", "xai", "ollama", "demo"]

DEFAULT_MODELS: dict[str, str] = {
    "google": "gemini-3.8-flash",
    "openai": "gpt-6-luna",
    "anthropic": "claude-sonnet-5-6",
    "xai": "grok-4.7",
    "ollama": "qwen3:8b",
}

DEFAULT_FEEDS = [
    "https://techcrunch.com/category/artificial-intelligence/feed/",
    "https://www.technologyreview.com/topic/artificial-intelligence/feed",
    "https://huggingface.co/blog/feed.xml",
]


# Tried in order when the main model is overloaded or doesn't answer.
FALLBACK_MODELS: dict[str, list[str]] = {
    "google": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.6-flash"],
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_ignore_empty=True, extra="ignore", populate_by_name=True
    )

    # Model
    llm_provider: Literal["auto", Provider] = "auto"
    llm_model: str | None = None
    llm_fallback_models: str | None = None  # Comma-separated
    llm_timeout_seconds: int = Field(default=30, ge=5)
    llm_requests_per_minute: int = Field(default=10, ge=0)
    google_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("GOOGLE_API_KEY", "GEMINI_API_KEY")
    )
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    xai_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434"

    # Research
    tavily_api_key: str | None = None
    rss_feeds: list[str] = DEFAULT_FEEDS
    max_research_turns: int = Field(default=6, ge=1)
    max_search_widenings: int = Field(default=2, ge=0)

    # Editorial standards
    min_stories: int = Field(default=5, ge=1)
    max_stories: int = Field(default=7, ge=1)
    max_revisions: int = Field(default=2, ge=0)
    passing_score: int = Field(default=7, ge=1, le=10)

    # Hosting. Public mode locks the subscriber list and hides addresses from visitors.
    public_mode: bool = False
    max_runs_per_day: int = Field(default=0, ge=0)  # 0 means no limit

    # Delivery
    sender_name: str = "Newsletter Agent"
    sender_email: str = "newsletter@example.com"
    unsubscribe_url: str = "https://example.com/unsubscribe"
    subscribers_file: Path = Path("data/subscribers.csv")
    output_dir: Path = Path("output")

    @property
    def provider(self) -> Provider:
        """The provider to use, resolving ``auto`` to the first one with a key."""
        if self.llm_provider != "auto":
            return self.llm_provider
        for name in ("google", "openai", "anthropic", "xai"):
            if self.api_key_for(name):
                return name
        return "demo"

    @property
    def model(self) -> str:
        return self.llm_model or DEFAULT_MODELS.get(self.provider, "demo")

    @property
    def fallback_models(self) -> list[str]:
        names = FALLBACK_MODELS.get(self.provider, [])
        if self.llm_fallback_models is not None:
            names = [name.strip() for name in self.llm_fallback_models.split(",") if name.strip()]
        return [name for name in names if name != self.model]

    @property
    def is_demo(self) -> bool:
        return self.provider == "demo"

    def api_key_for(self, provider: str) -> str | None:
        return getattr(self, f"{provider}_api_key", None)
