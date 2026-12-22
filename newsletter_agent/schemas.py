"""Data that moves through the agent.

The first group is filled in by the language model through structured output, so those
models stay free of defaults and numeric limits: some providers reject both. Limits are
enforced in ``quality.py`` instead.
"""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Mode = Literal["autonomous", "human"]

# --- Written by the language model ------------------------------------------


class NewsletterPlan(BaseModel):
    newsletter_name: str = Field(description="Short masthead name, 2-4 words")
    topic: str = Field(description="What this issue covers, in a few words")
    audience: str = Field(description="Who reads it, in one short phrase")
    tone: str = Field(description="Writing style, in a few words")
    search_queries: list[str] = Field(description="3-5 different searches, 2-4 words each")
    lookback_days: int = Field(description="How many days back to search. Weekly means 7")


class StoryPick(BaseModel):
    article_id: str = Field(description="The id of an article from the list, copied exactly")
    reason: str = Field(description="Why readers need this story, in one short sentence")


class StorySelection(BaseModel):
    picks: list[StoryPick] = Field(description="Best story first")


class StorySummary(BaseModel):
    headline: str = Field(description="Plain, specific headline of at most 12 words")
    summary: str = Field(description="2-3 sentences, 35-70 words, using only facts in the source")
    why_it_matters: str = Field(
        description="One sentence on what this changes for the reader. It is printed right after "
        "the summary, so it must read on from it"
    )


class DraftStory(StorySummary):
    article_id: str = Field(description="The id of the source article, copied exactly")


class Draft(BaseModel):
    subject: str = Field(description="Email subject line, at most 60 characters")
    preheader: str = Field(description="Inbox preview line, at most 110 characters")
    intro: str = Field(description="Opening paragraph, 2-3 sentences")
    stories: list[DraftStory]
    closing: str = Field(description="One or two closing sentences")


class Critique(BaseModel):
    relevance: int = Field(description="1-10: do the stories fit the goal and audience?")
    accuracy: int = Field(description="1-10: is every claim supported by its source?")
    clarity: int = Field(description="1-10: is it easy to scan and free of jargon?")
    engagement: int = Field(description="1-10: would a busy reader open and finish it?")
    issues: list[str] = Field(description="Specific fixes needed. Empty if there are none")

    @property
    def scores(self) -> dict[str, int]:
        return self.model_dump(exclude={"issues"})


# --- Built by the application -----------------------------------------------


class Article(BaseModel):
    """A source found during research. Its URL never passes through the model's output."""

    id: str
    title: str
    url: str
    source: str
    published_at: datetime | None = None
    snippet: str = ""
    content: str = ""
    points: int | None = None

    @property
    def text(self) -> str:
        return self.content or self.snippet


class Check(BaseModel):
    """A rule the draft broke. ``blocking`` ones stop an autonomous send."""

    message: str
    blocking: bool = False


class Review(BaseModel):
    round: int
    critique: Critique
    failed_checks: list[Check]
    passed: bool

    @property
    def issues(self) -> list[str]:
        return [check.message for check in self.failed_checks] + self.critique.issues

    @property
    def blocked(self) -> bool:
        return any(check.blocking for check in self.failed_checks)


class Delivery(BaseModel):
    subject: str
    recipients: int
    sent_at: datetime
    simulated: bool = True


class Decision(BaseModel):
    """What a person answered when the agent paused for approval."""

    action: Literal["approve", "revise", "cancel"]
    feedback: str = Field(default="", max_length=2000)
    plan: NewsletterPlan | None = None


class Event(BaseModel):
    """One line of progress, streamed to the terminal or browser."""

    type: Literal["stage", "tool", "note", "review", "approval", "done", "error"]
    stage: str = ""
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
    time: datetime = Field(default_factory=lambda: datetime.now(UTC))


Status = Literal["running", "waiting", "sent", "held", "cancelled"]


class NewsletterResult(BaseModel):
    run_id: str
    status: Status
    subject: str = ""
    html: str = ""
    markdown: str = ""
    files: dict[str, str] = Field(default_factory=dict)
    plan: NewsletterPlan | None = None
    sources: list[Article] = Field(default_factory=list)
    reviews: list[Review] = Field(default_factory=list)
    delivery: Delivery | None = None
