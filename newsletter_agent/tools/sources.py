"""Where news comes from: Hacker News, publisher RSS feeds and, optionally, Tavily."""

import calendar
import hashlib
import html
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import httpx
import trafilatura

from ..config import Settings
from ..schemas import Article
from .http import TIMEOUT, USER_AGENT, FetchError, fetch_public_page

HACKER_NEWS_API = "https://hn.algolia.com/api/v1/search"
TAVILY_API = "https://api.tavily.com/search"
# Feed titles are often written for search engines, so use the publication's real name.
PUBLISHERS = {
    "techcrunch.com": "TechCrunch",
    "technologyreview.com": "MIT Technology Review",
    "huggingface.co": "Hugging Face",
}
MAX_ARTICLE_CHARS = 8000
MAX_SNIPPET_CHARS = 600
# Words too common in AI news to tell two stories apart.
GENERIC_WORDS = {"ai", "the", "and", "for", "new", "news", "latest", "with", "from", "this", "week"}


class NewsSources(Protocol):
    """Search backends. Tests and demo mode supply their own."""

    has_web_search: bool

    def hacker_news(self, query: str, days: int) -> list[Article]: ...
    def feeds(self, query: str, days: int) -> list[Article]: ...
    def web(self, query: str, days: int) -> list[Article]: ...
    def read(self, article: Article) -> str: ...


def canonical_url(url: str) -> str:
    """Drop tracking parameters and fragments so one story keeps one address."""
    parts = urlsplit(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query)
        if not key.lower().startswith("utm_") and key.lower() not in {"ref", "fbclid", "gclid"}
    ]
    return urlunsplit(
        (parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), "")
    )


def article_id(url: str) -> str:
    """A short id derived from the URL, so the same story found twice is one entry."""
    return "a" + hashlib.sha256(canonical_url(url).encode()).hexdigest()[:7]


def plain_text(markup: str, limit: int = MAX_SNIPPET_CHARS) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", markup or ""))
    return " ".join(text.split())[:limit]


def make_article(title: str, url: str, **fields) -> Article | None:
    """Build an article, or return None if the result is unusable."""
    title = plain_text(title, 200)
    parts = urlsplit(url or "")
    if not title or parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    fields.setdefault("source", parts.hostname.removeprefix("www."))
    return Article(id=article_id(url), title=title, url=canonical_url(url), **fields)


def matches(query: str, text: str) -> bool:
    """True if the text mentions any distinctive word of the query."""
    words = {word.rstrip("s") for word in re.findall(r"[a-z0-9]+", query.lower())}
    words = {word for word in words if len(word) > 1 and word not in GENERIC_WORDS}
    text = text.lower()
    return not words or any(re.search(rf"\b{re.escape(word)}", text) for word in words)


class LiveSources:
    """Reads the live internet."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.has_web_search = bool(settings.tavily_api_key)
        self.client = httpx.Client(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        )

    def hacker_news(self, query: str, days: int) -> list[Article]:
        since = int((datetime.now(UTC) - timedelta(days=days)).timestamp())
        response = self.client.get(
            HACKER_NEWS_API,
            params={
                "query": query,
                "tags": "story",
                "numericFilters": f"created_at_i>{since},points>4",
                "hitsPerPage": 12,
            },
        )
        response.raise_for_status()
        found = [
            make_article(
                hit.get("title") or "",
                hit.get("url") or "",
                published_at=datetime.fromtimestamp(hit["created_at_i"], UTC),
                snippet=plain_text(hit.get("story_text") or ""),
                points=hit.get("points"),
            )
            for hit in response.json()["hits"]
        ]
        return [article for article in found if article]

    def feeds(self, query: str, days: int) -> list[Article]:
        with ThreadPoolExecutor(max_workers=4) as pool:
            batches = list(pool.map(self._read_feed, self.settings.rss_feeds))
        if all(batch is None for batch in batches):
            raise FetchError("None of the news feeds could be reached.")
        since = datetime.now(UTC) - timedelta(days=days)
        found = [
            article
            for batch in batches
            for article in batch or []
            if article.published_at
            and article.published_at >= since
            and matches(query, f"{article.title} {article.snippet}")
        ]
        return sorted(found, key=lambda article: article.published_at, reverse=True)[:15]

    def _read_feed(self, url: str) -> list[Article] | None:
        try:
            response = self.client.get(url)
            response.raise_for_status()
        except httpx.HTTPError:
            return None
        parsed = feedparser.parse(response.content)
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        publisher = PUBLISHERS.get(host) or plain_text(parsed.feed.get("title", ""), 80) or host
        articles = []
        for entry in parsed.entries:
            stamp = entry.get("published_parsed") or entry.get("updated_parsed")
            article = make_article(
                entry.get("title", ""),
                entry.get("link", ""),
                source=publisher,
                published_at=datetime.fromtimestamp(calendar.timegm(stamp), UTC) if stamp else None,
                snippet=plain_text(entry.get("summary", "")),
            )
            if article:
                articles.append(article)
        return articles

    def web(self, query: str, days: int) -> list[Article]:
        time_range = "day" if days <= 1 else "week" if days <= 7 else "month"
        response = self.client.post(
            TAVILY_API,
            headers={"Authorization": f"Bearer {self.settings.tavily_api_key}"},
            json={"query": query, "topic": "news", "time_range": time_range, "max_results": 10},
        )
        response.raise_for_status()
        found = [
            make_article(
                hit.get("title", ""),
                hit.get("url", ""),
                published_at=_parse_date(hit.get("published_date")),
                snippet=plain_text(hit.get("content", "")),
            )
            for hit in response.json()["results"]
        ]
        return [article for article in found if article]

    def read(self, article: Article) -> str:
        text = trafilatura.extract(fetch_public_page(article.url), include_comments=False)
        if not text:
            raise FetchError("No readable text was found on the page.")
        return text[:MAX_ARTICLE_CHARS]


def _parse_date(value: str | None) -> datetime | None:
    """Accept ISO 8601 or the RFC 2822 dates used by news feeds."""
    from email.utils import parsedate_to_datetime

    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            parsed = parse(value or "")
        except (ValueError, TypeError):
            continue
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def create_sources(settings: Settings) -> NewsSources:
    if settings.is_demo:
        from ..demo import DemoSources

        return DemoSources()
    return LiveSources(settings)
