"""HTML generator tool: turns an approved draft into email HTML and Markdown."""

import re
from datetime import date
from functools import cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from ..config import Settings
from ..schemas import Article, Draft, NewsletterPlan

TEMPLATES = Path(__file__).parent.parent / "templates"


def _markdown_escape(text: str) -> str:
    """Neutralise characters that would turn article text into markup."""
    return re.sub(r"([\\`*_\[\]<>#|])", r"\\\1", " ".join(text.split()))


@cache
def _environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html.j2"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["md"] = _markdown_escape
    env.filters["mdurl"] = lambda url: url.replace("(", "%28").replace(")", "%29")
    env.filters["day"] = lambda value: f"{value:%B} {value.day}, {value.year}"
    return env


def render_newsletter(
    draft: Draft, plan: NewsletterPlan, articles: dict[str, Article], settings: Settings
) -> tuple[str, str]:
    """Return the issue as ``(html, markdown)``. Links come from the sources, not the model."""
    stories = [
        {"item": story, "source": articles[story.article_id]}
        for story in draft.stories
        if story.article_id in articles
    ]
    context = {
        "draft": draft,
        "plan": plan,
        "stories": stories,
        "today": date.today(),
        "settings": settings,
    }
    env = _environment()
    return (
        env.get_template("newsletter.html.j2").render(context),
        env.get_template("newsletter.md.j2").render(context),
    )
