"""Demo mode: runs the full workflow with no API key and no internet.

The stories and companies below are invented, and the "model" follows simple rules. The graph,
tools, checks, approvals and output are the real ones. The first draft always has a subject line
that is too long, so the review and revision loop can be seen working.
"""

import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from .schemas import (
    Article,
    Critique,
    Draft,
    NewsletterPlan,
    StoryPick,
    StorySelection,
    StorySummary,
)
from .tools.sources import article_id, matches

T = TypeVar("T", bound=BaseModel)

# (site, days ago, points, title, summary, consequence)
SAMPLE_STORIES = [
    (
        "Sample Tech Daily",
        1,
        412,
        "Harborline opens its agent testing toolkit to everyone",
        "Harborline has released the toolkit it uses to test AI agents as open source. The toolkit "
        "replays 300 recorded customer requests and reports every step where an agent went wrong.",
        "Teams can catch agent failures before customers do, without building a test rig first.",
    ),
    (
        "Sample Tech Daily",
        2,
        287,
        "Support agents at Quillmark now ask before issuing refunds",
        "Quillmark changed its support agents so that any refund above 50 dollars waits for a "
        "person. The company says wrongly issued refunds fell by 38 percent in the first month.",
        "A single approval step on costly actions can remove most of the risk of automation.",
    ),
    (
        "Sample Research Notes",
        2,
        198,
        "Study finds agents do better with fewer tools",
        "Researchers gave the same agent sets of 5, 20 and 60 tools and compared the results. "
        "Accuracy dropped as the list grew, mostly because the agent picked the wrong tool.",
        "Trimming an agent's tool list may help more than switching to a larger model.",
    ),
    (
        "Sample Security Brief",
        3,
        341,
        "Hidden web page text tricks shopping agents in new test",
        "Security testers hid instructions in product pages and watched how shopping agents "
        "reacted. In 4 of 11 agents, the hidden text changed which product was bought.",
        "Anything an agent reads online should be treated as untrusted input.",
    ),
    (
        "Sample Enterprise Weekly",
        4,
        120,
        "Freight firm Ostra hands route planning to agents overnight",
        "Ostra now lets a group of agents plan its delivery routes between midnight and 5 am. "
        "Human dispatchers review the plan each morning and changed 9 percent of routes last week.",
        "Overnight work with a morning review is a practical first step for agents in operations.",
    ),
    (
        "Sample Tech Daily",
        5,
        233,
        "Two rival agent frameworks agree on a shared memory format",
        "The teams behind two open source agent frameworks have agreed on one file format for "
        "agent memory. Both expect to support it in their next release in January.",
        "Developers will be able to change frameworks without losing what their agents learned.",
    ),
    (
        "Sample Research Notes",
        6,
        95,
        "Small models handle routine agent steps at a tenth of the cost",
        "A new benchmark sends easy agent steps to a small model and hard ones to a large model. "
        "The mixed setup matched the large model on 92 percent of tasks at a tenth of the cost.",
        "Routing by difficulty is becoming a simple way to make agents affordable at scale.",
    ),
    (
        "Sample Enterprise Weekly",
        6,
        41,
        "Office chair maker launches a new armrest",
        "The company says the armrest is softer than last year's. It comes in three colours and "
        "goes on sale in spring at the same price as the current model across all of its stores.",
        "Nothing here concerns AI, so the editor should leave this story out.",
    ),
]


def _sample_articles() -> dict[str, tuple[Article, str]]:
    now = datetime.now(UTC)
    articles = {}
    for site, days_ago, points, title, summary, consequence in SAMPLE_STORIES:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        url = f"https://example.com/sample/{slug}"
        article = Article(
            id=article_id(url),
            title=title,
            url=url,
            source=site,
            published_at=now - timedelta(days=days_ago),
            snippet=summary,
            points=points,
        )
        articles[article.id] = (article, f"{summary}\n{consequence}")
    return articles


