"""Score an evaluation batch from its run logs.

Usage:
    python -m eval.score <batch_id>             automatic metrics + LLM judge
    python -m eval.score <batch_id> --no-judge  automatic metrics only (free, instant)

Metrics per question:
  Recall
    search_gold   a trusted ("gold") domain is among the search candidates
    fetch_gold    a gold-domain page was actually downloaded
    evidence      share of key facts found in the downloaded text
  Correctness
    answer_facts  share of key facts found in the answer text (automatic, strict)
    judge         LLM judge verdict vs the expected answer: correct / partial / incorrect
    human         your grade, from eval/reports/<batch>_human.csv (optional)
  Citation support
    cites_ok      citations whose quote appears verbatim in the cited source (rechecked from stored text)

Writes eval/reports/<batch>.md and .json. Judge verdicts are cached in eval/judgments/.
"""

import argparse
import csv
import json
import re
from pathlib import Path
from urllib.parse import urlparse

import config
from agents.answer_agent import quote_in_source
from core.budget import Budget
from core.llm import call_llm
from eval.run_eval import BATCHES_DIR, load_questions

REPORTS_DIR = Path("eval/reports")
JUDGMENTS_DIR = Path("eval/judgments")
VERDICT_POINTS = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}

JUDGE_PROMPT = """You grade answers from a web search assistant against a reference answer.

Question: {question}
Reference answer: {expected}
Grading notes: {notes}
Assistant's answer: {answer}

Verdicts:
- "correct": the core facts agree with the reference (numbers within any tolerance the notes allow) \
and nothing important is wrong. Extra correct detail is fine. Ignore citation markers like [1].
- "partial": partly right, e.g. the main fact is right but a requested part is missing or a secondary detail is wrong.
- "incorrect": wrong, contradicts the reference, accepts a false premise, or says it cannot answer \
when the reference shows an answer exists.

Reply with ONLY JSON: {{"verdict": "correct|partial|incorrect", "reason": "<one sentence>"}}"""


