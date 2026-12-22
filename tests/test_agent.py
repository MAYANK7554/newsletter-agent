"""The whole workflow, run offline."""

import json
from email import message_from_bytes, policy
from pathlib import Path

import pytest
from conftest import GOAL
from langchain_core.messages import AIMessage

from newsletter_agent import run_newsletter_agent
from newsletter_agent.demo import DemoLLM, DemoSources
from newsletter_agent.errors import AgentError
from newsletter_agent.schemas import Critique, Decision, Draft
from newsletter_agent.tools.http import FetchError


def approve(_pending):
    return Decision(action="approve")


def test_autonomous_run_does_the_full_job(make_agent):
    events = []
    result = run_newsletter_agent(GOAL, agent=make_agent(), on_event=events.append)

    assert result.status == "sent"
    assert 5 <= len(result.sources) <= 7
    assert result.delivery.recipients == 2
    stages = list(dict.fromkeys(event.stage for event in events if event.type == "stage"))
    assert stages == ["plan", "research", "select", "write", "review", "send"]
    tools = {event.data["tool"] for event in events if event.type == "tool"}
    assert {
        "search_hacker_news",
        "search_news_feeds",
        "read_article",
        "summarize_article",
        "render_newsletter",
        "send_newsletter",
    } == tools
    assert all(Path(path).is_file() for path in result.files.values())


def test_saved_email_is_complete(make_agent):
    result = run_newsletter_agent(GOAL, agent=make_agent())
    email = message_from_bytes(Path(result.files["email"]).read_bytes(), policy=policy.default)

    assert email["Subject"] == result.subject
    assert "asha@example.com" not in str(email), "subscribers must not see each other"
    html = email.get_body(("html",)).get_content()
    assert all(source.url in html for source in result.sources)
    report = json.loads(Path(result.files["report"]).read_text())
    assert report["status"] == "sent" and len(report["reviews"]) == 2


def test_failed_review_triggers_a_revision(make_agent):
    result = run_newsletter_agent(GOAL, agent=make_agent())
    first, second = result.reviews
    assert not first.passed and any("subject line" in issue for issue in first.issues)
    assert second.passed and len(result.subject) <= 60


def test_revisions_stop_at_the_limit(make_agent):
    class NeverSatisfied(DemoLLM):
        def _critique(self, payload):
            return Critique(relevance=3, accuracy=3, clarity=3, engagement=3, issues=["Redo it"])

    result = run_newsletter_agent(GOAL, agent=make_agent(NeverSatisfied(0), max_revisions=2))
    assert len(result.reviews) == 3
    assert result.status == "sent"


def test_autonomous_mode_holds_back_a_broken_draft(make_agent):
    class DropsStories(DemoLLM):
        def _draft(self, payload) -> Draft:
            draft = super()._draft(payload)
            return draft.model_copy(update={"stories": draft.stories[:2]})

    result = run_newsletter_agent(GOAL, agent=make_agent(DropsStories(0)))
    assert result.status == "held"
    assert result.delivery is None and "email" not in result.files


def test_human_mode_pauses_twice_and_uses_the_edited_plan(make_agent):
    seen = []

    def approver(pending):
        seen.append(pending["kind"])
        if pending["kind"] == "plan":
            return Decision(
                action="approve", plan={**pending["plan"], "newsletter_name": "Edited Name"}
            )
        return Decision(action="approve")

    result = run_newsletter_agent(GOAL, "human", approver=approver, agent=make_agent())
    assert seen == ["plan", "draft"]
    assert result.status == "sent" and "Edited Name" in result.html


def test_human_feedback_reaches_the_writer(make_agent):
    class Recorder(DemoLLM):
        feedback = []

        def _draft(self, payload):
            self.feedback.append(payload.get("editor_feedback"))
            return super()._draft(payload)

    answers = iter(
        [
            Decision(action="approve"),
            Decision(action="revise", feedback="Shorter"),
            Decision(action="approve"),
        ]
    )
    llm = Recorder(0)
    result = run_newsletter_agent(
        GOAL, "human", approver=lambda _: next(answers), agent=make_agent(llm)
    )
    assert "Shorter" in llm.feedback
    assert result.status == "sent"


@pytest.mark.parametrize("stop_at", ["plan", "draft"])
def test_human_can_stop_the_run(make_agent, settings, stop_at):
    def approver(pending):
        return Decision(action="cancel" if pending["kind"] == stop_at else "approve")

    result = run_newsletter_agent(GOAL, "human", approver=approver, agent=make_agent())
    assert result.status == "cancelled"
    assert not settings.output_dir.exists()


def test_search_widens_and_then_explains_the_failure(make_agent):
    class NoNews(DemoSources):
        lookbacks = []

        def hacker_news(self, query, days):
            self.lookbacks.append(days)
            return []

        def feeds(self, query, days):
            return []

    sources = NoNews(0)
    with pytest.raises(AgentError, match="broader goal"):
        run_newsletter_agent(GOAL, agent=make_agent(sources=sources))
    assert sources.lookbacks[0] == 7


def test_widening_leaves_no_unanswered_tool_calls(make_agent):
    """Providers reject a conversation where a tool call never got a reply."""

    class KeepsSearching(DemoLLM):
        def next_step(self, messages, tools):
            answered = {m.tool_call_id for m in messages if m.type == "tool"}
            asked = {c["id"] for m in messages if m.type == "ai" for c in m.tool_calls}
            assert asked <= answered
            call = {
                "name": "search_news_feeds",
                "args": {"query": "nothing"},
                "id": f"call-{len(messages)}",
            }
            return AIMessage("", tool_calls=[call])

    agent = make_agent(KeepsSearching(0), max_research_turns=2)
    with pytest.raises(AgentError, match="broader goal"):
        run_newsletter_agent(GOAL, agent=agent)


def test_unreadable_articles_fall_back_to_their_snippet(make_agent):
    class Unreadable(DemoSources):
        def read(self, article):
            raise FetchError("blocked")

    assert run_newsletter_agent(GOAL, agent=make_agent(sources=Unreadable(0))).status == "sent"


@pytest.mark.parametrize("goal", ["", "   ", "x" * 501])
def test_bad_goals_are_refused(make_agent, goal):
    with pytest.raises(AgentError):
        run_newsletter_agent(goal, agent=make_agent())