class DemoSources:
    """Serves the sample stories through the same interface as the live sources."""

    has_web_search = False

    def __init__(self, delay: float = 0.4):
        self.delay = delay
        self.articles = _sample_articles()

    def _search(self, query: str, days: int, sites: tuple[str, ...]) -> list[Article]:
        time.sleep(self.delay)
        since = datetime.now(UTC) - timedelta(days=days)
        return [
            article
            for article, _ in self.articles.values()
            if article.source.startswith(sites)
            and article.published_at >= since
            and matches(query, f"{article.title} {article.snippet}")
        ]

    def hacker_news(self, query: str, days: int) -> list[Article]:
        return self._search(query, days, ("Sample Tech", "Sample Research"))

    def feeds(self, query: str, days: int) -> list[Article]:
        return self._search(query, days, ("Sample Security", "Sample Enterprise"))

    def web(self, query: str, days: int) -> list[Article]:
        return []

    def read(self, article: Article) -> str:
        time.sleep(self.delay)
        return self.articles[article.id][1]


class DemoLLM:
    """Stands in for a language model with fixed rules."""

    label = "demo"

    def __init__(self, delay: float = 0.6):
        self.delay = delay

    def structured(self, schema: type[T], system: str, payload: dict[str, Any]) -> T:
        time.sleep(self.delay)
        answers = {
            NewsletterPlan: self._plan,
            StorySelection: self._select,
            StorySummary: self._summarize,
            Draft: self._draft,
            Critique: self._critique,
        }
        return answers[schema](payload)

    def next_step(self, messages: list[AnyMessage], tools: list[BaseTool]) -> AIMessage:
        """Search twice, open two articles, then stop."""
        time.sleep(self.delay)
        turn = sum(isinstance(message, AIMessage) for message in messages)
        if turn == 0:
            plan = next(m for m in messages if isinstance(m, HumanMessage)).content
            queries = NewsletterPlan.model_validate_json(plan).search_queries
            calls = [("search_hacker_news", {"query": query}) for query in queries[:2]]
            calls += [("search_news_feeds", {"query": query}) for query in queries[:2]]
        elif turn == 1:
            found = re.findall(r"^\[(a\w+)]", "\n".join(str(m.content) for m in messages), re.M)
            calls = [("read_article", {"article_id": key}) for key in dict.fromkeys(found)][:2]
        else:
            calls = []
        return AIMessage(
            "" if calls else "Research complete.",
            tool_calls=[
                {"name": name, "args": args, "id": f"demo-{turn}-{index}"}
                for index, (name, args) in enumerate(calls)
            ],
        )

    def _plan(self, payload: dict) -> NewsletterPlan:
        return NewsletterPlan(
            newsletter_name="Agent Weekly",
            topic="AI agent news",
            audience="developers and product teams working with AI agents",
            tone="clear, practical and brief",
            search_queries=["AI agents", "agent tools", "agent security"],
            lookback_days=7,
        )

    def _select(self, payload: dict) -> StorySelection:
        relevant = [a for a in payload["articles"] if "agent" in (a["title"] + a["text"]).lower()]
        relevant.sort(key=lambda article: article["points"] or 0, reverse=True)
        return StorySelection(
            picks=[
                StoryPick(article_id=a["article_id"], reason="Relevant and widely discussed")
                for a in relevant
            ]
        )

    def _summarize(self, payload: dict) -> StorySummary:
        source = payload["source"]
        summary, _, consequence = source["text"].partition("\n")
        return StorySummary(headline=source["title"], summary=summary, why_it_matters=consequence)

    def _draft(self, payload: dict) -> Draft:
        stories = payload["summaries"]
        lead = stories[0]["headline"]
        intro = f"This issue has {len(stories)} stories about AI agents."
        if "previous_draft" in payload:
            subject = lead[:60]
            intro = (
                f"{lead}. Two other stories this week are about people checking an agent's work."
            )
        else:
            subject = f"{lead}, plus {len(stories) - 1} more agent stories to know"
        return Draft(
            subject=subject,
            preheader=f"Also inside: {stories[1]['headline']}.",
            intro=intro,
            stories=stories,
            closing="Found a story we should cover? Reply to this email with the link.",
        )

    def _critique(self, payload: dict) -> Critique:
        if payload["failed_checks"]:
            return Critique(
                relevance=9,
                accuracy=9,
                clarity=7,
                engagement=6,
                issues=[
                    "The introduction counts the stories instead of opening with the main news."
                ],
            )
        return Critique(relevance=9, accuracy=9, clarity=9, engagement=8, issues=[])
