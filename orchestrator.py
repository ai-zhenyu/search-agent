"""Orchestrator: runs the agents and passes data between them. Plain Python, not an LLM.

    round 1:  search -> fetch -> answer -> critic
    round 2:  (only if the critic says "insufficient", or round 1 got no pages)
              search again (with the critic's feedback) -> fetch -> answer from ALL pages
    at most config.MAX_ROUNDS rounds; the critic never runs on the last round.

No printing here. Interfaces follow along through two optional callbacks:
  on_progress(str)  short text lines (used by the terminal app)
  on_event(dict)    structured events, one per step of each agent (used by the web frontend)
"""

import datetime
import time
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import config
from agents.answer_agent import run_answer_agent
from agents.critic_agent import run_critic_agent
from agents.fetch_agent import run_fetch_agent
from agents.search_agent import run_search_agent
from core.budget import Budget
from core.run_log import config_snapshot, save_run
from core.schemas import Critique, FetchedPage, Round, RunResult


class _StageMeter:
    """Measures what one agent used: time, LLM calls, tokens, searches, cost."""

    def __init__(self, budget: Budget):
        self.budget = budget
        self.start = (time.perf_counter(), budget.llm_calls, budget.input_tokens,
                      budget.output_tokens, budget.searches, budget.cost_usd())

    def result(self) -> dict:
        t, calls, tin, tout, searches, cost = self.start
        b = self.budget
        return {
            "seconds": round(time.perf_counter() - t, 1),
            "llm_calls": b.llm_calls - calls,
            "input_tokens": b.input_tokens - tin,
            "output_tokens": b.output_tokens - tout,
            "searches": b.searches - searches,
            "cost_usd": round(b.cost_usd() - cost, 6),
        }


def _feedback(critique: Critique | None, rnd: Round) -> str:
    """Instructions for the search agent's next round, built from what went wrong in this one."""
    failed = sorted({(urlparse(f.url).hostname or "").removeprefix("www.") for f in rnd.fetch.failures})
    lines = ["A previous search round did not gather enough evidence."]
    if critique is None:
        lines.append("None of the chosen pages could be downloaded.")
    else:
        lines.append(f"A reviewer found this missing: {critique.missing or critique.reason}")
        if critique.suggested_queries:
            lines.append("Reviewer's query ideas: " + "; ".join(critique.suggested_queries))
    lines.append("Queries already tried: " + "; ".join(rnd.search.queries))
    if failed:
        lines.append("These sites blocked downloads, so prefer other sites: " + ", ".join(failed))
    lines.append("Search for the missing information with new queries.")
    return "\n".join(lines)


