"""Search agent: question -> search queries -> Google results (via Serper) -> ranked candidate URLs.

The LLM decides WHAT to search and WHICH results look useful. It never answers the question.
Results are shown to the model with short IDs (R1, R2, ...) and the model picks IDs, not URLs,
so it cannot mistype or invent a URL.
"""

import datetime
import json
import re
from typing import Callable
from urllib.parse import urlparse

import config
from core.agent_loop import Tool, run_agent
from core.budget import Budget
from core.schemas import SearchAgentOutput, SearchResult
from tools.serper import SearchError, serper_search

SYSTEM_PROMPT = """You are the search agent in a web research system. Your only job is to find web pages \
that are likely to contain the information needed to answer the user's question. You do NOT answer the question.

Today's date is {today}.

How to work:
1. Call web_search with a focused query. Use different angles across searches (key entities, exact terms, \
add a year for time-sensitive questions). Google operators need a colon: site:nasa.gov (not site.nasa.gov). \
You may run at most {max_queries} searches in total; stop early if the results already look sufficient.
2. Each result has an ID like R7. Judge results by their title, domain, snippet and date.
3. When done, reply with ONLY a JSON object, no other text:
{{"selected": ["R3", "R1", ...], "notes": "<one sentence on why>"}}
List up to {max_candidates} result IDs, best first. Prefer authoritative or primary sources, pages whose \
snippet directly addresses the question, recent pages for time-sensitive questions, and a mix of domains."""


def _domain(url: str) -> str:
    host = urlparse(url).hostname or ""
    return host.removeprefix("www.")


def _is_skipped(url: str) -> bool:
    d = _domain(url)
    return any(d == s or d.endswith("." + s) for s in config.SKIP_DOMAINS)


def fix_operators(query: str) -> str:
    """The model often writes 'site.nasa.gov' (ignored by Google) instead of 'site:nasa.gov',
    even when told not to (eval batch 20261209-145155). Fix it in code."""
    return re.sub(r"(?<![\w.])site\.(?=[\w-]+\.[a-z]{2,})", "site:", query)


def run_search_agent(
    question: str,
    budget: Budget,
    on_event: Callable[[dict], None] | None = None,
    feedback: str | None = None,
    exclude_urls: set[str] | None = None,
) -> SearchAgentOutput:
    """on_event (optional) is called with a dict for each search, so an interface can show progress live.
    feedback / exclude_urls are used in a second round: what the critic found missing, and URLs already tried."""
    emit = on_event or (lambda event: None)
    queries: list[str] = []
    all_results: list[SearchResult] = []
    by_id: dict[str, SearchResult] = {}     # "R1" -> result (only results shown to the model)
    seen_urls: set[str] = set(exclude_urls or ())

    def web_search(query: str) -> str:
        query = fix_operators(query)
        if len(queries) >= config.MAX_QUERIES_PER_ROUND:
            return f"ERROR: search limit ({config.MAX_QUERIES_PER_ROUND}) reached. Give your final JSON answer now."
        queries.append(query)
        try:
            results = serper_search(query, budget)
        except SearchError as e:
            emit({"type": "search_query", "query": query, "results": 0, "new": 0, "error": str(e)})
            return f"ERROR: search failed ({e})"
        all_results.extend(results)

        lines = []
        for r in results:
            if _is_skipped(r.url) or r.url in seen_urls:
                continue
            seen_urls.add(r.url)
            rid = f"R{len(by_id) + 1}"
            by_id[rid] = r
            date = f" ({r.date})" if r.date else ""
            lines.append(f"[{rid}] {r.title} | {_domain(r.url)}{date}\n     {r.snippet}")
        emit({"type": "search_query", "query": query, "results": len(results), "new": len(lines)})
        return "\n".join(lines) or "No new results (all were duplicates or video/social pages)."

    tool = Tool(
        name="web_search",
        description="Search Google. Returns up to "
                    f"{config.RESULTS_PER_QUERY} results, each with an ID, title, domain, date and snippet.",
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string", "description": "The Google search query"}},
            "required": ["query"],
        },
        func=web_search,
    )
    prompt = SYSTEM_PROMPT.format(
        today=datetime.date.today().isoformat(),
        max_queries=config.MAX_QUERIES_PER_ROUND,
        max_candidates=config.MAX_CANDIDATES,
    )
    user_message = question if not feedback else f"{question}\n\n{feedback}"
    result = run_agent(prompt, user_message, [tool], budget, require_tool_first=True)

    selected, notes = _parse_selection(result.final_text, by_id)
    used_fallback = not selected
    # Agent's picks first, then the remaining results in Google's order as backups (about a third
    # of pages fail to download, so a short list can leave too few pages).
    backups = [r for r in by_id.values() if r not in selected]
    candidates = (selected + backups)[: config.MAX_CANDIDATES]

    return SearchAgentOutput(
        queries=queries,
        candidates=candidates,
        selected_count=len(selected),
        all_results=all_results,
        notes=notes,
        stopped_reason=result.stopped_reason,
        used_fallback=used_fallback,
        trace=result.trace,
    )


def _parse_selection(text: str | None, by_id: dict[str, SearchResult]) -> tuple[list[SearchResult], str]:
    """Extract {"selected": [...], "notes": ...} from the model's reply. Unknown IDs are ignored."""
    if not text:
        return [], ""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        return [], ""
    picked, seen = [], set()
    for rid in data.get("selected", []):
        rid = str(rid).strip().upper()
        if rid in by_id and rid not in seen:
            seen.add(rid)
            picked.append(by_id[rid])
    return picked[: config.MAX_CANDIDATES], str(data.get("notes", ""))


if __name__ == "__main__":
    # Stage 3 demo. Usage:
    #   python -m agents.search_agent "your question"
    #   python -m agents.search_agent --eval      (runs eval/questions.jsonl, checks gold domains)
    import sys
    import time

    def show(question: str, gold_domains: list[str] | None = None) -> None:
        b = Budget()
        start = time.perf_counter()
        out = run_search_agent(question, b)
        print(f"\nQ: {question}  [{time.perf_counter() - start:.1f}s]")
        for t in out.trace:
            print(f"   step {t['step']}: {t['tool']}({t['args']})")
        print(f"   stopped: {out.stopped_reason}{'  (FALLBACK to Google order)' if out.used_fallback else ''}")
        print(f"   notes: {out.notes}")
        for i, c in enumerate(out.candidates, 1):
            print(f"   {i}. {_domain(c.url):28} {c.title[:70]}")
        if gold_domains is not None:
            hits = sorted({_domain(c.url) for c in out.candidates
                           if any(_domain(c.url).endswith(g) for g in gold_domains)})
            print(f"   gold-domain hits: {hits or 'NONE'}")
        print(f"   cost: {b.summary()}")

    if sys.argv[1:] == ["--eval"]:
        with open("eval/questions.jsonl", encoding="utf-8") as f:
            for line in f:
                q = json.loads(line)
                show(q["question"], q["gold_domains"])
    else:
        show(" ".join(sys.argv[1:]) or "Who won the 2026 FIFA World Cup final, and what was the score?")
