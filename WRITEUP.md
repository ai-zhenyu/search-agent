# Multi-Agent Web Search Assistant — Project Writeup

*A living report, updated at the end of every work session. Detailed design rationale is in [DECISIONS.md](DECISIONS.md).*

**Status (2026-12-09):** Stages 0–5 of 8 done; stage 6 (evaluation) is built but **blocked**. **The full app works:** `python cli.py "question"` gives a cited answer. On the first 5 evaluation questions: 5/5 answers correct, 100% of citation quotes verified. The question set has grown to 15 and the scoring tools are ready, but the first 15-question batch failed because the gateway's `gpt-6.1-terra` model was unavailable (HTTP 503) (D21). Next: re-run the batch, or switch models (user decision).

---

## 1. Goal

A terminal app that answers a user's question with **live web information** and **cites** its sources. It is built from several small agents with a hand-written agent loop (no agent framework), so every step can be seen, logged and measured.

The project is graded on a **working search** plus an **evaluation** of:
- **Recall:** did we find the pages that contain the answer?
- **Correctness:** is the answer right?
- **Citation support:** does each cited source actually say what the answer claims?

## 2. Architecture

### Agents

| Agent | Uses an LLM? | Job |
|---|---|---|
| Search agent | Yes | Turns the question into search queries, calls Serper (Google results), returns ranked candidate URLs with snippets |
| Fetch agent | No (deterministic) | Downloads the chosen URLs and extracts the main text; records failures |
| Answer agent | Yes | Writes an answer **only** from the fetched text, citing numbered sources with verbatim quotes |
| Critic agent (planned) | Yes | Decides whether the evidence is enough, or sends the search agent out again (with a hard cap on rounds) |

### Data flow

```
question
  → SearchAgent  → list[SearchResult]   (query, rank, title, url, snippet, date)
  → (orchestrator dedupes and keeps the top N)
  → FetchAgent   → list[FetchedPage] + list[FetchFailure]
  → AnswerAgent  → Answer {text, citations: [{source_n, url, quote}]}
  → (CriticAgent → enough evidence? else search again, at most MAX_ROUNDS)
  → RunLog JSON in runs/
```

A plain-Python **orchestrator** (not an LLM) calls the agents in order and passes typed dataclasses between them. The core logic has no `print` or `input`, so a frontend can be added later without rewriting it.

### Key building blocks

- **`core/llm.py` → `call_llm()`:** the only function that talks to an LLM. Swapping providers (for example a local Ollama model) only touches this file and `config.py`.
- **`core/budget.py` → `Budget`:** one per run. It counts tokens, searches and pages, estimates the cost, and stops the run when a hard limit is reached.
- **`config.py`:** the model, prices and all hard limits in one place.
- **`core/agent_loop.py` → `run_agent()`:** the hand-written agent loop. Each turn, the LLM either asks for tool calls (we run them and send back the results) or gives a final answer. After `MAX_AGENT_STEPS`, one last call with tools disabled forces an answer. Tool errors go back to the model as text so it can recover.
- **`agents/search_agent.py`:** the model searches with a `web_search` tool. It sees results as short IDs (`[R7] title | domain (date) / snippet`) and finishes with `{"selected": ["R3", ...], "notes": ...}`. Picking IDs instead of URLs means it can't invent a URL. Video and social sites are hidden from it, and duplicates are removed. The first step uses `tool_choice="required"`, so it must search at least once. Its picks are padded with unpicked results as backups, up to 8 candidates.
- **`agents/answer_agent.py`:** one LLM call with no tools. It sees only the fetched pages, numbered `[1]..[n]`, and returns JSON: an answer with `[n]` markers, a verbatim supporting quote per citation, and an `insufficient_evidence` flag. Code then checks every quote against its source's text (ignoring case, spacing, quote-mark and dash differences, and allowing "..." for skipped words). That gives a free, automatic citation-support check.
- **`orchestrator.py` → `answer_question()`:** plain Python that runs search → fetch → answer, times each stage, catches errors, and saves the run log. It reports progress through a callback instead of printing, so a frontend can reuse it.
- **`cli.py`:** the terminal app. It prints progress, the answer, the sources, how many quotes were verified, the cost and the log path.
- **`agents/fetch_agent.py`** (no LLM): downloads all candidates in parallel with httpx and extracts the main text with trafilatura. It keeps the first 5 successes in ranking order and records every failure with a reason (HTTP 403, timeout, JavaScript page, PDF, ...).

