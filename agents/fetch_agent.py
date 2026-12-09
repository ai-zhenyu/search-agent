"""Fetch agent: candidate URLs -> clean page text. Deterministic (no LLM).

All candidates are downloaded in parallel (threads), because waiting on slow websites one at a
time would add up. The first MAX_PAGES_FETCHED successes, in the search agent's ranking order,
are kept; extra candidates act as backups when some pages fail.
"""

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

import config
from core.budget import Budget
from core.schemas import FetchAgentOutput, FetchedPage, FetchFailure, SearchResult
from tools.fetch import FetchError, fetch_url


def _fetch_one(url: str) -> FetchedPage | FetchFailure:
    start = time.perf_counter()
    try:
        title, text = fetch_url(url)
    except FetchError as e:
        return FetchFailure(url, str(e), round(time.perf_counter() - start, 2))
    except Exception as e:   # trafilatura/lxml can raise on broken HTML; one bad page must not stop the run
        return FetchFailure(url, f"unexpected {type(e).__name__}: {e}", round(time.perf_counter() - start, 2))
    return FetchedPage(
        url=url,
        title=title,
        text=text[: config.MAX_CHARS_PER_PAGE],
        chars=len(text),
        truncated=len(text) > config.MAX_CHARS_PER_PAGE,
        seconds=round(time.perf_counter() - start, 2),
    )


def run_fetch_agent(
    candidates: list[SearchResult],
    budget: Budget,
    on_event: Callable[[dict], None] | None = None,
) -> FetchAgentOutput:
    """on_event (optional) is called once per URL as soon as its download finishes."""
    emit = on_event or (lambda event: None)
    urls = [c.url for c in candidates]
    results: list[FetchedPage | FetchFailure | None] = [None] * len(urls)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(_fetch_one, url): i for i, url in enumerate(urls)}
        for future in as_completed(futures):      # report each page as it finishes...
            i = futures[future]
            results[i] = r = future.result()      # ...but keep the ranking order for selection below
            ok = isinstance(r, FetchedPage)
            emit({"type": "fetch_page", "url": r.url, "rank": i + 1, "ok": ok, "seconds": r.seconds,
                  "chars": r.chars if ok else 0, "error": None if ok else r.error})

    pages, failures, unused = [], [], []
    for r in results:
        if isinstance(r, FetchFailure):
            failures.append(r)
        elif len(pages) < config.MAX_PAGES_FETCHED:
            budget.add_fetch()
            pages.append(r)
        else:
            unused.append(r.url)
    return FetchAgentOutput(pages=pages, failures=failures, unused=unused)


if __name__ == "__main__":
    # Stage 4 demo. Usage:
    #   python -m agents.fetch_agent           (fetches a fixed list of test URLs, no LLM)
    #   python -m agents.fetch_agent --eval    (search agent + fetch agent on eval/questions.jsonl;
    #                                           checks whether the key facts appear in the fetched text)
    import json
    import re
    import sys

    def report(out: FetchAgentOutput) -> None:
        for p in out.pages:
            print(f"   OK   {p.seconds:5.1f}s {p.chars:7,} chars{' (truncated)' if p.truncated else ''}  {p.url[:90]}")
        for f in out.failures:
            print(f"   FAIL {f.seconds:5.1f}s {f.error:35.35}  {f.url[:80]}")
        for u in out.unused:
            print(f"   (backup, not used)  {u[:90]}")

    if sys.argv[1:] == ["--eval"]:
        from agents.search_agent import run_search_agent

        with open("eval/questions.jsonl", encoding="utf-8") as f:
            questions = [json.loads(line) for line in f]
        for q in questions:
            b = Budget()
            start = time.perf_counter()
            search = run_search_agent(q["question"], b)
            fetch_start = time.perf_counter()
            out = run_fetch_agent(search.candidates, b)
            fetch_secs = time.perf_counter() - fetch_start
            print(f"\n{q['id']}: {q['question']}")
            print(f"   search {fetch_start - start:.0f}s, fetch {fetch_secs:.1f}s; "
                  f"{len(search.queries)} searches; {len(search.candidates)} candidates "
                  f"({search.selected_count} picked by agent) -> {len(out.pages)} pages, {len(out.failures)} failures")
            backups = {c.url for c in search.candidates[search.selected_count:]}
            print(f"   backup pages used: {sum(p.url in backups for p in out.pages)}")
            report(out)
            evidence = "\n".join(p.text for p in out.pages)
            found = {fact: bool(re.search(fact, evidence, re.IGNORECASE)) for fact in q["key_facts"]}
            print(f"   key facts in fetched text: {found}")
            print(f"   cost: {b.summary()}")
    else:
        test_urls = [
            "https://www.britannica.com/question/Who-won-the-last-World-Cup",
            "https://www.fifa.com/en/tournaments/mens/worldcup/canadamexicousa2026/final",
            "https://www.cnbc.com/2026/07/20/world-cup-fifa-football-winner-tournament-spain.html",
            "https://www.youtube.com/watch?v=KPja-DD56M0",
            "https://this-domain-does-not-exist-12345.com/page",
        ]
        cands = [SearchResult(query="test", rank=i, title="", url=u, snippet="") for i, u in enumerate(test_urls, 1)]
        b = Budget()
        start = time.perf_counter()
        out = run_fetch_agent(cands, b)
        print(f"Fetched {len(test_urls)} URLs in {time.perf_counter() - start:.1f}s (in parallel)")
        report(out)
        if out.pages:
            print(f"\nFirst page text preview:\n{out.pages[0].text[:500]}")
