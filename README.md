# Newsletter Agent

An autonomous AI agent that turns one sentence into a finished newsletter. It plans the issue,
researches recent news, picks the best 5-7 stories, writes the email, critiques and revises its own
draft, then simulates sending it to a subscriber list.

**Live version:** <https://newsletter-agent-7rf8.onrender.com> (free server: the first load can take
about a minute)

Built with **LangGraph**, with a **FastAPI** back end and a plain HTML/JS front end. It works with
Gemini, OpenAI, Claude, Grok or a local Ollama model.

![An issue made from live news by an autonomous run](docs/screenshot.png)

## Quick start

You need Python 3.11 or newer.

```bash
python3 -m venv .venv            # Windows: python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
cp .env.example .env             # Windows: copy .env.example .env
newsletter-agent serve
```

Open <http://127.0.0.1:8000> and select **Create issue**.

The app has pages for issues, subscribers and settings. Each issue page shows live progress, the email
on desktop and mobile, the stories used, every review, and a full activity log.

With no API key the app starts in **demo mode**: the real workflow, on invented stories and with a
rule-based stand-in for the model. To create real newsletters, get a free Gemini key from
[Google AI Studio](https://aistudio.google.com/apikey), set `GOOGLE_API_KEY` in `.env`, and restart.
News search needs no key.

### From Python

```python
from newsletter_agent import run_newsletter_agent

result = run_newsletter_agent(
    "Create a weekly newsletter on latest AI agent news and send it to our subscribers."
)
print(result.subject, result.files["html"])
```

Pass `mode="human"` to approve the plan and the final issue yourself.

### From the terminal

```bash
newsletter-agent run "Weekly newsletter on AI agent security"
newsletter-agent run --human
```

### With Docker

```bash
docker build -t newsletter-agent .
docker run --rm --env-file .env -p 127.0.0.1:8000:8000 newsletter-agent
```

### Hosting on Render

[`render.yaml`](render.yaml) sets everything up. In Render, choose **New > Blueprint**, pick this
repository, and enter `GOOGLE_API_KEY` when asked.

The app has no login. The blueprint therefore turns on `PUBLIC_MODE`, which locks the subscriber list
and masks addresses, and sets `MAX_RUNS_PER_DAY` to protect the model quota. The daily count and saved
issues reset when the free instance restarts.

## How it works

```mermaid
flowchart TD
    G([Goal]) --> P[Plan]
    P --> AP{{Approve plan}}
    AP --> R[Research]
    R -- calls tools --> T[Search and read tools]
    T -- results --> R
    R -- satisfied --> S[Select and open stories]
    S -- too few --> W[Widen search] --> R
    S --> SU[Summarize] --> D[Write]
    D --> C[Review]
    C -- needs work --> D
    C -- passed, or revision limit --> AD{{Approve issue}}
    AD -- changes requested --> D
    AD --> O[Render and send]
```

The two approval steps pause only in human-in-the-loop mode. In autonomous mode the agent passes
straight through them.

**Research is a real tool loop.** The model decides which searches to run, reads what comes back,
and searches again or opens articles until it has enough. If too few stories are usable, the agent
doubles the time window and tries again.

**Review has two parts.** Code first checks the things code is good at: story count, duplicate or
unknown sources, stray links, length, stock phrases, and any figure that doesn't appear in the source article. Then
the model scores relevance, accuracy, clarity and engagement against the source text. A draft must
pass every check and score at least 7 on each. If not, it goes back to the writer with the list of
problems, up to two times.

**Pausing uses LangGraph's `interrupt` and checkpointer.** A waiting run holds no thread, and the web
app, terminal and Python function all share the same `start` / `resume` code.

### Tools

| Tool | What it does | Who calls it |
| --- | --- | --- |
| `search_hacker_news` | Recent stories by relevance and votes | The model |
| `search_news_feeds` | TechCrunch, MIT Technology Review and Hugging Face feeds | The model |
| `search_web` | Whole-web news through Tavily, if `TAVILY_API_KEY` is set | The model |
| `read_article` | Opens a search result and extracts its text | The model |
| `summarize_article` | One summary per story, from its source text only | The workflow |
| `render_newsletter` | Email-ready HTML, plus Markdown | The workflow |
| `send_newsletter` | Writes the `.eml` file and a delivery log | The workflow |

### Guardrails

- **Links can't be made up.** The model refers to articles by id. Titles, publishers and URLs in the
  final email come from the search results.
- **Web text is untrusted.** Prompts tell the model to ignore instructions inside articles. As a
  backstop, links in the copy are rejected, output is escaped, and the preview runs no scripts.
- **Only public pages are opened.** Every address and redirect is checked, so a hostile link can't
  reach localhost or a private network.
- **Autonomous doesn't mean unchecked.** If a serious problem survives the last revision, such as an
  unknown source, the issue is saved but not sent.

## Output

Each run writes a folder to `output/`:

| File | Contents |
| --- | --- |
| `newsletter.html`, `newsletter.md` | The issue |
| `email.eml` | The full email with subject; opens in any mail app |
| `delivery_log.csv` | One line per subscriber |
| `report.json` | Plan, sources, review scores and delivery receipt |
| `activity.json` | The step-by-step log, for issues made in the web app |

Subscribers are kept in `data/subscribers.csv`. Edit the file or use the Subscribers page.

## Assignment checklist

| Requirement | Where |
| --- | --- |
| Plain English goal | `run_newsletter_agent(goal)` in [`agent.py`](newsletter_agent/agent.py) |
| Research with public APIs | [`tools/sources.py`](newsletter_agent/tools/sources.py), [`tools/research.py`](newsletter_agent/tools/research.py) |
| Top 5-7 articles summarized | `select` and `summarize` in [`nodes.py`](newsletter_agent/nodes.py) |
| HTML or Markdown newsletter | Both: [`tools/renderer.py`](newsletter_agent/tools/renderer.py) |
| Simulated sending | [`tools/sender.py`](newsletter_agent/tools/sender.py) |
| Multi-step reasoning | [`graph.py`](newsletter_agent/graph.py) |
| Self-reflection | `review` in [`nodes.py`](newsletter_agent/nodes.py), [`quality.py`](newsletter_agent/quality.py) |
| Autonomous / human-in-the-loop toggle | `mode` argument, `--human` flag, or the Mode option in the app |
| LangGraph and a choice of models | [`graph.py`](newsletter_agent/graph.py), [`llm.py`](newsletter_agent/llm.py) |
| Simple front end | [`web/`](newsletter_agent/web) |

## Settings

Set these in `.env`. [`config.py`](newsletter_agent/config.py) lists the rest.

| Variable | Default | Notes |
| --- | --- | --- |
| `LLM_PROVIDER` | `auto` | `google`, `openai`, `anthropic`, `xai`, `ollama` or `demo` |
| `LLM_MODEL` | Per provider | `gemini-3.8-flash`, `gpt-6-luna`, `claude-sonnet-5-6`, `grok-4.7`, `qwen3:8b` |
| `LLM_FALLBACK_MODELS` | Three Gemini models | Tried in order when the main model is busy; the agent waits and retries if all are |
| `LLM_REQUESTS_PER_MINUTE` | `10` | A run makes roughly 12-20 requests. `0` removes the limit |
| `TAVILY_API_KEY` | None | Adds the `search_web` tool |
| `RSS_FEEDS` | Three feeds | A JSON list of feed URLs |
| `SUBSCRIBERS_FILE` | `data/subscribers.csv` | Columns: `name,email` |

Providers other than Gemini need their package, for example `pip install -e ".[openai]"`.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

The tests run offline. They cover the full workflow in both modes, the revision loop, search
failures, blocked addresses, injected markup and the web API.

## Limits

- Runs in progress are kept in memory, so restarting the server ends them. Finished issues stay on
  disk. Swapping `InMemorySaver` for a SQLite or Postgres checkpointer would make runs durable.
- Some publishers block automated reading. The agent then uses the feed's summary, or skips the story
  if that is too short.
- The figure check compares digits, so "2 million" against "2,000,000" is flagged for a second look.
- Sending is simulated. `tools/sender.py` is the one place to connect an email provider.