### Hard limits (per run)

| Limit | Value |
|---|---|
| Search rounds | 2 |
| Queries per round | 3 |
| Results per query | 8 |
| Pages fetched | 5 |
| Characters kept per page | 6,000 |
| Tokens per run | 30,000 |
| Agent steps | 6 |

## 3. Technology choices (summary)

| Area | Choice | Why (details in DECISIONS.md) |
|---|---|---|
| Language | Python 3.14 | All dependencies install cleanly (D4) |
| Search | Serper.dev | Real Google results as JSON; scraping google.com is against Google's terms (D1) |
| LLM access | heyroute.ai gateway, OpenAI-compatible API | The user has credit there (D9) |
| Model | `gpt-6.1-terra`, reasoning effort "low" | Cheapest gateway model verified to answer as itself and to call tools correctly (D9) |
| API format | Chat Completions | Ollama-compatible for a later local-model test (D6) |
| Page extraction | httpx + trafilatura, parallel downloads, no headless browser | Fast (all pages in about 1 s) and simple; can't read JavaScript-only pages (D15) |

## 4. Measurability

Every run will write `runs/<timestamp>.json` containing: the question, a snapshot of the config, each round's queries, the raw search results, the URLs selected, fetched and failed (with errors), the answer, the citations with quotes, token counts, the **models that actually answered**, the estimated cost and the time taken. Run logs are committed to git as evidence (D8).

Citation support will be checked automatically: each citation's quote must appear in the fetched text of the source it cites.

## 5. Results so far

| Stage | Test | Result |
|---|---|---|
| 1. LLM call | "In one sentence: what is an AI agent?" | Correct reply; 26 in / 28 out tokens; ~$0.00017 |
| 2. Search tool | "who won the 2026 FIFA World Cup" | 8 results in ~1 s; top 3 correct and authoritative (FIFA, Britannica: Spain 1–0 Argentina, extra time). 3 of 8 were YouTube/Facebook pages with no usable text, and 1 was off-topic |
| 2. Search tool | Invalid API key | Clean `SearchError` (HTTP 403); the key was not shown |
| Model check | Tool-calling test on gpt-6.1-terra | Called `get_time({"city":"Tokyo"})` correctly; the answering model matched the requested one |
| 3. Search agent | 5 draft eval questions | 5/5 have a trusted-domain candidate (details below) |

### Stage 3: search agent on the 5 draft evaluation questions

| Q | Type | Searches | Candidates | Trusted ("gold") domains found | Cost | Time |
|---|---|---|---|---|---|---|
| q01 Everest height | simple fact | 1 | 3 | bbc.com | $0.0026 | 109 s |
| q02 World Cup 2026 | recent event | 1 | 5 | fifa.com, britannica.com, foxsports.com | $0.0025 | 44 s |
| q03 Nigeria vs Brazil | comparison | 3 | 4 | un.org, worldbank.org, worldometers.info | $0.0056 | 78 s |
| q04 JWST cost | numeric | 3 | 4 | science.nasa.gov (plus gao.gov, planetary.org) | $0.0069 | 149 s |
| q05 Nile vs Amazon | disputed | 2 | 4 | britannica.com, nationalgeographic.com | $0.0046 | 151 s |

**Observations:**
- The agent decides how hard to work: 1 search for easy questions, 2–3 for harder ones.
- It used `site:nasa.gov` and `site:britannica.com` queries on its own, and in q03 it ran three searches at once.
- For the disputed question (q05) it deliberately picked sources from both sides.
- It picks only 3–5 candidates, which leaves few backups if pages fail to download in stage 4.
- **Risk:** the model sometimes puts the answer it already believes into the query (for example "8848.86"). That could bias the search toward confirming its prior belief. We'll watch for this in the evaluation.

### Stage 4: search + fetch on the 5 questions (does the downloaded text contain the answer?)

