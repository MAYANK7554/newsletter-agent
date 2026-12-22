"""Research tools the model can call. It decides which to use, how often and in what order."""

from collections.abc import Callable

import httpx
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command

from ..schemas import Article, Event
from .http import FetchError
from .sources import NewsSources

PREVIEW_CHARS = 2500


def _reply(runtime: ToolRuntime, text: str, articles: dict[str, Article] | None = None) -> Command:
    """Answer the model and save any articles to the shared state."""
    update = {"messages": [ToolMessage(text, tool_call_id=runtime.tool_call_id)]}
    if articles:
        update["articles"] = articles
    return Command(update=update)


def _emit(runtime: ToolRuntime, tool_name: str, message: str) -> None:
    event = Event(type="tool", stage="research", message=message, data={"tool": tool_name})
    runtime.stream_writer(event.model_dump(mode="json"))


def _describe(article: Article) -> str:
    date = article.published_at.date().isoformat() if article.published_at else "undated"
    points = f", {article.points} points" if article.points else ""
    line = f"[{article.id}] {article.title} ({article.source}, {date}{points})"
    return f"{line}\n    {article.snippet[:240]}" if article.snippet else line


def _run_search(
    runtime: ToolRuntime, name: str, place: str, query: str, search: Callable[..., list[Article]]
) -> Command:
    days = runtime.state["plan"].lookback_days
    try:
        found = search(query, days)
    except (httpx.HTTPError, FetchError, KeyError, ValueError) as exc:
        _emit(runtime, name, f"{place} could not be searched for “{query}”")
        return _reply(runtime, f"Search failed: {type(exc).__name__}. Try another search tool.")

    noun = "story" if len(found) == 1 else "stories"
    _emit(runtime, name, f"Searched {place} for “{query}”: {len(found)} {noun}")
    if not found:
        return _reply(runtime, "No results. Try fewer or different words.")
    listing = "\n".join(_describe(article) for article in found)
    return _reply(runtime, listing, {article.id: article for article in found})


def build_research_tools(sources: NewsSources) -> list[BaseTool]:
    @tool
    def search_hacker_news(query: str, runtime: ToolRuntime) -> Command:
        """Search recent Hacker News stories, ranked by relevance and votes. Good for developer
        tools, open source and technical posts. Every word must match, so use 1-3 words."""
        return _run_search(runtime, "search_hacker_news", "Hacker News", query, sources.hacker_news)

    @tool
    def search_news_feeds(query: str, runtime: ToolRuntime) -> Command:
        """Search recent posts from technology publishers. Good for company news, funding,
        policy and research coverage."""
        return _run_search(runtime, "search_news_feeds", "news feeds", query, sources.feeds)

    @tool
    def search_web(query: str, runtime: ToolRuntime) -> Command:
        """Search news across the whole web. Good for topics the other searches miss."""
        return _run_search(runtime, "search_web", "the web", query, sources.web)

    @tool
    def read_article(article_id: str, runtime: ToolRuntime) -> Command:
        """Open one article from the search results and read its text. Takes the id shown in
        square brackets, not a URL."""
        article = runtime.state.get("articles", {}).get(article_id.strip("[] "))
        if article is None:
            return _reply(runtime, "Unknown id. Use an id from the search results.")
        if not article.content:
            try:
                article = article.model_copy(update={"content": sources.read(article)})
            except FetchError as exc:
                _emit(runtime, "read_article", f"Could not open “{article.title}”")
                return _reply(runtime, f"Could not read it: {exc}")
        _emit(runtime, "read_article", f"Read “{article.title}”")
        return _reply(runtime, article.content[:PREVIEW_CHARS], {article.id: article})

    tools = [search_hacker_news, search_news_feeds, read_article]
    return [*tools, search_web] if sources.has_web_search else tools
