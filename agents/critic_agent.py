"""Critic agent: reviews a draft answer and decides whether another search round is needed.

One LLM call in JSON mode. It reads the draft, its quotes (already checked by code) and the list
of sources, not the full page text, so it stays cheap (~1k tokens). It judges completeness and
support, not truth: it must not use its own knowledge of the answer.
"""

import json
import re
from urllib.parse import urlparse

from core.budget import Budget
from core.llm import call_llm
from core.schemas import Answer, Critique, FetchedPage, FetchFailure

SYSTEM_PROMPT = """You review a draft answer from a web research system before the user sees it. \
Decide whether the evidence is good enough, or whether one more search round is needed. Another round \
costs time and money, so ask for it only when it would clearly improve the answer.

Answer "insufficient" if any of these hold:
- the draft says the sources don't answer the question, or flags insufficient evidence
- part of the question is left unanswered (e.g. it asks "who and by how much" but only "who" is answered)
- a key claim has no citation, or its quotes don't actually support it, or a quote was not found in its source
- sources contradict each other and the draft doesn't say so
- the question is about something recent and the sources look outdated
Otherwise answer "sufficient". Judge only completeness and support; do NOT use your own knowledge to decide \
whether the answer is true.

Reply with ONLY a JSON object:
{"verdict": "sufficient" or "insufficient", "missing": "<what is missing; empty if sufficient>", \
"suggested_queries": ["<up to 2 new Google queries that would find it>"], "reason": "<one sentence>"}"""


def _domain(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def run_critic_agent(
    question: str,
    answer: Answer,
    pages: list[FetchedPage],
    failures: list[FetchFailure],
    budget: Budget,
) -> Critique:
    citations = "\n".join(
        f'- [{c.source}] {_domain(c.url)}: "{c.quote}" ({"quote found in source" if c.verified else "quote NOT found in source"})'
        for c in answer.citations
    ) or "- (none)"
    sources = "\n".join(f"- [{i}] {p.title} ({_domain(p.url)})" for i, p in enumerate(pages, 1)) or "- (none)"
    failed = ", ".join(sorted({_domain(f.url) for f in failures})) or "none"
    draft = (
        f"Question: {question}\n\n"
        f"Draft answer: {answer.text}\n"
        f"Answer agent flagged insufficient evidence: {answer.insufficient_evidence}\n\n"
        f"Citations:\n{citations}\n\n"
        f"Sources the answer agent could read:\n{sources}\n\n"
        f"Pages that failed to download: {failed}"
    )
    reply = call_llm([{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": draft}],
                     budget, json_mode=True)
    return _parse(reply.content or "")


def _parse(text: str) -> Critique:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        data = {}
    verdict = str(data.get("verdict", "")).lower()
    if verdict not in ("sufficient", "insufficient"):
        # Unreadable review: don't loop on an error, keep the draft.
        return Critique("sufficient", reason="critic reply could not be parsed", parse_ok=False)
    queries = [str(q) for q in data.get("suggested_queries", []) if str(q).strip()][:2]
    return Critique(verdict, str(data.get("missing", "")), queries, str(data.get("reason", "")))