The first run exposed two problems. In q01 the agent answered without searching at all. And about a third of downloads failed while the agent picked only 3–6 pages, so some questions ended with just 2 pages. For q05 those 2 pages both argued one side of the Nile/Amazon debate. Fixes: force a search on the first step, and pad the candidates with backups (D16).

| Metric | Run 1 | Run 2 (after fixes) |
|---|---|---|
| Questions whose key facts appear in the fetched text | 4/5 | **5/5** |
| Pages fetched (q01–q05) | 0, 3, 2, 4, 2 | 3, 4, 5, 4, 5 |
| Backup pages among those fetched | n/a | 8 of 21 |
| Download failures | 6/19 | 11/32 |

Common failure causes: sites blocking automated downloads (HTTP 403/429: gao.gov, npr.org, phys.org), JavaScript-only pages (fifa.com, population.un.org), login walls (Quora, Reddit, now skipped) and PDFs.

### Stage 5: the full app on the 5 questions

| Q | Answer (shortened) | Correct? (by hand) | Quotes verified | Pages | Cost | Time |
|---|---|---|---|---|---|---|
| q01 Everest | 8,848.86 m | ✅ | 1/1 | 5 | $0.003 | 184 s |
| q02 World Cup | Spain beat Argentina 1–0 after extra time | ✅ | 3/3 | 3 | $0.007 | 193 s |
| q03 Nigeria vs Brazil | Nigeria, by about 24.7M (237.5M vs 212.8M) | ✅ | 1/1 | 4 | $0.009 | 158 s |
| q04 JWST cost | About $10B total; $8.8B development | ✅ | 3/3* | 3 | $0.013 | 133 s |
| q05 Nile vs Amazon | "Sources don't settle it": the Nile by convention, some studies say the Amazon | ✅ | 2/2 | 5 | $0.006 | 143 s |

\*Initially 2/3: one real quote used "..." and failed the exact check, so the checker now accepts "..." when the pieces appear in order (D17).

**Where the time goes** (q02 example): search agent 95 s (3–4 LLM calls), fetch 1.5 s, answer 48 s (1 call with ~6k input tokens). Almost all of it is waiting on the LLM gateway.

