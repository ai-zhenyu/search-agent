"""Download one URL and extract its main-body text. A plain function: no LLM involved.

trafilatura strips menus, ads, footers and cookie banners and keeps the article text.
"""

import httpx
import trafilatura

import config

# A normal browser User-Agent: many sites block the default python-httpx one.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
MAX_DOWNLOAD_BYTES = 5_000_000
MIN_TEXT_CHARS = 300          # less than this is usually a paywall, a login wall or a JavaScript-only page


class FetchError(Exception):
    """The page could not be downloaded or had no usable text."""


def fetch_url(url: str) -> tuple[str, str]:
    """Return (title, main text) for `url`, or raise FetchError with a short reason."""
    try:
        response = httpx.get(url, headers=HEADERS, follow_redirects=True, timeout=config.FETCH_TIMEOUT_SECONDS)
    except httpx.TimeoutException:
        raise FetchError("timeout")
    except httpx.HTTPError as e:
        raise FetchError(f"network error: {type(e).__name__}")

    if response.status_code != 200:
        raise FetchError(f"HTTP {response.status_code}")
    content_type = response.headers.get("content-type", "").lower()
    if "pdf" in content_type:
        raise FetchError("PDF not supported")
    if "html" not in content_type and "text" not in content_type:
        raise FetchError(f"unsupported content type: {content_type.split(';')[0] or 'unknown'}")
    if len(response.content) > MAX_DOWNLOAD_BYTES:
        raise FetchError("page too large")

    # Pass bytes, not str, so trafilatura can detect the page's encoding itself.
    text = trafilatura.extract(response.content, url=str(response.url), include_comments=False,
                               include_tables=True, deduplicate=True)
    if not text or len(text) < MIN_TEXT_CHARS:
        raise FetchError(f"too little text ({len(text or '')} chars): paywall, login or JavaScript page?")

    meta = trafilatura.extract_metadata(response.content)
    title = (meta.title if meta and meta.title else "") or url
    return title, text


if __name__ == "__main__":
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else "https://www.britannica.com/question/Who-won-the-last-World-Cup"
    try:
        t, body = fetch_url(target)
        print(f"Title: {t}\nChars: {len(body)}\n\n{body[:800]}")
    except FetchError as e:
        print("FetchError:", e)
