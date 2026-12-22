"""Runs agents in background threads and keeps their events for the browser."""

import json
import logging
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ..agent import NewsletterAgent, new_run_id
from ..errors import AgentError, explain
from ..schemas import Decision, Event, Mode

logger = logging.getLogger(__name__)
MAX_ACTIVE_RUNS = 3
MAX_KEPT_RUNS = 50


@dataclass
class Run:
    id: str
    goal: str
    mode: Mode
    active: bool = True
    events: list[Event] = field(default_factory=list)
    changed: threading.Condition = field(default_factory=threading.Condition)

    @property
    def finished(self) -> bool:
        return bool(self.events) and self.events[-1].type in ("done", "error")

    @property
    def status(self) -> str:
        last = self.events[-1] if self.events else None
        if last and last.type == "error":
            return "failed"
        if last and last.type == "done":
            return last.data["status"]
        return "waiting" if last and last.type == "approval" and not self.active else "running"

    def add(self, event: Event) -> None:
        with self.changed:
            self.events.append(event)
            self.changed.notify_all()


class RunManager:
    """Starts and resumes runs. A paused run holds no thread; it waits in the checkpointer."""

    def __init__(self, agent: NewsletterAgent):
        self.agent = agent
        self.runs: dict[str, Run] = {}
        self.lock = threading.Lock()
        self.day = datetime.now(UTC).date()
        self.started_today = 0

    def start(self, goal: str, mode: Mode) -> Run:
        with self.lock:
            if sum(run.active for run in self.runs.values()) >= MAX_ACTIVE_RUNS:
                raise AgentError("Three runs are already in progress. Wait for one to finish.")
            self._check_daily_limit()
            run = Run(id=new_run_id(), goal=goal, mode=mode)
            events = self.agent.start(goal, mode, run.id)
            self.runs[run.id] = run
            self.started_today += 1
            self._forget_old_runs()
        self._launch(run, events)
        return run

    def resume(self, run: Run, decision: Decision) -> None:
        with self.lock:
            if run.active or run.finished:
                raise AgentError("This run is not waiting for a decision.")
            events = self.agent.resume(run.id, decision)
            run.active = True
        self._launch(run, events)

    def follow(self, run: Run, after: int, heartbeat: float = 15) -> Iterator[tuple[int, Event]]:
        """Yield events after position ``after``, waiting for new ones until the run ends.

        Yields ``(-1, ...)`` when nothing has happened for a while, to keep connections open.
        """
        position = after
        while True:
            with run.changed:
                if position >= len(run.events) and not run.finished:
                    run.changed.wait(heartbeat)
                batch = run.events[position:]
                finished = run.finished
            for event in batch:
                position += 1
                yield position, event
            if finished:
                return
            if not batch:
                yield -1, Event(type="note", message="")

    def _launch(self, run: Run, events: Iterator[Event]) -> None:
        def work() -> None:
            closing: Event | None = None
            try:
                for event in events:
                    # Announced last, so the run accepts a decision by the time it is shown.
                    if event.type in ("approval", "done"):
                        closing = event
                    else:
                        run.add(event)
            except Exception as exc:
                logger.exception("Run %s failed", run.id)
                closing = Event(type="error", message=explain(exc))
            if closing and closing.type == "done":
                self._save_activity([*run.events, closing], run.id)
            run.active = False
            if closing:
                run.add(closing)

        threading.Thread(target=work, name=f"run-{run.id}", daemon=True).start()

    def _check_daily_limit(self) -> None:
        """Stop visitors to a hosted copy from using up the model quota."""
        today = datetime.now(UTC).date()
        if today != self.day:
            self.day, self.started_today = today, 0
        limit = self.agent.settings.max_runs_per_day
        if limit and self.started_today >= limit:
            raise AgentError(f"This site makes up to {limit} issues a day. Try again tomorrow.")

    def _save_activity(self, events: list[Event], run_id: str) -> None:
        """Keep the log beside the issue, so it can still be read after a restart."""
        folder = self.agent.settings.output_dir / run_id
        if folder.is_dir():
            log = [event.model_dump(mode="json") for event in events if event.type != "approval"]
            (folder / "activity.json").write_text(
                json.dumps(log, indent=1, ensure_ascii=False), encoding="utf-8"
            )

    def _forget_old_runs(self) -> None:
        finished = [run_id for run_id, run in self.runs.items() if run.finished]
        for run_id in finished[: max(0, len(self.runs) - MAX_KEPT_RUNS)]:
            del self.runs[run_id]
            self.agent.graph.checkpointer.delete_thread(run_id)
