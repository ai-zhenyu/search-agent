"""Run the evaluation questions through the full system as one batch.

Usage:
    python -m eval.run_eval                        all questions
    python -m eval.run_eval --ids q01,q09          only some
    python -m eval.run_eval --label "prompt v2"    describe what this batch tests
Then score it:  python -m eval.score <batch_id>
"""

import argparse
import datetime
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import config
from core.run_log import config_snapshot
from orchestrator import answer_question

QUESTIONS_FILE = Path("eval/questions.jsonl")
BATCHES_DIR = Path("eval/batches")


def load_questions(ids: list[str] | None = None) -> list[dict]:
    with QUESTIONS_FILE.open(encoding="utf-8-sig") as f:
        questions = [json.loads(line) for line in f if line.strip()]
    return [q for q in questions if not ids or q["id"] in ids]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids", help="comma-separated question ids")
    parser.add_argument("--label", default="", help="what this batch tests")
    parser.add_argument("--parallel", type=int, default=config.EVAL_PARALLEL)
    parser.add_argument("--max-rounds", type=int, help="override config.MAX_ROUNDS (1 = no critic)")
    args = parser.parse_args()
    if args.max_rounds:
        config.MAX_ROUNDS = args.max_rounds   # read at call time by the orchestrator and the budget

    questions = load_questions(args.ids.split(",") if args.ids else None)
    batch_id = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    print(f"Batch {batch_id}: {len(questions)} questions, {args.parallel} at a time, max rounds {config.MAX_ROUNDS}")

    start = time.perf_counter()
    run_ids = {}
    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        futures = {
            pool.submit(answer_question, q["question"], meta={"batch": batch_id, "qid": q["id"]}): q["id"]
            for q in questions
        }
        for future in as_completed(futures):
            qid = futures[future]
            run = future.result()
            run_ids[qid] = run.run_id
            status = f"error: {run.error}" if run.error else f"${run.usage['cost_usd']:.4f}"
            print(f"  {qid} done in {run.seconds['total']}s ({status})")

    batch = {
        "batch_id": batch_id,
        "label": args.label,
        "seconds": round(time.perf_counter() - start, 1),
        "runs": {q["id"]: run_ids[q["id"]] for q in questions},
        "config": config_snapshot(),
    }
    BATCHES_DIR.mkdir(parents=True, exist_ok=True)
    (BATCHES_DIR / f"{batch_id}.json").write_text(json.dumps(batch, indent=2), encoding="utf-8")
    print(f"Done in {batch['seconds']}s. Score it with:  python -m eval.score {batch_id}")


if __name__ == "__main__":
    main()
