"""Rules a draft must meet, checked in code so the reviewer can't overlook them."""

import re
from collections import Counter

from .config import Settings
from .schemas import Article, Check, Draft

MAX_SUBJECT = 60
MAX_PREHEADER = 110
MAX_SUMMARY_WORDS = 90

LINK = re.compile(r"https?://|www\.", re.IGNORECASE)
MARKUP = re.compile(r"</?[a-z][^>]*>|\]\(|\*\*", re.IGNORECASE)
CLICHES = re.compile(
    r"\b(?:game[- ]chang\w+|revolutioni[sz]\w+|delv(?:e|es|ing)|fast[- ]paced|ever[- ]evolving"
    r"|cutting[- ]edge|groundbreaking|paradigm shift|buckle up|dive in(?:to)?)\b",
    re.IGNORECASE,
)
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set[str]:
    """Figures worth verifying. Single digits are skipped: writers spell them either way."""
    found = (match.replace(",", "") for match in NUMBER.findall(text))
    return {number for number in found if len(number) > 1}


def check_draft(draft: Draft, articles: dict[str, Article], settings: Settings) -> list[Check]:
    """Return every rule the draft breaks, blocking problems first."""
    blocking: list[str] = []
    minor: list[str] = []

    count, low, high = len(draft.stories), settings.min_stories, settings.max_stories
    if not low <= count <= high:
        blocking.append(f"The issue has {count} stories; it needs {low}-{high}.")
    for article_id, uses in Counter(story.article_id for story in draft.stories).items():
        if article_id not in articles:
            blocking.append(f'Story "{article_id}" does not match any researched source.')
        elif uses > 1:
            blocking.append(f'Source "{articles[article_id].title}" is used {uses} times.')

    if not draft.subject.strip():
        blocking.append("The subject line is empty.")
    elif len(draft.subject) > MAX_SUBJECT:
        minor.append(
            f"The subject line has {len(draft.subject)} characters; "
            f"inboxes cut it off after about {MAX_SUBJECT}."
        )
    if len(draft.preheader) > MAX_PREHEADER:
        minor.append(
            f"The preview line has {len(draft.preheader)} characters; keep it to {MAX_PREHEADER}."
        )

    copy = [draft.subject, draft.preheader, draft.intro, draft.closing]
    for story in draft.stories:
        copy += [story.headline, story.summary, story.why_it_matters]
    if any(LINK.search(text) for text in copy):
        blocking.append("The text contains a link. Links are added from verified sources only.")
    if any(MARKUP.search(text) for text in copy):
        minor.append("The text contains HTML or Markdown. Use plain sentences.")
    if stock := sorted({m.lower() for text in copy for m in CLICHES.findall(text)}):
        minor.append(f"Replace these stock phrases with plain wording: {', '.join(stock)}.")

    for story in draft.stories:
        if not story.headline.strip() or not story.summary.strip():
            blocking.append(f'Story "{story.article_id}" is missing its headline or summary.')
        words = len(story.summary.split())
        if words > MAX_SUMMARY_WORDS:
            minor.append(
                f'The summary of "{story.headline}" has {words} words; '
                f"keep it under {MAX_SUMMARY_WORDS}."
            )
        if article := articles.get(story.article_id):
            claimed = _numbers(f"{story.headline} {story.summary} {story.why_it_matters}")
            unsupported = claimed - _numbers(f"{article.title} {article.snippet} {article.content}")
            if unsupported:
                figures = ", ".join(sorted(unsupported))
                minor.append(f'"{story.headline}" uses figures not found in its source: {figures}.')

    return [Check(message=text, blocking=True) for text in blocking] + [
        Check(message=text) for text in minor
    ]
