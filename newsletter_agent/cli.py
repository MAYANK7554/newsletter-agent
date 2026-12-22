"""Command line: run the agent in the terminal, or start the web app."""

import argparse
import os
import sys

from .agent import NewsletterAgent, run_newsletter_agent
from .errors import explain
from .schemas import Decision, Event, NewsletterPlan

DEFAULT_GOAL = "Create a weekly newsletter on latest AI agent news and send it to our subscribers."


def print_event(event: Event) -> None:
    if event.type == "stage":
        print(f"\n{event.message}")
        return
    if event.type in ("approval", "done"):
        print(f"\n{event.message}")
        return
    print(f"  - {event.message}")
    if event.type == "review":
        print(
            "    " + ", ".join(f"{name} {score}/10" for name, score in event.data["scores"].items())
        )
        for issue in event.data["issues"]:
            print(f"    Fix: {issue}")


def ask_in_terminal(pending: dict) -> Decision:
    """Human-in-the-loop prompts for the terminal."""
    if pending["kind"] == "plan":
        plan = NewsletterPlan.model_validate(pending["plan"])
        print(f"\nPlan for {plan.newsletter_name}")
        print(f"  Topic:    {plan.topic}\n  Audience: {plan.audience}\n  Tone:     {plan.tone}")
        print(f"  Searches: {', '.join(plan.search_queries)}")
        answer = input("\nPress Enter to approve, type new searches (a, b, c), or q to stop: ")
        if answer.strip().lower() == "q":
            return Decision(action="cancel")
        if queries := [part.strip() for part in answer.split(",") if part.strip()]:
            plan = plan.model_copy(update={"search_queries": queries})
        return Decision(action="approve", plan=plan)

    print(f"\nSubject: {pending['subject']}")
    for issue in pending["issues"]:
        print(f"  Open issue: {issue}")
    answer = input("\nPress Enter to send, type the changes you want, or q to stop: ").strip()
    if answer.lower() == "q":
        return Decision(action="cancel")
    return Decision(action="revise", feedback=answer) if answer else Decision(action="approve")


def _run(args: argparse.Namespace) -> int:
    agent = NewsletterAgent()
    print(f"Model: {agent.llm.label}")
    if agent.settings.is_demo:
        print("Demo mode: no API key found, so the stories are invented samples.")
    result = run_newsletter_agent(
        args.goal, mode="human" if args.human else "autonomous", on_event=print_event, agent=agent
    )
    if result.files:
        print(f"\nSubject: {result.subject}")
        for name, path in result.files.items():
            print(f"  {name:<13} {path}")
    return 0 if result.status in ("sent", "cancelled") else 1


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run(
        "newsletter_agent.web.server:create_app", factory=True, host=args.host, port=args.port
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="newsletter-agent", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="create one newsletter in the terminal")
    run.add_argument("goal", nargs="?", default=DEFAULT_GOAL, help="what you want, in English")
    run.add_argument("--human", action="store_true", help="approve the plan and the final issue")
    run.set_defaults(handler=_run)

    serve = commands.add_parser("serve", help="start the web app")
    serve.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    serve.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    serve.set_defaults(handler=_serve)

    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    except Exception as exc:  # noqa: BLE001 - the terminal shows one clear line, not a traceback
        if os.environ.get("DEBUG"):
            raise
        print(f"\nError: {explain(exc)}", file=sys.stderr)
        return 1
