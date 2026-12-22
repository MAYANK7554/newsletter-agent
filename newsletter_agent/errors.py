"""Errors that carry a message fit to show the person running the agent."""


class AgentError(Exception):
    """A run could not continue. The message says what happened and what to do."""


def is_temporary(exc: Exception) -> bool:
    """True if another model, or the same one a little later, could succeed."""
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    names = " ".join(kind.__name__.lower() for kind in type(exc).__mro__)
    return (
        status in (408, 429, 500, 502, 503, 504, 529)
        or "timeout" in names
        or "connection" in names
        or any(
            word in str(exc) for word in ("UNAVAILABLE", "DEADLINE_EXCEEDED", "RESOURCE_EXHAUSTED")
        )
    )


def explain(exc: Exception) -> str:
    """Turn any exception into one plain sentence for the UI or terminal."""
    if isinstance(exc, AgentError):
        return str(exc)

    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    text = str(exc)
    if status in (401, 403) or "API key not valid" in text or "API_KEY_INVALID" in text:
        return "The model provider rejected the API key. Check the key in your .env file."
    if status == 429 or "RESOURCE_EXHAUSTED" in text:
        return (
            "The model provider's rate limit was reached. Wait a minute and run again, "
            "or lower LLM_REQUESTS_PER_MINUTE."
        )
    if is_temporary(exc):
        return "The model provider is overloaded or not answering. Try again in a few minutes."
    if status == 404:
        return "The model provider doesn't recognise this model. Check LLM_MODEL in your .env file."
    return f"{type(exc).__name__}: {text[:300]}"
