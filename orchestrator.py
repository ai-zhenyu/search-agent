"""Orchestrator: runs the agents in order and passes data between them. Plain Python, not an LLM.

    question -> search agent -> fetch agent -> answer agent -> RunResult (+ runs/<id>.json)

No printing here: progress goes through the optional `on_progress` callback, so the same
function can serve the terminal app now and a frontend later.
"""

import datetime
import time
import uuid
from typing import Callable

from agents.answer_agent import run_answer_agent
from agents.fetch_agent import run_fetch_agent
from agents.search_agent import run_search_agent
from core.budget import Budget
from core.run_log import config_snapshot, save_run
from core.schemas import Round, RunResult


def answer_question(
    question: str,
    on_progress: Callable[[str], None] = lambda msg: None,
    meta: dict | None = None,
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

    try:
        on_progress("Searching...")
        t = time.perf_counter()
        search = run_search_agent(question, budget)
        run.seconds["search"] = round(time.perf_counter() - t, 1)
        on_progress(f"  {len(search.queries)} searches, {len(search.candidates)} candidate pages")

        on_progress("Fetching pages...")
        t = time.perf_counter()
        fetch = run_fetch_agent(search.candidates, budget)
        run.seconds["fetch"] = round(time.perf_counter() - t, 1)
        run.rounds.append(Round(1, search, fetch))
        on_progress(f"  {len(fetch.pages)} pages OK, {len(fetch.failures)} failed")

        on_progress("Writing answer...")
        t = time.perf_counter()
        run.answer = run_answer_agent(question, fetch.pages, budget)
        run.seconds["answer"] = round(time.perf_counter() - t, 1)
    except Exception as e:   # record what happened instead of losing the run
        run.error = f"{type(e).__name__}: {e}"

    run.seconds["total"] = round(time.perf_counter() - t0, 1)
    run.usage = budget.to_dict()
    run.usage["summary"] = budget.summary()
    save_run(run)
    return run
