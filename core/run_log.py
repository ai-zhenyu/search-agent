"""Write each run to runs/<run_id>.json, in a structure the evaluation script can score later."""

import json
from pathlib import Path

import config
from core.schemas import RunResult


def config_snapshot() -> dict:
    """The tunable settings in config.py (UPPER_CASE constants only; API keys are never stored there)."""
    return {
        name: value for name, value in vars(config).items()
        if name.isupper() and isinstance(value, (str, int, float, bool, tuple, dict))
    }


def save_run(run: RunResult) -> Path:
    data = run.to_dict()
    # Flat summary fields at the top, so a run can be read or scored without digging through rounds.
    data["summary"] = {
        "queries": [q for r in run.rounds for q in r.search.queries],
        "urls_fetched": [p.url for r in run.rounds for p in r.fetch.pages],
        "urls_failed": [{"url": f.url, "error": f.error} for r in run.rounds for f in r.fetch.failures],
        "rounds": len(run.rounds),
        "critic_verdicts": [r.critique.verdict for r in run.rounds if r.critique],
        "answer": run.answer.text if run.answer else None,
        "citations_verified": (
            f"{sum(c.verified for c in run.answer.citations)}/{len(run.answer.citations)}" if run.answer else None
        ),
        "cost_usd": run.usage.get("cost_usd"),
        "total_seconds": run.seconds.get("total"),
    }
    path = Path(config.RUNS_DIR) / f"{run.run_id}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