def answer_question(
    question: str,
    on_progress: Callable[[str], None] = lambda msg: None,
    meta: dict | None = None,
    on_event: Callable[[dict], None] = lambda event: None,
) -> RunResult:
    now = datetime.datetime.now()
    run = RunResult(
        run_id=now.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
        started_at=now.isoformat(timespec="seconds"),
        question=question,
        config=config_snapshot(),
        meta=meta or {},
    )
    budget = Budget()
    t0 = time.perf_counter()
    on_event({"type": "run_start", "run_id": run.run_id, "question": question,
              "model": config.LLM_MODEL, "max_rounds": config.MAX_ROUNDS})

    def stage(agent: str, rnd_usage: dict, meter: _StageMeter, details: dict) -> None:
        usage = meter.result()
        rnd_usage[agent] = usage
        total = run.stages.setdefault(agent, {k: 0 for k in usage})
        for k, v in usage.items():
            total[k] = round(total[k] + v, 6)
        run.seconds[agent] = round(total["seconds"], 1)
        on_event({"type": "agent_done", "agent": agent, "usage": usage, **details})

    pages: list[FetchedPage] = []          # all pages gathered so far, across rounds
    tried_urls: set[str] = set()
    feedback: str | None = None

    try:
        for n in range(1, config.MAX_ROUNDS + 1):
            on_event({"type": "round_start", "round": n, "reason": None if n == 1 else feedback})
            usage: dict = {}

            # 1. Search agent (LLM + web_search tool)
            on_progress(f"[round {n}] Searching...")
            on_event({"type": "agent_start", "agent": "search", "round": n})
            meter = _StageMeter(budget)
            search = run_search_agent(question, budget, on_event=on_event, feedback=feedback, exclude_urls=tried_urls)
            on_progress(f"  {len(search.queries)} searches, {len(search.candidates)} candidate pages")
            stage("search", usage, meter, {
                "round": n, "queries": search.queries, "notes": search.notes, "fallback": search.used_fallback,
                "candidates": [{"title": c.title, "url": c.url, "snippet": c.snippet, "date": c.date,
                                "picked": i < search.selected_count} for i, c in enumerate(search.candidates)],
            })

            # 2. Fetch agent (no LLM)
            on_progress(f"[round {n}] Fetching pages...")
            on_event({"type": "agent_start", "agent": "fetch", "round": n})
            meter = _StageMeter(budget)
            fetch = run_fetch_agent(search.candidates, budget, on_event=on_event)
            tried_urls |= {c.url for c in search.candidates}
            pages = (pages + fetch.pages)[: config.MAX_PAGES_FOR_ANSWER]
            rnd = Round(n, search, fetch, usage=usage)
            run.rounds.append(rnd)
            on_progress(f"  {len(fetch.pages)} pages OK, {len(fetch.failures)} failed")
            stage("fetch", usage, meter, {
                "round": n,
                "pages": [{"url": p.url, "title": p.title, "chars": p.chars} for p in fetch.pages],
                "failures": [{"url": f.url, "error": f.error} for f in fetch.failures],
                "unused": fetch.unused,
            })

            last_round = n == config.MAX_ROUNDS
            if not pages and not last_round:
                # Nothing to answer from: skip the answer and critic, search again right away.
                feedback = _feedback(None, rnd)
                on_event({"type": "critic_skipped", "round": n, "reason": "No pages could be downloaded."})
                continue

            # 3. Answer agent (one LLM call, fetched text only, from ALL pages so far)
            on_progress(f"[round {n}] Writing answer...")
            on_event({"type": "agent_start", "agent": "answer", "round": n})
            meter = _StageMeter(budget)
            rnd.answer = run_answer_agent(question, pages, budget)
            run.answer, run.answer_sources = rnd.answer, [p.url for p in pages]
            stage("answer", usage, meter, {
                "round": n, "text": rnd.answer.text,
                "insufficient_evidence": rnd.answer.insufficient_evidence, "parse_ok": rnd.answer.parse_ok,
                "sources": [{"n": i, "url": p.url, "title": p.title} for i, p in enumerate(pages, 1)],
                "citations": [{"source": c.source, "url": c.url, "quote": c.quote, "verified": c.verified,
                               "title": pages[c.source - 1].title if 1 <= c.source <= len(pages) else ""}
                              for c in rnd.answer.citations],
            })
            if last_round:
                break

            # 4. Critic agent (one LLM call): good enough, or one more round?
            on_progress(f"[round {n}] Reviewing the draft...")
            on_event({"type": "agent_start", "agent": "critic", "round": n})
            meter = _StageMeter(budget)
            failures = [f for r in run.rounds for f in r.fetch.failures]
            rnd.critique = run_critic_agent(question, rnd.answer, pages, failures, budget)
            on_progress(f"  critic: {rnd.critique.verdict} ({rnd.critique.reason})")
            stage("critic", usage, meter, {"round": n, **rnd.critique.to_dict()})
            if rnd.critique.verdict == "sufficient":
                break
            feedback = _feedback(rnd.critique, rnd)
    except Exception as e:   # record what happened instead of losing the run
        run.error = f"{type(e).__name__}: {e}"

    run.seconds["total"] = round(time.perf_counter() - t0, 1)
    run.usage = budget.to_dict()
    run.usage["summary"] = budget.summary()
    save_run(run)
    on_event({
        "type": "run_done",
        "run_id": run.run_id,
        "error": run.error,
        "rounds": len(run.rounds),
        "seconds": run.seconds["total"],
        "usage": {k: v for k, v in run.usage.items() if k != "summary"},
        "log_path": str(Path(config.RUNS_DIR) / f"{run.run_id}.json"),
    })
    return run
