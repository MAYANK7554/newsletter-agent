"""The state shared by every node in the graph."""

from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from .schemas import (
    Article,
    Delivery,
    Draft,
    DraftStory,
    Mode,
    NewsletterPlan,
    Review,
    Status,
)


def merge_articles(old: dict[str, Article], new: dict[str, Article]) -> dict[str, Article]:
    """Combine results from parallel tool calls, never losing text already fetched."""
    merged = dict(old or {})
    for key, article in (new or {}).items():
        known = merged.get(key)
        if known and known.content and not article.content:
            continue
        merged[key] = article
    return merged


class AgentState(TypedDict, total=False):
    # Input
    run_id: str
    goal: str
    mode: Mode

    # Planning
    plan: NewsletterPlan

    # Research
    messages: Annotated[list[AnyMessage], add_messages]
    articles: Annotated[dict[str, Article], merge_articles]
    research_turns: int
    widenings: int
    selected: list[str]

    # Writing and review
    summaries: list[DraftStory]
    draft: Draft
    reviews: list[Review]
    revisions: int
    human_feedback: str

    # Output
    status: Status
    subject: str
    html: str
    markdown: str
    files: dict[str, str]
    delivery: Delivery
