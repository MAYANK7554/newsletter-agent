from pathlib import Path

import pytest

from newsletter_agent import NewsletterAgent
from newsletter_agent.config import Settings
from newsletter_agent.demo import DemoLLM, DemoSources

GOAL = "Create a weekly newsletter on latest AI agent news and send it to our subscribers."


@pytest.fixture
def settings(tmp_path: Path, monkeypatch) -> Settings:
    for name in ("GOOGLE", "GEMINI", "OPENAI", "ANTHROPIC", "XAI", "TAVILY"):
        monkeypatch.delenv(f"{name}_API_KEY", raising=False)
    subscribers = tmp_path / "subscribers.csv"
    subscribers.write_text("name,email\nAsha,asha@example.com\nRohan,rohan@example.com\n")
    return Settings(
        _env_file=None,
        llm_provider="demo",
        subscribers_file=subscribers,
        output_dir=tmp_path / "output",
    )


@pytest.fixture
def make_agent(settings):
    """Build an agent on the offline model and stories, with optional replacements."""

    def make(llm=None, sources=None, **overrides) -> NewsletterAgent:
        return NewsletterAgent(
            settings.model_copy(update=overrides),
            llm=llm or DemoLLM(delay=0),
            sources=sources or DemoSources(delay=0),
        )

    return make
