"""Answer agent: question + fetched pages -> answer with citations. One LLM call, no tools.

The model sees ONLY the fetched text, as numbered sources, and must back each claim with a
verbatim quote. We then check every quote against the source text ourselves, which gives an
automatic citation-support score.
"""

import json
import re

from core.budget import Budget
from core.llm import call_llm
from core.schemas import Answer, Citation, FetchedPage

SYSTEM_PROMPT = """You answer the user's question using ONLY the numbered sources provided. \
Do not use your own knowledge, even if you think you know the answer.

Rules:
- Cite every factual claim with the source number in square brackets, e.g. "Spain won 1-0 [2]."
- For each source you cite, give a short supporting quote copied EXACTLY, word for word, from that source \
(one sentence or less, at most 30 words). Do not paraphrase inside quotes.
- If sources disagree, say so and cite both sides.
- If the sources do not contain the answer, say so plainly and set "insufficient_evidence" to true.
- Be concise: 1-4 sentences unless the question needs more. Plain text only, no markdown.

Reply with ONLY a JSON object, no other text:
{"answer": "<answer with [n] citations>", \
"citations": [{"source": <n>, "quote": "<exact quote from source n>"}], \
"insufficient_evidence": <true|false>}"""


def _format_sources(pages: list[FetchedPage]) -> str:
    return "\n\n".join(
        f"=== SOURCE [{i}] ===\nTitle: {p.title}\nURL: {p.url}\n\n{p.text}"
        for i, p in enumerate(pages, 1)
    )


def _normalize(s: str) -> str:
    """Lowercase, unify quote marks and dashes, collapse whitespace, so harmless formatting
    differences don't count as a wrong quote."""
    s = s.lower()
    s = s.translate(str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                                   "–": "-", "—": "-", " ": " ",
                                   "|": " "}))   # table cell separators from trafilatura's table output
    return re.sub(r"\s+", " ", s).strip().strip(".\"' ")


def quote_in_source(quote: str, source_text: str) -> bool:
    """True if the quote appears verbatim. A quote shortened with "..." passes if every
    piece appears in the source, in the same order."""
    source = _normalize(source_text)
    pieces = [_normalize(p) for p in re.split(r"\.\.\.|…", quote)]
    pieces = [p for p in pieces if p]
    if not pieces:
        return False
    pos = 0
    for piece in pieces:
        pos = source.find(piece, pos)
        if pos < 0:
            return False
        pos += len(piece)
    return True


def run_answer_agent(question: str, pages: list[FetchedPage], budget: Budget) -> Answer:
    if not pages:
        return Answer("I couldn't retrieve any usable web pages, so I can't answer this.", [], True)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Question: {question}\n\nSources:\n\n{_format_sources(pages)}"},
    ]
    reply = call_llm(messages, budget, json_mode=True)
    return _parse_answer(reply.content or "", pages)


def _parse_answer(text: str, pages: list[FetchedPage]) -> Answer:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict) or "answer" not in data:
        # Keep the raw reply so the run isn't lost, but mark it: no checkable citations.
        return Answer(text.strip(), [], parse_ok=False)

    citations = []
    for c in data.get("citations", []):
        try:
            n = int(c.get("source"))
        except (TypeError, ValueError):
            continue
        quote = str(c.get("quote", ""))
        if 1 <= n <= len(pages):
            citations.append(Citation(n, pages[n - 1].url, quote, quote_in_source(quote, pages[n - 1].text)))
        else:
            citations.append(Citation(n, "", quote, False))   # cited a source that doesn't exist
    return Answer(
        text=str(data["answer"]),
        citations=citations,
        insufficient_evidence=bool(data.get("insufficient_evidence", False)),
    )
