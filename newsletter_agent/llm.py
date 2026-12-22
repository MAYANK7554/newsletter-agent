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
from .errors import AgentError

FALLBACK_SECONDS = 600  # How long to stay on the fallback before trying the main model again.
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

    def __init__(
        self,
        model: BaseChatModel,
        label: str,
        attempts: int = 3,
        fallback: BaseChatModel | None = None,
        fallback_label: str = "",
    ):
        self.model = model
        self.fallback = fallback
        self.main_label = label
        self.fallback_label = fallback_label
        self.fallback_until = 0.0
        self.attempts = attempts

    @property
    def using_fallback(self) -> bool:
        return self.fallback is not None and time.monotonic() < self.fallback_until

    @property
    def label(self) -> str:
        """The model answering right now."""
        return self.fallback_label if self.using_fallback else self.main_label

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
        """Send a request, switching to the fallback model for a while if the main one fails."""
        if self.using_fallback:
            return request(self.fallback)
        try:
            return request(self.model)
        except (OutputParserException, ValidationError):
            raise
        except Exception as exc:
            logger.warning("%s failed: %s: %s", self.label, type(exc).__name__, str(exc)[:300])
            if self.fallback is None:
                raise
            self.fallback_until = time.monotonic() + FALLBACK_SECONDS
            return request(self.fallback)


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
            "max_retries": 2,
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

    def build(name: str, **extra: Any) -> BaseChatModel:
        return init_chat_model(
            name, model_provider=LANGCHAIN_PROVIDERS[provider], **(options | extra)
        )

    try:
        if not settings.fallback_model:
            return ChatLLM(build(settings.model), label=f"{provider}/{settings.model}")
        # With a second model ready, don't spend time retrying the first.
        model = build(settings.model, max_retries=1)
        fallback = build(settings.fallback_model)
    except ImportError as exc:
        raise AgentError(
            f'The {provider} package is missing. Run: pip install -e ".[{provider}]"'
        ) from exc
    return ChatLLM(
        model,
        label=f"{provider}/{settings.model}",
        fallback=fallback,
        fallback_label=f"{provider}/{settings.fallback_model}",
    )
