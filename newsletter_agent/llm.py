"""One small interface over every supported model provider."""

import json
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol, TypeVar

from langchain.chat_models import init_chat_model
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_core.tools import BaseTool
from pydantic import BaseModel, ValidationError

from .config import Settings
from .errors import AgentError, is_temporary

REST_SECONDS = 300  # How long to leave a busy model alone.
RETRY_WAITS = (5, 15, 30)  # Seconds to pause when every model is busy.
logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

LANGCHAIN_PROVIDERS = {
    "google": "google_genai",
    "openai": "openai",
    "anthropic": "anthropic",
    "xai": "xai",
    "ollama": "ollama",
}


class LLM(Protocol):
    """What the graph needs from a model. ``ChatLLM`` and ``DemoLLM`` both provide it."""

    label: str

    def structured(self, schema: type[T], system: str, payload: dict[str, Any]) -> T:
        """Answer with an instance of ``schema``."""

    def next_step(self, messages: list[AnyMessage], tools: list[BaseTool]) -> AIMessage:
        """Decide which tools to call next, or finish by calling none."""


class ChatLLM:
    """Runs on any LangChain chat model that supports tools and structured output."""

    def __init__(self, models: list[tuple[str, BaseChatModel]], attempts: int = 3):
        self.models = models  # (label, model), best first
        self.attempts = attempts
        self.resting_until: dict[str, float] = {}

    @property
    def label(self) -> str:
        """The model that will answer next."""
        return self._available()[0][0]

    def _available(self) -> list[tuple[str, BaseChatModel]]:
        """Models that haven't failed lately, or all of them if every one has."""
        now = time.monotonic()
        rested = [item for item in self.models if self.resting_until.get(item[0], 0) <= now]
        return rested or self.models

    def structured(self, schema: type[T], system: str, payload: dict[str, Any]) -> T:
        # JSON keeps web text clearly separated from our own instructions.
        messages = [
            SystemMessage(system),
            HumanMessage(json.dumps(payload, ensure_ascii=False, default=str, indent=1)),
        ]
        problem: Exception | None = None
        for _ in range(self.attempts):
            try:
                answer = self._call(
                    lambda model: model.with_structured_output(schema, method="json_schema").invoke(
                        messages
                    )
                )
            except (OutputParserException, ValidationError) as exc:
                problem = exc
                continue
            if isinstance(answer, schema):
                return answer
        raise AgentError(
            f"{self.label} did not return a valid {schema.__name__} after "
            f"{self.attempts} attempts. Try a larger model."
        ) from problem

    def next_step(self, messages: list[AnyMessage], tools: list[BaseTool]) -> AIMessage:
        return self._call(lambda model: model.bind_tools(tools).invoke(messages))

    def _call(self, request: Callable[[BaseChatModel], Any]) -> Any:
        """Send a request. If a model is busy, try the next one, then wait and go round again."""
        for wait in [*RETRY_WAITS, None]:
            for label, model in self._available():
                try:
                    return request(model)
                except Exception as exc:
                    if not is_temporary(exc):
                        raise
                    logger.warning("%s is unavailable: %s", label, str(exc)[:200])
                    self.resting_until[label] = time.monotonic() + REST_SECONDS
                    problem = exc
            if wait is None:
                raise problem
            time.sleep(wait)


def create_llm(settings: Settings) -> LLM:
    """Build the model chosen in the settings."""
    provider = settings.provider
    if provider == "demo":
        from .demo import DemoLLM

        return DemoLLM()

    options: dict[str, Any] = {}
    if provider == "ollama":
        options["base_url"] = settings.ollama_base_url
    else:
        api_key = settings.api_key_for(provider)
        if not api_key:
            raise AgentError(
                f"LLM_PROVIDER is {provider}, but {provider.upper()}_API_KEY is empty. "
                "Add the key to your .env file."
            )
        options |= {
            "api_key": api_key,
            "max_retries": 1 if provider == "google" else 0,
            "timeout": settings.llm_timeout_seconds,
        }
        if provider == "google":
            options["thinking_level"] = "low"  # Quick answers matter more here than long thought.
        if provider == "anthropic":
            options["max_tokens"] = 8192  # A full issue needs more than the default allows.
        if settings.llm_requests_per_minute:
            options["rate_limiter"] = InMemoryRateLimiter(
                requests_per_second=settings.llm_requests_per_minute / 60, max_bucket_size=3
            )

    # Our own loop handles busy models, so the client only needs one try.
    names = [settings.model, *settings.fallback_models]
    try:
        models = [
            (
                f"{provider}/{name}",
                init_chat_model(name, model_provider=LANGCHAIN_PROVIDERS[provider], **options),
            )
            for name in names
        ]
    except ImportError as exc:
        raise AgentError(
            f'The {provider} package is missing. Run: pip install -e ".[{provider}]"'
        ) from exc
    return ChatLLM(models)
