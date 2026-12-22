"""Summarizer tool: one grounded summary per article."""

from ..llm import LLM
from ..prompts import SUMMARIZE
from ..schemas import Article, DraftStory, NewsletterPlan, StorySummary


def summarize_article(llm: LLM, article: Article, plan: NewsletterPlan) -> DraftStory:
    summary = llm.structured(
        StorySummary,
        SUMMARIZE,
        {
            "audience": plan.audience,
            "source": {"title": article.title, "publisher": article.source, "text": article.text},
        },
    )
    return DraftStory(article_id=article.id, **summary.model_dump())
