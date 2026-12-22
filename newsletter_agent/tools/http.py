"""HTTP access for pages found on the open web.

Search results are untrusted, so a page is fetched only if every hop, redirects included,
leads to a public internet address. That stops a hostile link from reaching localhost, the
local network or cloud metadata services.
"""

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

USER_AGENT = "NewsletterAgent/1.0"
TIMEOUT = httpx.Timeout(15, connect=8)
MAX_BYTES = 3_000_000
MAX_REDIRECTS = 5


class FetchError(Exception):
    """The page could not be read."""


def ensure_public(url: str) -> None:
    """Raise unless ``url`` is http(s) and resolves only to public addresses."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("Only http and https links can be opened.")
    try:
        records = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise FetchError(f"{parts.hostname} could not be found.") from exc
    for record in records:
        if not ipaddress.ip_address(record[4][0].split("%")[0]).is_global:
            raise FetchError(f"{parts.hostname} is not a public address.")


def fetch_public_page(url: str) -> str:
    """Download an HTML page, following redirects and stopping at ``MAX_BYTES``."""
    with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}) as client:
        for _ in range(MAX_REDIRECTS + 1):
            ensure_public(url)
            try:
                with client.stream("GET", url) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers["location"])
                        continue
                    response.raise_for_status()
                    if "html" not in response.headers.get("content-type", "html"):
                        raise FetchError("The link is not a web page.")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            break
                    return bytes(body[:MAX_BYTES]).decode(
                        response.encoding or "utf-8", errors="replace"
                    )
            except (httpx.HTTPError, httpx.InvalidURL, LookupError) as exc:
                raise FetchError(f"The page could not be opened ({type(exc).__name__}).") from exc
    raise FetchError("The page redirected too many times.")
