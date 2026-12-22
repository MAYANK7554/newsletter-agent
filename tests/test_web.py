"""The web API, including the live stream and approvals."""

import json

import pytest
from conftest import GOAL
from fastapi.testclient import TestClient

from newsletter_agent.demo import DemoSources
from newsletter_agent.errors import AgentError
from newsletter_agent.schemas import Decision
from newsletter_agent.web.runs import RunManager
from newsletter_agent.web.server import create_app


@pytest.fixture
def client(make_agent):
    return TestClient(create_app(make_agent()))


def all_events(client, run_id, after=0):
    """Read the live stream to its end."""
    response = client.get(f"/api/runs/{run_id}/events", headers={"Last-Event-ID": str(after)})
    lines = response.text.splitlines()
    return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]


def test_autonomous_run_over_http(client):
    run_id = client.post("/api/runs", json={"goal": GOAL}).json()["run_id"]
    events = all_events(client, run_id)
    assert events[-1]["data"]["status"] == "sent"
    assert all_events(client, run_id, after=len(events) - 1) == events[-1:], "reconnects resume"

    assert client.get(f"/api/runs/{run_id}").json()["status"] == "sent"
    issue = client.get(f"/api/issues/{run_id}").json()
    assert issue["delivery"]["recipients"] == 2
    [row] = client.get("/api/issues").json()
    assert row == {
        "id": run_id,
        "title": issue["subject"],
        "mode": "autonomous",
        "status": "sent",
        "stories": 7,
        "score": 8.8,
    }
    assert issue["activity"][-1]["type"] == "done"
    page = client.get(f"/api/issues/{run_id}/html")
    assert "sandbox" in page.headers["Content-Security-Policy"]
    assert client.get(f"/api/issues/{run_id}/email?download=true").status_code == 200


def test_human_run_waits_for_each_decision(make_agent):
    manager = RunManager(make_agent())
    run = manager.start(GOAL, "human")
    kinds = []
    for _, event in manager.follow(run, 0):
        if event.type == "approval":
            kinds.append(event.data["kind"])
            assert run.status == "waiting" and not run.active
            manager.resume(run, Decision(action="approve"))
    assert kinds == ["plan", "draft"]
    assert run.events[-1].data["status"] == "sent"
    with pytest.raises(AgentError, match="not waiting"):
        manager.resume(run, Decision(action="approve"))


def test_failed_run_reports_a_readable_error(make_agent):
    class NoNews(DemoSources):
        def _search(self, *_):
            return []

    client = TestClient(create_app(make_agent(sources=NoNews(0))))
    run_id = client.post("/api/runs", json={"goal": GOAL}).json()["run_id"]
    events = all_events(client, run_id)
    assert events[-1]["type"] == "error" and "broader goal" in events[-1]["message"]


def test_bad_requests_are_refused(client):
    assert client.post("/api/runs", json={"goal": ""}).status_code == 422
    assert client.post("/api/runs", json={"goal": "  "}).status_code == 409
    assert client.post("/api/runs", json={"goal": GOAL, "mode": "other"}).status_code == 422
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/issues/..%2f..%2fdata/html").status_code == 404
    assert client.get("/api/issues/20260101-000000-abcdef/html").status_code == 404


def test_page_loads(client):
    assert "Newsletter Agent" in client.get("/").text
    assert client.get("/api/config").json()["demo"] is True


def test_subscriber_api(client):
    added = client.post("/api/subscribers", json={"name": "Mei", "email": "mei@example.com"})
    assert added.status_code == 201
    assert client.get("/api/config").json()["subscribers"] == 3
    repeat = client.post("/api/subscribers", json={"email": "MEI@example.com"})
    assert repeat.status_code == 409 and "already" in repeat.json()["detail"]
    assert client.delete("/api/subscribers/mei@example.com").status_code == 204
    assert client.delete("/api/subscribers/mei@example.com").status_code == 404


def test_config_never_exposes_keys(make_agent):
    agent = make_agent(google_api_key="very-secret", tavily_api_key="also-secret")
    body = TestClient(create_app(agent)).get("/api/config")
    assert body.json()["keys"]["google"] is True
    assert "secret" not in body.text


def test_public_mode_protects_subscribers_and_quota(make_agent):
    client = TestClient(create_app(make_agent(public_mode=True, max_runs_per_day=1)))
    assert client.get("/api/subscribers").json()[0]["email"] == "a***@example.com"
    assert client.post("/api/subscribers", json={"email": "x@example.com"}).status_code == 403
    assert client.delete("/api/subscribers/asha@example.com").status_code == 403
    assert client.post("/api/runs", json={"goal": GOAL}).status_code == 201
    refused = client.post("/api/runs", json={"goal": GOAL})
    assert refused.status_code == 409 and "up to 1 issues a day" in refused.json()["detail"]