def _domain(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def _is_gold(url: str, gold: list[str]) -> bool:
    d = _domain(url)
    return any(d == g or d.endswith("." + g) for g in gold)


def _fact_share(facts: list[str], text: str) -> float:
    if not facts:
        return 1.0
    return sum(bool(re.search(f, text, re.IGNORECASE)) for f in facts) / len(facts)


def judge(q: dict, run: dict, budget: Budget) -> dict:
    """LLM verdict for one run, cached by run_id so re-scoring never pays twice."""
    cache = JUDGMENTS_DIR / f"{run['run_id']}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    answer = (run.get("answer") or {}).get("text") or "(no answer)"
    prompt = JUDGE_PROMPT.format(question=q["question"], expected=q["expected_answer"],
                                 notes=q.get("notes", ""), answer=answer)
    reply = call_llm([{"role": "user", "content": prompt}], budget, json_mode=True)
    match = re.search(r"\{.*\}", reply.content or "", re.DOTALL)
    try:
        result = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        result = {}
    if result.get("verdict") not in VERDICT_POINTS:
        result = {"verdict": "unparsed", "reason": (reply.content or "")[:200]}
    JUDGMENTS_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def score_run(q: dict, run: dict) -> dict:
    rounds = run.get("rounds", [])
    candidates = [c for r in rounds for c in r["search"]["candidates"]]
    pages = [p for r in rounds for p in r["fetch"]["pages"]]
    failures = [f for r in rounds for f in r["fetch"]["failures"]]
    answer = run.get("answer") or {}
    answer_text = answer.get("text") or ""
    # The pages the final answer saw, as numbered sources [1]..[n]. Older logs (single round,
    # before answer_sources existed) used the last round's pages.
    text_by_url = {p["url"]: p["text"] for p in pages}
    source_urls = run.get("answer_sources") or [p["url"] for p in (rounds[-1]["fetch"]["pages"] if rounds else [])]

    # Recheck every citation against the stored page text (don't trust the stored flag).
    cites = answer.get("citations", [])
    ok = sum(1 <= c["source"] <= len(source_urls)
             and quote_in_source(c["quote"], text_by_url.get(source_urls[c["source"] - 1], ""))
             for c in cites)

    return {
        "qid": q["id"],
        "type": q["type"],
        "run_id": run["run_id"],
        "search_gold": any(_is_gold(c["url"], q["gold_domains"]) for c in candidates),
        "fetch_gold": any(_is_gold(p["url"], q["gold_domains"]) for p in pages),
        "evidence": _fact_share(q["key_facts"], "\n".join(p["text"] for p in pages)),
        "answer_facts": _fact_share(q["key_facts"], answer_text),
        "cites_ok": ok,
        "cites_total": len(cites),
        "insufficient": bool(answer.get("insufficient_evidence")),
        "answer_parse_ok": answer.get("parse_ok", True),
        "rounds": len(rounds),
        "critic": ",".join(r["critique"]["verdict"] for r in rounds if r.get("critique")) or "-",
        "search_fallback": any(r["search"]["used_fallback"] for r in rounds),
        "pages": len(pages),
        "fetch_failures": len(failures),
        "searches": sum(len(r["search"]["queries"]) for r in rounds),
        "cost_usd": run.get("usage", {}).get("cost_usd", 0.0),
        "seconds": run.get("seconds", {}).get("total"),
        "error": run.get("error"),
        "answer": answer_text,
        "expected": q["expected_answer"],
    }


def load_human_grades(batch_id: str) -> dict[str, str]:
    path = REPORTS_DIR / f"{batch_id}_human.csv"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {row["qid"]: row["human_verdict"].strip().lower()
                for row in csv.DictReader(f) if row.get("human_verdict", "").strip()}


def write_human_template(batch_id: str, rows: list[dict]) -> Path:
    """A CSV for grading by hand (fill human_verdict with correct / partial / incorrect). Never overwritten."""
    path = REPORTS_DIR / f"{batch_id}_human.csv"
    if not path.exists():
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["qid", "question", "expected", "answer", "llm_verdict", "human_verdict", "comment"])
            for r in rows:
                w.writerow([r["qid"], r["question"], r["expected"], r["answer"], r.get("judge", ""), "", ""])
    return path


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def summarize(rows: list[dict]) -> dict:
    judged = [r for r in rows if r.get("judge") in VERDICT_POINTS]
    human = [r for r in rows if r.get("human") in VERDICT_POINTS]
    both = [r for r in rows if r.get("judge") in VERDICT_POINTS and r.get("human") in VERDICT_POINTS]
    cites_total = sum(r["cites_total"] for r in rows)
    return {
        "questions": len(rows),
        "search_gold_rate": _mean([r["search_gold"] for r in rows]),
        "fetch_gold_rate": _mean([r["fetch_gold"] for r in rows]),
        "evidence_recall": _mean([r["evidence"] for r in rows]),
        "answer_facts": _mean([r["answer_facts"] for r in rows]),
        "judge_score": _mean([VERDICT_POINTS[r["judge"]] for r in judged]) if judged else None,
        "judge_counts": {v: sum(r.get("judge") == v for r in rows) for v in [*VERDICT_POINTS, "unparsed"]},
        "human_score": _mean([VERDICT_POINTS[r["human"]] for r in human]) if human else None,
        "judge_human_agreement": _mean([r["judge"] == r["human"] for r in both]) if both else None,
        "citation_support": sum(r["cites_ok"] for r in rows) / cites_total if cites_total else None,
        "uncited_answers": sum(r["cites_total"] == 0 and not r["insufficient"] for r in rows),
        "answer_parse_failures": sum(not r["answer_parse_ok"] for r in rows),
        "search_fallbacks": sum(r["search_fallback"] for r in rows),
        "errors": sum(bool(r["error"]) for r in rows),
        "second_round_rate": _mean([r["rounds"] > 1 for r in rows]),
        "avg_cost_usd": _mean([r["cost_usd"] for r in rows]),
        "total_cost_usd": sum(r["cost_usd"] for r in rows),
        "avg_seconds": _mean([r["seconds"] or 0 for r in rows]),
        "avg_pages": _mean([r["pages"] for r in rows]),
        "fetch_failure_rate": sum(r["fetch_failures"] for r in rows)
                              / max(1, sum(r["fetch_failures"] + r["pages"] for r in rows)),
    }


def _pct(x) -> str:
    return "-" if x is None else f"{x:.0%}"


