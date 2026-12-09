"""Orchestrator: runs the agents in order and passes data between them. Plain Python, not an LLM.

    question -> search agent -> fetch agent -> answer agent -> RunResult (+ runs/<id>.json)

No printing here. Interfaces follow along through two optional callbacks:
  on_progress(str)  short text lines (used by the terminal app)
  on_event(dict)    structured events, one per step of each agent (used by the web frontend)
"""

import datetime
import time
import uuid
from pathlib import Path
from typing import Callable

import config
from agents.answer_agent import run_answer_agent
from agents.fetch_agent import run_fetch_agent
from agents.search_agent import run_search_agent
from core.budget import Budget
from core.run_log import config_snapshot, save_run
from core.schemas import Round, RunResult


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
    on_event({"type": "run_start", "run_id": run.run_id, "question": question, "model": config.LLM_MODEL})

    def finish_stage(agent: str, meter: _StageMeter, details: dict) -> None:
        usage = meter.result()
        run.stages[agent] = usage
        run.seconds[agent] = usage["seconds"]
        on_event({"type": "agent_done", "agent": agent, "usage": usage, **details})

    try:
        # 1. Search agent (LLM + web_search tool)
        on_progress("Searching...")
        on_event({"type": "agent_start", "agent": "search"})
        meter = _StageMeter(budget)
        search = run_search_agent(question, budget, on_event=on_event)
        on_progress(f"  {len(search.queries)} searches, {len(search.candidates)} candidate pages")
        finish_stage("search", meter, {
            "queries": search.queries,
            "notes": search.notes,
            "fallback": search.used_fallback,
            "candidates": [
                {"title": c.title, "url": c.url, "snippet": c.snippet, "date": c.date,
                 "picked": i < search.selected_count}
                for i, c in enumerate(search.candidates)
            ],
        })

        # 2. Fetch agent (no LLM)
        on_progress("Fetching pages...")
        on_event({"type": "agent_start", "agent": "fetch"})
        meter = _StageMeter(budget)
        fetch = run_fetch_agent(search.candidates, budget, on_event=on_event)
        run.rounds.append(Round(1, search, fetch))
        on_progress(f"  {len(fetch.pages)} pages OK, {len(fetch.failures)} failed")
        finish_stage("fetch", meter, {
            "pages": [{"n": i, "url": p.url, "title": p.title, "chars": p.chars, "truncated": p.truncated}
                      for i, p in enumerate(fetch.pages, 1)],
            "failures": [{"url": f.url, "error": f.error} for f in fetch.failures],
            "unused": fetch.unused,
        })

        # 3. Answer agent (one LLM call, fetched text only)
        on_progress("Writing answer...")
        on_event({"type": "agent_start", "agent": "answer"})
        meter = _StageMeter(budget)
        run.answer = run_answer_agent(question, fetch.pages, budget)
        finish_stage("answer", meter, {
            "text": run.answer.text,
            "insufficient_evidence": run.answer.insufficient_evidence,
            "parse_ok": run.answer.parse_ok,
            "citations": [
                {"source": c.source, "url": c.url, "quote": c.quote, "verified": c.verified,
                 "title": fetch.pages[c.source - 1].title if 1 <= c.source <= len(fetch.pages) else ""}
                for c in run.answer.citations
            ],
        })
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
        "seconds": run.seconds["total"],
        "usage": {k: v for k, v in run.usage.items() if k != "summary"},
        "log_path": str(Path(config.RUNS_DIR) / f"{run.run_id}.json"),
    })
    return run
