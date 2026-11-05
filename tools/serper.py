"""Google search through the Serper.dev API. A plain function: no LLM involved.

Docs: https://serper.dev  (POST https://google.serper.dev/search, header X-API-KEY)
"""

import httpx

import config
from core.budget import Budget
from core.schemas import SearchResult

SERPER_URL = "https://google.serper.dev/search"


class SearchError(Exception):
    """Serper request failed (network error, bad key, out of credits, ...)."""


def serper_search(query: str, budget: Budget, num: int = config.RESULTS_PER_QUERY) -> list[SearchResult]:
    """Run one Google search and return the organic (non-ad) results."""
    budget.add_search()
    try:
        response = httpx.post(
            SERPER_URL,
            headers={"X-API-KEY": config.get_key("SERPER_API_KEY")},
            json={"q": query, "num": num},
            timeout=config.FETCH_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as e:
        raise SearchError(f"network error: {type(e).__name__}") from e
    if response.status_code != 200:
        # Never include request headers in errors: they contain the API key.
        raise SearchError(f"Serper returned HTTP {response.status_code}: {response.text[:200]}")

    return [
        SearchResult(
            query=query,
            rank=item.get("position", i + 1),
            title=item.get("title", ""),
            url=item["link"],
            snippet=item.get("snippet", ""),
            date=item.get("date"),
        )
        for i, item in enumerate(response.json().get("organic", []))
        if item.get("link")
    ][:num]


if __name__ == "__main__":
    # Stage 2 demo: one real search.
    import sys

    q = " ".join(sys.argv[1:]) or "who won the 2026 FIFA World Cup"
    b = Budget()
    for r in serper_search(q, b):
        print(f"{r.rank}. {r.title}\n   {r.url}\n   {r.snippet[:150]}{' (' + r.date + ')' if r.date else ''}")
    print("\nCost:", b.summary())
