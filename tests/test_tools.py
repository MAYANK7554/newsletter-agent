"""Search parsing, page fetching, checks and rendering."""

import time
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest

from newsletter_agent.errors import AgentError
from newsletter_agent.quality import check_draft
from newsletter_agent.schemas import Article, Draft, DraftStory, NewsletterPlan
from newsletter_agent.tools import http
from newsletter_agent.tools.renderer import render_newsletter
from newsletter_agent.tools.sender import simulate_send
from newsletter_agent.tools.sources import LiveSources, article_id, make_article, matches
from newsletter_agent.tools.subscribers import (
    add_subscriber,
    read_subscribers,
    remove_subscriber,
    require_subscribers,
)

NOW = datetime.now(UTC)
RSS = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>Tech Site</title>
<item><title>New agent &amp;amp; tools</title><link>https://site.test/a?utm_source=rss</link>
<description>&lt;p&gt;An &lt;b&gt;agent&lt;/b&gt; story&lt;/p&gt;</description>
<pubDate>{format_datetime(NOW)}</pubDate></item>
<item><title>Old agent story</title><link>https://site.test/b</link>
<pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
<item><title>Phone review</title><link>https://site.test/c</link>
<pubDate>{format_datetime(NOW)}</pubDate></item></channel></rss>"""


def live_sources(settings, handler, **overrides) -> LiveSources:
    sources = LiveSources(settings.model_copy(update=overrides))
    sources.client = httpx.Client(transport=httpx.MockTransport(handler))
    return sources


# --- Search ---


def test_hacker_news_results_are_parsed(settings):
    def handler(request):
        assert "created_at_i>" in request.url.params["numericFilters"]
        hits = [
            {
                "title": "Agent launch",
                "url": "https://x.test/1",
                "points": 90,
                "created_at_i": int(time.time()),
            },
            {"title": "Ask HN: no link", "url": None, "created_at_i": int(time.time())},
        ]
        return httpx.Response(200, json={"hits": hits})

    [article] = live_sources(settings, handler).hacker_news("agent", 7)
    assert (article.title, article.source, article.points) == ("Agent launch", "x.test", 90)


def test_feeds_keep_recent_matching_stories_and_survive_a_dead_feed(settings):
    def handler(request):
        if request.url.host == "dead.test":
            return httpx.Response(500)
        return httpx.Response(200, text=RSS)

    sources = live_sources(
        settings, handler, rss_feeds=["https://dead.test/feed", "https://site.test/feed"]
    )
    [article] = sources.feeds("AI agents", 7)
    assert article.title == "New agent & tools"
    assert article.url == "https://site.test/a"
    assert article.snippet == "An agent story"


def test_all_feeds_down_is_an_error(settings):
    sources = live_sources(settings, lambda _: httpx.Response(500))
    with pytest.raises(http.FetchError):
        sources.feeds("agents", 7)


def test_web_search_sends_the_key_in_a_header(settings):
    def handler(request):
        assert request.headers["Authorization"] == "Bearer secret"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "T",
                        "url": "https://w.test/1",
                        "content": "Body",
                        "published_date": "Mon, 21 Dec 2026 10:00:00 GMT",
                    }
                ]
            },
        )

    [article] = live_sources(settings, handler, tavily_api_key="secret").web("agents", 7)
    assert article.published_at.year == 2026


def test_same_story_gets_the_same_id():
    assert article_id("https://A.test/x/?utm_source=y#top") == article_id("https://a.test/x")


def test_unsafe_links_are_dropped():
    assert make_article("Title", "javascript:alert(1)") is None


def test_matching_ignores_generic_words():
    assert matches("AI agents", "An agentic tool")
    assert not matches("AI agents", "New AI phone")


# --- Fetching pages ---


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "file:///etc/passwd",
        "http://localhost:8000/",
    ],
)
def test_private_addresses_are_never_fetched(url):
    with pytest.raises(http.FetchError):
        http.fetch_public_page(url)


def test_redirect_to_a_private_address_is_blocked(monkeypatch):
    def handler(request):
        assert request.url.host == "8.8.8.8", "the private address must not be contacted"
        return httpx.Response(302, headers={"location": "http://192.168.1.1/admin"})

    real_client = httpx.Client
    monkeypatch.setattr(
        http.httpx,
        "Client",
        lambda **options: real_client(transport=httpx.MockTransport(handler), **options),
    )
    with pytest.raises(http.FetchError, match="not a public address"):
        http.fetch_public_page("http://8.8.8.8/")


# --- Quality checks and output ---


def sample(count=5, **changes):
    articles = {
        f"a{i}": Article(
            id=f"a{i}",
            title=f"Story {i}",
            url=f"https://s.test/{i}",
            source="s.test",
            content="Sales grew 45% to 1,200 units.",
        )
        for i in range(count)
    }
    stories = [
        DraftStory(
            article_id=key,
            headline=f"Headline {key}",
            summary="Sales grew 45% to 1200.",
            why_it_matters="It helps.",
        )
        for key in articles
    ]
    fields = {"subject": "Subject", "preheader": "Preview", "intro": "Intro", "closing": "Bye"}
    return Draft(stories=stories, **(fields | changes)), articles


def plan():
    return NewsletterPlan(
        newsletter_name="Name",
        topic="t",
        audience="a",
        tone="t",
        search_queries=["q"],
        lookback_days=7,
    )


def test_a_good_draft_passes(settings):
    assert check_draft(*sample(), settings) == []


@pytest.mark.parametrize(
    ("changes", "expected", "blocking"),
    [
        ({"subject": "x" * 61}, "61 characters", False),
        ({"subject": " "}, "empty", True),
        ({"intro": "See https://bad.test"}, "contains a link", True),
        ({"intro": "Some **bold** text"}, "Markdown", False),
        ({"intro": "A game-changing week"}, "stock phrases", False),
    ],
)
def test_broken_rules_are_reported(settings, changes, expected, blocking):
    [check] = check_draft(*sample(**changes), settings)
    assert expected in check.message and check.blocking is blocking


def test_invented_figures_and_sources_are_caught(settings):
    draft, articles = sample()
    draft.stories[0].summary = "Sales grew 87%."
    draft.stories[1].article_id = "made-up"
    messages = " ".join(check.message for check in check_draft(draft, articles, settings))
    assert "87" in messages and "made-up" in messages


def test_text_from_the_web_cannot_inject_markup(settings):
    draft, articles = sample(intro="<script>alert(1)</script> [x](http://bad.test)")
    html, markdown = render_newsletter(draft, plan(), articles, settings)
    assert "<script>" not in html and "<script>" not in markdown
    assert "[x](" not in markdown


def test_subject_cannot_inject_headers(settings, tmp_path):
    _, files = simulate_send("Hi\r\nBcc: x@bad.test", "<p>Hi</p>", "Hi", tmp_path, settings)
    headers = Path(files["email"]).read_text().split("\n\n")[0]
    assert "\nBcc:" not in headers


def test_subscribers_are_deduplicated(tmp_path):
    path = tmp_path / "list.csv"
    path.write_text("name,email\nA,a@x.test\nB,A@x.test\nC,\n")
    assert len(read_subscribers(path)) == 1


def test_subscribers_can_be_added_and_removed(tmp_path):
    path = tmp_path / "new" / "list.csv"
    add_subscriber(path, "Asha", "asha@x.test")
    for bad in ("asha", "a@b", "a@x.test\nb@x.test", "ASHA@x.test"):
        with pytest.raises(AgentError):
            add_subscriber(path, "", bad)
    assert read_subscribers(path) == [{"name": "Asha", "email": "asha@x.test"}]
    assert remove_subscriber(path, "Asha@X.test") and not remove_subscriber(path, "asha@x.test")
    with pytest.raises(AgentError, match="no subscribers"):
        require_subscribers(path)


def test_known_publishers_get_their_real_name(settings):
    feed = "https://www.technologyreview.com/feed"
    sources = live_sources(settings, lambda _: httpx.Response(200, text=RSS), rss_feeds=[feed])
    assert sources.feeds("agents", 7)[0].source == "MIT Technology Review"
