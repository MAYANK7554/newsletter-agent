"""Provider selection and the wrapper around chat models."""

import pytest
from langchain_core.runnables import RunnableLambda

from newsletter_agent.config import DEFAULT_MODELS
from newsletter_agent.errors import AgentError, explain
from newsletter_agent.llm import ChatLLM, create_llm
from newsletter_agent.schemas import StoryPick


class FakeModel:
    def __init__(self, answers):
        self.answers = iter(answers)

    def with_structured_output(self, schema, method):
        return RunnableLambda(lambda _: next(self.answers))


def test_empty_answers_are_retried():
    pick = StoryPick(article_id="a", reason="r")
    assert ChatLLM(FakeModel([None, pick]), "fake").structured(StoryPick, "", {}) == pick


def test_giving_up_names_the_problem():
    with pytest.raises(AgentError, match="valid StoryPick"):
        ChatLLM(FakeModel([None] * 3), "fake").structured(StoryPick, "", {})


def test_auto_picks_the_provider_with_a_key(settings):
    auto = settings.model_copy(update={"llm_provider": "auto"})
    assert auto.provider == "demo"
    google = auto.model_copy(update={"google_api_key": "k"})
    assert (google.provider, google.model) == ("google", DEFAULT_MODELS["google"])
    assert create_llm(google).label == f"google/{DEFAULT_MODELS['google']}"


def test_missing_key_is_explained(settings):
    with pytest.raises(AgentError, match="GOOGLE_API_KEY is empty"):
        create_llm(settings.model_copy(update={"llm_provider": "google"}))


def test_provider_errors_become_plain_sentences():
    class RateLimited(Exception):
        status_code = 429

    assert "rate limit" in explain(RateLimited("Too many"))


def test_an_unavailable_model_falls_back():
    class Down(FakeModel):
        def with_structured_output(self, schema, method):
            raise TimeoutError("no answer")

    pick = StoryPick(article_id="a", reason="r")
    llm = ChatLLM(Down([]), "main", fallback=FakeModel([pick, pick]), fallback_label="backup")
    assert llm.label == "main"
    assert llm.structured(StoryPick, "", {}) == pick
    assert llm.label == "backup"
    llm.model = None  # The main model must not be tried again straight away.
    assert llm.structured(StoryPick, "", {}) == pick