**Observations:**
- The disputed question (q05) is handled well: the answer reports the disagreement instead of picking a side.
- The search agent still sometimes puts the answer it believes into a query, e.g. `site:fifa.com "Spain" "Argentina" "1-0"`. It also once added "December 2026" (today's month) to a query about a July event.
- fifa.com pages always fail (built by JavaScript), so in one run 4 of 8 candidates were wasted on them.

**Spend so far:** about $0.12 in LLM calls (estimated) and about 60 Serper searches from the free credits.

### Stage 6: evaluation tooling (built; full batch pending)

- **Question set:** 15 questions (D19), covering simple fact, numeric, comparison, multi-hop, recent events (2026), false premise and disputed/definitional. The 2026 answers were checked with real searches first.
- **`python -m eval.run_eval`:** runs a batch, 3 questions at a time, tagging each run log with its batch and question id.
- **`python -m eval.score <batch>`:** produces a Markdown and JSON report (D20):
  - Recall: a trusted domain among candidates and among fetched pages; the share of key facts present in the fetched text.
  - Correctness: key facts present in the answer (automatic); an LLM judge (correct / partial / incorrect, cached); optional human grades from a CSV, with judge-human agreement.
  - Citation support: quotes rechecked against the stored page text.
  - Cost, time, pages and fetch failure rate.
- **Scorer check on the 5 stage-5 runs** (batch `stage5`, no judge): evidence recall 100%, key facts in answer 100%, citation support 100%, trusted domain fetched 80% (q01's pages were Al Jazeera and similar, which aren't on the gold list; this is why evidence recall is the main recall metric). Average $0.0076 and 162 s per question, fetch failure rate 43%.
- **First 15-question batch:** failed. The gateway returned 503 `model_unavailable` for gpt-6.1-terra on every request, while other models on the gateway still worked (D21).

## 6. Problems found and how we handled them

1. **The gateway silently substituted the model (D9).** We asked for `gpt-6-luna`, which the gateway doesn't offer, and `gpt-6.1-sol` answered with no error. That model costs about 20× more at list prices, and the logs would have recorded the wrong model. **Fix:** `call_llm()` now records and prices the model that *actually* answered and warns when it differs from the requested one. We then switched to a model the gateway really serves.
2. **A system environment variable overrode `.env` (D7).** An old OpenAI key set in Windows would have taken priority over `.env`. **Fix:** `.env` is now always the source of truth.
3. **The real gateway prices are unknown.** heyroute's pricing page loads its prices with JavaScript, so cost estimates use OpenAI list prices. **To do:** compare against the heyroute dashboard.
4. **The first evaluation run hung (D13).** The OpenAI SDK waits up to 10 minutes per request by default. **Fix:** a 60 s timeout with 2 retries.
5. **The gateway is slow (D14, accepted).** Even a one-word reply takes about 10 s, for every model on the gateway, with or without reasoning. A full run will take about 1–2 minutes. **Design consequence:** keep the number of LLM calls per run low, and run evaluations in the background.
6. **The agent skipped searching (D16).** On one question the model answered from its own memory instead of searching. **Fix:** `tool_choice="required"` on the first step.
7. **Many pages can't be downloaded (D15, D16).** About a third fail. **Fix:** backup candidates. **Known gap:** JavaScript-only sites such as fifa.com can't be read.

## 7. Session log

### Session 1 — 2026-10-26
- Agreed on the architecture, file structure, data flow and hard limits.
- **Stage 0:** git repo, Python 3.14 venv, requirements, `.gitignore`, `config.py`, `DECISIONS.md`.
- **Stage 1:** `call_llm()` and the `Budget` cost tracker; first real LLM call.
- Pushed to https://github.com/ai-zhenyu/search-agent.

### Session 2 — 2026-11-04
- Checked the new `.env` key. Found that it goes to the heyroute.ai gateway and that the gateway was substituting the model; added detection of the model that actually answered.
- **Stage 2:** `tools/serper.py` Google search tool and the `SearchResult` schema; tested with a real query and an invalid key.
- Decided to keep heyroute (the user has credit there) and switched to `gpt-6.1-terra` after verifying it answers as itself and calls tools correctly.
- Decided to commit run logs to git.
- Started this writeup.

### Session 3 — 2026-12-07
- Drafted the first 5 evaluation questions (`eval/questions.jsonl`), one of each type, with expected answers, key facts and trusted domains (D11).
- **Stage 3:** built the agent loop (`core/agent_loop.py`) and the search agent (`agents/search_agent.py`) (D12). Ran it on all 5 questions: each found at least one trusted source, at about $0.004 per question.
- Fixed a hang by adding an LLM timeout (D13). Measured gateway latency of about 10 s per call across all models (D14); the user accepted it.
- **Stage 4:** built the fetch tool and fetch agent (D15). The first search-then-fetch run found the key facts for 4/5 questions; after forcing a first search and adding backup candidates, 5/5 (D16).
- **Stage 5:** built the answer agent with automatic quote checking (D17), the orchestrator, the run log format (D18) and `cli.py`. Full app on the 5 questions: 5/5 correct, 12/12 quotes verified (after accepting "..." in quotes). The first 6 run logs are in `runs/`.

### Session 4 — 2026-12-09
- Grew the evaluation set to 15 questions (D19); verified the three 2026 answers with real searches.
- **Stage 6 (tooling):** `eval/run_eval.py` (batch runner, 3 in parallel) and `eval/score.py` (recall, correctness with auto check plus LLM judge plus optional human grades, citation support) (D20). Validated the scorer on the 5 stage-5 runs.
- First 15-question batch failed: the gateway's gpt-6.1-terra returned 503 for every request; other gateway models worked (D21, open).

## 8. Next steps

0. **Unblock the evaluation (D21):** re-run `python -m eval.run_eval` once gpt-6.1-terra is back, or switch models.
1. **Stage 6:** `eval/score.py` to score run logs automatically: recall (trusted domain fetched, key facts present in fetched text), correctness (key facts in the answer, plus a manual or LLM-judge check), citation support (quotes rechecked from stored text). Then grow the question set to 20–30.
2. **Possible prompt fix** (to measure in stage 6): tell the search agent not to put a suspected answer or the current month into queries.
3. **Stage 7:** critic agent and the search-again loop, measured against stage 6.
4. **Stage 8 (optional):** frontend.
