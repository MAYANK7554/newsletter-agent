"""The public entry point: ``run_newsletter_agent(goal)`` does the whole job."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from uuid import uuid4

from langgraph.types import Command

from .config import Settings
from .errors import AgentError
from .graph import build_graph
from .llm import LLM, create_llm
from .schemas import Decision, Event, Mode, NewsletterResult
from .tools.sources import NewsSources, create_sources
from .tools.subscribers import require_subscribers

MAX_GOAL_CHARS = 500
OnEvent = Callable[[Event], None]
Approver = Callable[[dict], Decision]


def new_run_id() -> str:
    return f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"


class NewsletterAgent:
    """Runs the workflow and reports progress as events.

    ``start`` and ``resume`` check their input at once, then return an iterator of events that
    ends when the run finishes or needs a decision. The command line and the web app are both
    thin layers over these two methods.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        llm: LLM | None = None,
        sources: NewsSources | None = None,
    ):
        self.settings = settings or Settings()
        self.llm = llm or create_llm(self.settings)
        self.graph = build_graph(self.llm, sources or create_sources(self.settings), self.settings)

    def start(self, goal: str, mode: Mode, run_id: str) -> Iterator[Event]:
        goal = goal.strip()
        if not goal:
            raise AgentError("Enter a goal for the newsletter.")
        if len(goal) > MAX_GOAL_CHARS:
            raise AgentError(f"Keep the goal under {MAX_GOAL_CHARS} characters.")
        require_subscribers(self.settings.subscribers_file)  # Fail now, not after the writing.
        return self._run({"run_id": run_id, "goal": goal, "mode": mode}, run_id)

    def resume(self, run_id: str, decision: Decision) -> Iterator[Event]:
        """Continue a paused run with a person's decision."""
        pending = self.pending(run_id)
        if pending is None:
            raise AgentError("This run is not waiting for a decision.")
        if decision.action == "revise":
            if pending["kind"] == "plan":
                raise AgentError("Edit the plan and approve it, or stop the run.")
            if not decision.feedback.strip():
                raise AgentError("Describe the changes you want.")
        return self._run(Command(resume=decision.model_dump()), run_id)

    def pending(self, run_id: str) -> dict | None:
        """What the run is waiting for, or None."""
        snapshot = self.graph.get_state(self._config(run_id))
        return snapshot.interrupts[0].value if snapshot.interrupts else None

    def result(self, run_id: str) -> NewsletterResult:
        state = self.graph.get_state(self._config(run_id)).values
        draft = state.get("draft")
        used = [story.article_id for story in draft.stories] if draft else []
        articles = state.get("articles", {})
        return NewsletterResult(
            run_id=run_id,
            status=state.get("status") or ("waiting" if self.pending(run_id) else "running"),
            sources=[articles[key] for key in used if key in articles],
            **{
                key: state[key]
                for key in ("subject", "html", "markdown", "files", "plan", "reviews", "delivery")
                if key in state
            },
        )

    def _run(self, graph_input: dict | Command, run_id: str) -> Iterator[Event]:
        for event in self.graph.stream(graph_input, self._config(run_id), stream_mode="custom"):
            yield Event.model_validate(event)
        if pending := self.pending(run_id):
            what = "the plan" if pending["kind"] == "plan" else "the issue"
            yield Event(type="approval", message=f"Waiting for you to approve {what}", data=pending)
            return
        result = self.result(run_id)
        messages = {
            "sent": f"Sent (simulated): “{result.subject}”",
            "held": "Finished, but held back for a person to check",
            "cancelled": "Stopped",
        }
        yield Event(
            type="done",
            message=messages.get(result.status, "Finished"),
            data={"status": result.status},
        )

    @staticmethod
    def _config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}, "recursion_limit": 100}


def run_newsletter_agent(
    goal: str,
    mode: Mode = "autonomous",
    *,
    approver: Approver | None = None,
    on_event: OnEvent | None = None,
    agent: NewsletterAgent | None = None,
) -> NewsletterResult:
    """Research, write, review and send one newsletter.

    Args:
        goal: What you want, in plain English.
        mode: ``"autonomous"`` runs start to finish. ``"human"`` pauses for approval of the plan
            and of the finished issue.
        approver: Called at each pause in human mode. Asks in the terminal by default.
        on_event: Called with each progress event.
        agent: Reuse an agent instead of building one from the environment.
    """
    if mode not in ("autonomous", "human"):
        raise ValueError('mode must be "autonomous" or "human"')
    if mode == "human" and approver is None:
        from .cli import ask_in_terminal

        approver = ask_in_terminal

    agent = agent or NewsletterAgent()
    run_id = new_run_id()
    events = agent.start(goal, mode, run_id)
    while True:
        for event in events:
            if on_event:
                on_event(event)
        pending = agent.pending(run_id)
        if pending is None:
            return agent.result(run_id)
        events = agent.resume(run_id, approver(pending))
