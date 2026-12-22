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
    assert ChatLLM([("fake", FakeModel([None, pick]))]).structured(StoryPick, "", {}) == pick


def test_giving_up_names_the_problem():
    with pytest.raises(AgentError, match="valid StoryPick"):
        ChatLLM([("fake", FakeModel([None] * 3))]).structured(StoryPick, "", {})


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


class Busy(Exception):
    status_code = 503


class BusyModel(FakeModel):
    """Raises ``failures`` times before it starts answering."""

    def __init__(self, failures, answers):
        super().__init__(answers)
        self.failures = failures
        self.calls = 0

    def with_structured_output(self, schema, method):
        self.calls += 1
        if self.calls <= self.failures:
            raise Busy("high demand")
        return super().with_structured_output(schema, method)


PICK = StoryPick(article_id="a", reason="r")


def test_a_busy_model_is_skipped_for_a_while():
    main = BusyModel(99, [])
    llm = ChatLLM([("main", main), ("backup", FakeModel([PICK, PICK]))])
    assert llm.label == "main"
    assert llm.structured(StoryPick, "", {}) == PICK
    assert llm.structured(StoryPick, "", {}) == PICK
    assert llm.label == "backup" and main.calls == 1


def test_when_every_model_is_busy_it_waits_and_tries_again(monkeypatch):
    waits = []
    monkeypatch.setattr("newsletter_agent.llm.time.sleep", waits.append)
    models = [("one", BusyModel(2, [PICK])), ("two", BusyModel(9, []))]
    assert ChatLLM(models).structured(StoryPick, "", {}) == PICK
    assert waits == [5, 15]


def test_a_bad_key_fails_at_once():
    class Rejected(Exception):
        status_code = 401

    class Locked(FakeModel):
        def with_structured_output(self, schema, method):
            raise Rejected("no")

    backup = BusyModel(0, [PICK])
    with pytest.raises(Rejected):
        ChatLLM([("main", Locked([])), ("backup", backup)]).structured(StoryPick, "", {})
    assert backup.calls == 0
