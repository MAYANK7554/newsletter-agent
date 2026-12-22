"""The steps of the workflow. Each method takes the state and returns what changed."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, RemoveMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.config import get_stream_writer
from langgraph.types import interrupt

from . import prompts
from .config import Settings
from .errors import AgentError
from .llm import LLM
from .quality import check_draft
from .schemas import (
    Article,
    Critique,
    Decision,
    Draft,
    Event,
    NewsletterPlan,
    Review,
    StorySelection,
)
from .state import AgentState
from .tools.http import FetchError
from .tools.renderer import render_newsletter
from .tools.sender import simulate_send
from .tools.sources import NewsSources
from .tools.summarizer import summarize_article

# A headline alone is not enough to write an honest summary from.
MIN_SOURCE_CHARS = 120
MAX_LOOKBACK_DAYS = 30


def emit(type_: str, stage: str, message: str, **data: Any) -> None:
    """Report progress to whoever is watching this run."""
    get_stream_writer()(
        Event(type=type_, stage=stage, message=message, data=data).model_dump(mode="json")
    )


class Nodes:
    def __init__(
        self, llm: LLM, sources: NewsSources, research_tools: list[BaseTool], settings: Settings
    ):
        self.llm = llm
        self.sources = sources
        self.research_tools = research_tools
        self.settings = settings

    # --- Planning -----------------------------------------------------------

    def plan(self, state: AgentState) -> dict:
        emit("stage", "plan", "Planning the issue")
        plan = self.llm.structured(
            NewsletterPlan,
            prompts.PLAN,
            {"goal": state["goal"], "today": date.today().isoformat()},
        )
        plan = self._tidy_plan(plan)
        emit(
            "note",
            "plan",
            f"Topic: {plan.topic}. Searches: {', '.join(plan.search_queries)}. "
            f"Looking back {plan.lookback_days} days",
            newsletter_name=plan.newsletter_name,
        )
        return {"plan": plan}

    def approve_plan(self, state: AgentState) -> dict:
        """Pause for a person in human-in-the-loop mode; pass straight through otherwise."""
        if state["mode"] == "autonomous":
            return {}
        decision = Decision.model_validate(
            interrupt({"kind": "plan", "plan": state["plan"].model_dump()})
        )
        if decision.action == "cancel":
            emit("note", "plan", "You stopped the run")
            return {"status": "cancelled"}
        plan = self._tidy_plan(decision.plan or state["plan"])
        emit("note", "plan", "You approved the plan", newsletter_name=plan.newsletter_name)
        return {"plan": plan}

    def _tidy_plan(self, plan: NewsletterPlan) -> NewsletterPlan:
        queries = list(dict.fromkeys(q.strip() for q in plan.search_queries if q.strip()))
        return plan.model_copy(
            update={
                "search_queries": queries[:6] or [plan.topic],
                "lookback_days": min(max(plan.lookback_days, 1), MAX_LOOKBACK_DAYS),
            }
        )

    # --- Research -----------------------------------------------------------

    def research(self, state: AgentState) -> dict:
        """Let the model choose its next tool calls. Loops with the ``use_tools`` node."""
        messages = state.get("messages", [])
        new_messages = []
        if not messages:
            emit("stage", "research", "Researching")
            new_messages = [
                SystemMessage(prompts.RESEARCH.format(target=self.settings.max_stories + 1)),
                HumanMessage(state["plan"].model_dump_json(indent=1)),
            ]
        reply = self.llm.next_step([*messages, *new_messages], self.research_tools)
        return {
            "messages": [*new_messages, reply],
            "research_turns": state.get("research_turns", 0) + 1,
        }

    def select(self, state: AgentState) -> dict:
        """Rank the findings and open the winners, dropping any that can't be read."""
        articles = state.get("articles", {})
        emit("stage", "select", f"Choosing from {len(articles)} articles", articles=len(articles))
        if not articles:
            return {"selected": []}

        limit = self.settings.max_stories + 3
        selection = self.llm.structured(
            StorySelection,
            prompts.SELECT.format(limit=limit),
            {
                "goal": state["goal"],
                "topic": state["plan"].topic,
                "audience": state["plan"].audience,
                "today": date.today().isoformat(),
                "articles": [
                    {
                        "article_id": article.id,
                        "title": article.title,
                        "source": article.source,
                        "published": article.published_at,
                        "points": article.points,
                        "text": article.text[:400],
                    }
                    for article in articles.values()
                ],
            },
        )
        ranked = list(dict.fromkeys(p.article_id for p in selection.picks))
        ranked = [articles[key] for key in ranked if key in articles][:limit]
        with ThreadPoolExecutor(max_workers=4) as pool:
            opened = list(pool.map(self._with_content, ranked))

        usable = [a for a in opened if len(a.text) >= MIN_SOURCE_CHARS]
        for article in opened:
            if article not in usable:
                emit("note", "select", f"Skipped “{article.title}”: its text could not be read")
        chosen = usable[: self.settings.max_stories]
        reasons = {pick.article_id: pick.reason for pick in selection.picks}
        for article in chosen:
            emit(
                "note",
                "select",
                f"Picked “{article.title}”",
                title=article.title,
                source=article.source,
                reason=reasons[article.id],
            )
        return {
            "articles": {article.id: article for article in opened},
            "selected": [article.id for article in chosen],
        }

    def _with_content(self, article: Article) -> Article:
        if article.content:
            return article
        try:
            return article.model_copy(update={"content": self.sources.read(article)})
        except FetchError:
            return article

    def widen_search(self, state: AgentState) -> dict:
        """Too few usable stories: look further back and tell the researcher why."""
        found, needed = len(state["selected"]), self.settings.min_stories
        plan = state["plan"]
        days = min(plan.lookback_days * 2, MAX_LOOKBACK_DAYS)
        emit("stage", "research", f"Searching again over {days} days")
        emit("note", "research", f"{found} usable stories so far; {needed} needed")
        request = HumanMessage(
            f"Only {found} usable stories were found and at least {needed} are needed. The "
            f"searches now cover the last {days} days. Search again with broader words."
        )
        # If the turn limit cut the researcher off, drop its unanswered tool calls: providers
        # reject a conversation in which a tool call has no reply.
        last = state["messages"][-1]
        unanswered = [RemoveMessage(id=last.id)] if last.tool_calls else []
        return {
            "plan": plan.model_copy(update={"lookback_days": days}),
            "messages": [*unanswered, request],
            "research_turns": 0,
            "widenings": state.get("widenings", 0) + 1,
        }

    def give_up(self, state: AgentState) -> dict:
        found = len(state["selected"])
        raise AgentError(
            f"The agent found {found} usable stories from the last {state['plan'].lookback_days} "
            f"days, and an issue needs {self.settings.min_stories}. Try a broader goal, or check "
            "that this computer can reach the news sources."
        )

    # --- Writing and review -------------------------------------------------

    def summarize(self, state: AgentState) -> dict:
        chosen = [state["articles"][key] for key in state["selected"]]
        emit("stage", "write", "Writing the issue")
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(summarize_article, self.llm, a, state["plan"]) for a in chosen]
            summaries = [job.result() for job in jobs]
        emit("tool", "write", f"Summarized {len(summaries)} articles", tool="summarize_article")
        return {"summaries": summaries}

    def write(self, state: AgentState) -> dict:
        """Write the first draft, or revise the last one using the review and any feedback."""
        plan = state["plan"]
        payload: dict[str, Any] = {
            "newsletter_name": plan.newsletter_name,
            "topic": plan.topic,
            "audience": plan.audience,
            "tone": plan.tone,
            "summaries": [summary.model_dump() for summary in state["summaries"]],
        }
        previous = state.get("draft")
        if previous is None:
            draft = self.llm.structured(Draft, prompts.WRITE, payload)
            emit("note", "write", f"First draft ready: “{draft.subject}”")
            return {"draft": draft, "revisions": 0}

        feedback = state.get("human_feedback", "")
        emit("stage", "write", "Revising the draft")
        payload |= {
            "previous_draft": previous.model_dump(),
            "issues_to_fix": state["reviews"][-1].issues,
            "editor_feedback": feedback,
        }
        draft = self.llm.structured(Draft, prompts.REVISE, payload)
        # A person's feedback starts a fresh round of automatic revisions.
        revisions = 0 if feedback else state["revisions"] + 1
        return {"draft": draft, "revisions": revisions, "human_feedback": ""}

    def review(self, state: AgentState) -> dict:
        """Self-critique: rules checked in code, then a scored review by the model."""
        draft, articles = state["draft"], state["articles"]
        previous = state.get("reviews", [])
        emit("stage", "review", "Reviewing the draft")
        failed = check_draft(draft, articles, self.settings)
        critique = self.llm.structured(
            Critique,
            prompts.CRITIQUE,
            {
                "goal": state["goal"],
                "audience": state["plan"].audience,
                "draft": draft.model_dump(),
                "failed_checks": [check.message for check in failed],
                "sources": {
                    story.article_id: articles[story.article_id].text[:3000]
                    for story in draft.stories
                    if story.article_id in articles
                },
            },
        )
        good_enough = min(critique.scores.values()) >= self.settings.passing_score
        review = Review(
            round=len(previous) + 1,
            critique=critique,
            failed_checks=failed,
            passed=good_enough and not failed,
        )
        emit(
            "review",
            "review",
            f"Review {review.round}: {'passed' if review.passed else 'needs work'}",
            passed=review.passed,
            scores=critique.scores,
            issues=review.issues,
        )
        return {"reviews": [*previous, review]}

    def approve_draft(self, state: AgentState) -> dict:
        if state["mode"] == "autonomous":
            return {}
        html, _ = render_newsletter(state["draft"], state["plan"], state["articles"], self.settings)
        decision = Decision.model_validate(
            interrupt(
                {
                    "kind": "draft",
                    "subject": state["draft"].subject,
                    "preheader": state["draft"].preheader,
                    "html": html,
                    "issues": state["reviews"][-1].issues,
                }
            )
        )
        if decision.action == "cancel":
            emit("note", "review", "You stopped the run")
            return {"status": "cancelled"}
        if decision.action == "revise":
            emit("note", "review", "You asked for changes")
            return {"human_feedback": decision.feedback}
        emit("note", "review", "You approved the issue")
        return {}

    # --- Output -------------------------------------------------------------

    def publish(self, state: AgentState) -> dict:
        """Render the issue, save it and simulate sending it."""
        draft, plan, articles = state["draft"], state["plan"], state["articles"]
        emit("stage", "send", "Preparing the email")
        html, markdown = render_newsletter(draft, plan, articles, self.settings)
        emit("tool", "send", "Generated HTML and Markdown", tool="render_newsletter")

        folder = self.settings.output_dir / state["run_id"]
        folder.mkdir(parents=True, exist_ok=True)
        files = {
            "html": self._save(folder / "newsletter.html", html),
            "markdown": self._save(folder / "newsletter.md", markdown),
        }
        update: dict[str, Any] = {"subject": draft.subject, "html": html, "markdown": markdown}

        # Unattended, a draft with a serious problem is kept back. A person may overrule that.
        review = state["reviews"][-1]
        if state["mode"] == "autonomous" and review.blocked:
            emit("note", "send", "Not sent: the draft still has problems that need a person")
            update["status"] = "held"
        else:
            delivery, sent_files = simulate_send(
                draft.subject, html, markdown, folder, self.settings
            )
            files |= sent_files
            emit(
                "tool",
                "send",
                f"Simulated sending to {delivery.recipients} subscribers",
                tool="send_newsletter",
                recipients=delivery.recipients,
            )
            update |= {"status": "sent", "delivery": delivery}

        files["report"] = str(folder / "report.json")
        update["files"] = files
        self._save(folder / "report.json", self._report(state, update))
        return update

    @staticmethod
    def _save(path: Path, text: str) -> str:
        path.write_text(text, encoding="utf-8")
        return str(path)

    def _report(self, state: AgentState, update: dict) -> str:
        """A record of how the issue was made, for auditing and the past-issues list."""
        used = [
            state["articles"][s.article_id]
            for s in state["draft"].stories
            if s.article_id in state["articles"]
        ]
        delivery = update.get("delivery")
        return json.dumps(
            {
                "run_id": state["run_id"],
                "goal": state["goal"],
                "mode": state["mode"],
                "model": self.llm.label,
                "status": update["status"],
                "subject": update["subject"],
                "preheader": state["draft"].preheader,
                "plan": state["plan"].model_dump(),
                "sources": [a.model_dump(mode="json", exclude={"content"}) for a in used],
                "articles_considered": len(state["articles"]),
                "reviews": [r.model_dump(mode="json") for r in state["reviews"]],
                "delivery": delivery.model_dump(mode="json") if delivery else None,
            },
            indent=2,
            ensure_ascii=False,
        )
