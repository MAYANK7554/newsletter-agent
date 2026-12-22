"""The web app: a small JSON API, a live event stream and one static page."""

import json
import re
import threading
from collections.abc import Iterator
from email.utils import formataddr
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..agent import MAX_GOAL_CHARS, NewsletterAgent
from ..cli import DEFAULT_GOAL
from ..errors import AgentError
from ..schemas import Decision, Mode
from ..tools.subscribers import add_subscriber, read_subscribers, remove_subscriber
from .runs import Run, RunManager

STATIC = Path(__file__).parent / "static"
RUN_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")
MAX_LISTED = 200
KEYED_PROVIDERS = ("google", "openai", "anthropic", "xai")
DOWNLOADS = {
    "html": ("newsletter.html", "text/html"),
    "markdown": ("newsletter.md", "text/markdown"),
    "email": ("email.eml", "message/rfc822"),
}


class NewSubscriber(BaseModel):
    name: str = Field(default="", max_length=100)
    email: str = Field(max_length=254)


class StartRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=MAX_GOAL_CHARS)
    mode: Mode = "autonomous"


def mask_email(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


def create_app(agent: NewsletterAgent | None = None) -> FastAPI:
    agent = agent or NewsletterAgent()
    settings = agent.settings
    manager = RunManager(agent)
    subscribers_lock = threading.Lock()
    app = FastAPI(title="Newsletter Agent", version="1.0.0")

    @app.exception_handler(AgentError)
    def agent_error(_: Request, exc: AgentError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    def get_run(run_id: str) -> Run:
        if run := manager.runs.get(run_id):
            return run
        raise HTTPException(404, "This run is no longer in memory.")

    @app.get("/api/config")
    def config() -> dict:
        """What the interface needs to know. API keys are never included."""
        return {
            "provider": settings.provider,
            "model": settings.model,
            "demo": settings.is_demo,
            "public": settings.public_mode,
            "keys": {name: bool(settings.api_key_for(name)) for name in KEYED_PROVIDERS},
            "web_search": bool(settings.tavily_api_key),
            "feeds": settings.rss_feeds,
            "requests_per_minute": settings.llm_requests_per_minute,
            "min_stories": settings.min_stories,
            "max_stories": settings.max_stories,
            "max_revisions": settings.max_revisions,
            "passing_score": settings.passing_score,
            "sender": formataddr((settings.sender_name, settings.sender_email)),
            "subscribers": len(read_subscribers(settings.subscribers_file)),
            "subscribers_file": str(settings.subscribers_file),
            "output_dir": str(settings.output_dir),
            "default_goal": DEFAULT_GOAL,
            "max_goal_chars": MAX_GOAL_CHARS,
        }

    @app.get("/api/subscribers")
    def list_subscribers() -> list[dict]:
        people = read_subscribers(settings.subscribers_file)
        if settings.public_mode:
            return [person | {"email": mask_email(person["email"])} for person in people]
        return people

    def require_private() -> None:
        if settings.public_mode:
            raise HTTPException(403, "The subscriber list can't be changed on the public site.")

    @app.post("/api/subscribers", status_code=201)
    def create_subscriber(person: NewSubscriber) -> dict:
        require_private()
        with subscribers_lock:
            add_subscriber(settings.subscribers_file, person.name, person.email)
        return person.model_dump()

    @app.delete("/api/subscribers/{email}", status_code=204)
    def delete_subscriber(email: str) -> None:
        require_private()
        with subscribers_lock:
            if not remove_subscriber(settings.subscribers_file, email):
                raise HTTPException(404, "This person is not on the list.")

    @app.post("/api/runs", status_code=201)
    def start_run(request: StartRequest) -> dict:
        run = manager.start(request.goal, request.mode)
        return {"run_id": run.id}

    @app.get("/api/runs/{run_id}")
    def show_run(run_id: str) -> dict:
        run = get_run(run_id)
        return {"goal": run.goal, "mode": run.mode, "status": run.status}

    @app.get("/api/runs/{run_id}/events")
    def stream_events(
        run_id: str, last_event_id: int = Header(default=0, ge=0)
    ) -> StreamingResponse:
        run = get_run(run_id)

        def stream() -> Iterator[str]:
            for position, event in manager.follow(run, last_event_id):
                if position < 0:
                    yield ": waiting\n\n"
                else:
                    yield f"id: {position}\ndata: {json.dumps(event.model_dump(mode='json'))}\n\n"

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
        )

    @app.post("/api/runs/{run_id}/decision", status_code=202)
    def decide(run_id: str, decision: Decision) -> dict:
        manager.resume(get_run(run_id), decision)
        return {"run_id": run_id}

    def read_json(run_id: str, name: str) -> Any:
        path = settings.output_dir / run_id / name
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @app.get("/api/issues")
    def list_issues() -> list[dict]:
        """Everything worth listing, newest first: runs in memory and finished issues on disk."""
        rows = {
            run.id: {
                "id": run.id,
                "title": run.goal,
                "mode": run.mode,
                "status": run.status,
                "stories": None,
                "score": None,
            }
            for run in list(manager.runs.values())
        }
        for path in settings.output_dir.glob("*/report.json"):
            if not (report := read_json(path.parent.name, "report.json")):
                continue
            scores = [
                score
                for name, score in report["reviews"][-1]["critique"].items()
                if name != "issues"
            ]
            rows[path.parent.name] = {
                "id": path.parent.name,
                "title": report["subject"],
                "mode": report["mode"],
                "status": report["status"],
                "stories": len(report["sources"]),
                "score": round(sum(scores) / len(scores), 1),
            }
        return sorted(rows.values(), key=lambda row: row["id"], reverse=True)[:MAX_LISTED]

    @app.get("/api/issues/{run_id}")
    def show_issue(run_id: str) -> dict:
        report = read_json(run_id, "report.json") if RUN_ID.fullmatch(run_id) else None
        if report is None:
            raise HTTPException(404, "This issue does not exist.")
        return report | {"activity": read_json(run_id, "activity.json") or []}

    @app.get("/api/issues/{run_id}/{kind}")
    def issue_file(run_id: str, kind: Literal["html", "markdown", "email"], download: bool = False):
        name, media_type = DOWNLOADS[kind]
        path = settings.output_dir / run_id / name
        if not RUN_ID.fullmatch(run_id) or not path.is_file():
            raise HTTPException(404, "This file does not exist.")
        if kind == "html" and not download:
            # The issue contains text from the web, so it is shown with scripts disabled.
            return HTMLResponse(
                path.read_text(encoding="utf-8"),
                headers={
                    "Content-Security-Policy": "sandbox allow-popups; default-src 'none'; "
                    "style-src 'unsafe-inline'"
                },
            )
        return FileResponse(path, media_type=media_type, filename=name)

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app