def to_markdown(batch: dict, s: dict, rows: list[dict], judge_cost: float) -> str:
    lines = [
        f"# Eval report: batch {batch['batch_id']}",
        f"Label: {batch.get('label') or '-'}  |  model: {batch['config'].get('LLM_MODEL')}  |  "
        f"wall time: {batch['seconds'] if batch.get('seconds') is not None else '-'}s",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Questions | {s['questions']} |",
        f"| Recall: gold domain among candidates | {_pct(s['search_gold_rate'])} |",
        f"| Recall: gold domain fetched | {_pct(s['fetch_gold_rate'])} |",
        f"| Recall: key facts in fetched text | {_pct(s['evidence_recall'])} |",
        f"| Correctness: key facts in answer (auto) | {_pct(s['answer_facts'])} |",
        f"| Correctness: LLM judge score | {_pct(s['judge_score'])} ({s['judge_counts']}) |",
        f"| Correctness: human score | {_pct(s['human_score'])} |",
        f"| Judge-human agreement | {_pct(s['judge_human_agreement'])} |",
        f"| Citation support (quotes verified) | {_pct(s['citation_support'])} |",
        f"| Answers with no citations | {s['uncited_answers']} |",
        f"| Unparseable answers / search-selection fallbacks | {s['answer_parse_failures']} / {s['search_fallbacks']} |",
        f"| Run errors | {s['errors']} |",
        f"| Runs that needed a 2nd round | {_pct(s['second_round_rate'])} (max rounds: {batch['config'].get('MAX_ROUNDS', 1)}) |",
        f"| Avg pages / fetch failure rate | {s['avg_pages']:.1f} / {_pct(s['fetch_failure_rate'])} |",
        f"| Avg cost / total cost | ${s['avg_cost_usd']:.4f} / ${s['total_cost_usd']:.3f} (+ judge ${judge_cost:.4f}) |",
        f"| Avg time per question | {s['avg_seconds']:.0f}s |",
        "",
        "| Q | Type | Search gold | Fetch gold | Evidence | Answer facts | Judge | Human | Cites | Pages | Rounds (critic) | Cost | Time |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['qid']} | {r['type']} | {'Y' if r['search_gold'] else 'N'} | {'Y' if r['fetch_gold'] else 'N'} | "
            f"{_pct(r['evidence'])} | {_pct(r['answer_facts'])} | {r.get('judge', '-')} | {r.get('human', '-')} | "
            f"{r['cites_ok']}/{r['cites_total']} | {r['pages']} | {r['rounds']} ({r['critic']}) | "
            f"${r['cost_usd']:.4f} | {r['seconds']}s |"
        )
    lines += ["", "## Answers", ""]
    for r in rows:
        lines += [f"**{r['qid']}** ({r.get('judge', '-')}): {r['answer']}",
                  f"- Expected: {r['expected']}",
                  f"- Judge: {r.get('judge_reason', '-')}", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("batch_id")
    parser.add_argument("--no-judge", action="store_true")
    args = parser.parse_args()

    batch = json.loads((BATCHES_DIR / f"{args.batch_id}.json").read_text(encoding="utf-8"))
    questions = {q["id"]: q for q in load_questions()}
    human = load_human_grades(args.batch_id)
    judge_cost = 0.0

    rows = []
    for qid, run_id in batch["runs"].items():
        run = json.loads((Path(config.RUNS_DIR) / f"{run_id}.json").read_text(encoding="utf-8"))
        row = score_run(questions[qid], run)
        row["question"] = questions[qid]["question"]
        if not args.no_judge:
            judge_budget = Budget()   # one per judgment: MAX_TOKENS_PER_RUN is a per-run limit
            verdict = judge(questions[qid], run, judge_budget)
            judge_cost += judge_budget.cost_usd()
            row["judge"], row["judge_reason"] = verdict["verdict"], verdict.get("reason", "")
        if qid in human:
            row["human"] = human[qid]
        rows.append(row)
        print(f"  scored {qid}: judge={row.get('judge', '-')}")

    s = summarize(rows)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    md = to_markdown(batch, s, rows, judge_cost)
    (REPORTS_DIR / f"{args.batch_id}.md").write_text(md, encoding="utf-8")
    (REPORTS_DIR / f"{args.batch_id}.json").write_text(
        json.dumps({"batch": batch["batch_id"], "label": batch.get("label"), "summary": s, "rows": rows},
                   indent=2, ensure_ascii=False), encoding="utf-8")
    template = write_human_template(args.batch_id, rows)
    print("\n" + md.split("\n## Answers")[0])
    print(f"\nReport: {REPORTS_DIR / (args.batch_id + '.md')}")
    print(f"Grade by hand (optional): fill human_verdict in {template}, then re-run this command.")


if __name__ == "__main__":
    main()
