# Multi-Agent Web Search Assistant — Project Writeup

*A living report, updated at the end of every work session. Detailed design rationale is in [DECISIONS.md](DECISIONS.md).*

**Status (2026-12-07):** Stages 0–3 of 8 done. The search agent works end to end and found a trusted source for 5/5 draft evaluation questions at about $0.004 per question. Open issue: the LLM gateway adds about 10 s per call. Next: stage 4, the fetch agent.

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
- **`agents/search_agent.py`:** the model searches with a `web_search` tool. It sees results as short IDs (`[R7] title | domain (date) / snippet`) and finishes with `{"selected": ["R3", ...], "notes": ...}`. Picking IDs instead of URLs means it can't invent a URL. Video and social sites are hidden from it, and duplicates are removed.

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
| Page extraction | trafilatura | Main-body text extraction (used in stage 4) |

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

**Spend so far:** about $0.03 in LLM calls (estimated) and about 15 Serper searches from the free credits.

## 6. Problems found and how we handled them

1. **The gateway silently substituted the model (D9).** We asked for `gpt-6-luna`, which the gateway doesn't offer, and `gpt-6.1-sol` answered with no error. That model costs about 20× more at list prices, and the logs would have recorded the wrong model. **Fix:** `call_llm()` now records and prices the model that *actually* answered and warns when it differs from the requested one. We then switched to a model the gateway really serves.
2. **A system environment variable overrode `.env` (D7).** An old OpenAI key set in Windows would have taken priority over `.env`. **Fix:** `.env` is now always the source of truth.
3. **The real gateway prices are unknown.** heyroute's pricing page loads its prices with JavaScript, so cost estimates use OpenAI list prices. **To do:** compare against the heyroute dashboard.
4. **The first evaluation run hung (D13).** The OpenAI SDK waits up to 10 minutes per request by default. **Fix:** a 60 s timeout with 2 retries.
5. **The gateway is slow (D14, open).** Even a one-word reply takes about 10 s, for every model on the gateway, with or without reasoning. A full run will take about 1–2 minutes. **Design consequence:** keep the number of LLM calls per run low.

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
- Fixed a hang by adding an LLM timeout (D13). Measured gateway latency of about 10 s per call across all models (D14, open).

## 8. Next steps

1. **Stage 4:** fetch agent (download pages, extract the main text, log failures).
3. **Stage 5:** answer agent, orchestrator, terminal app and run logs: the first end-to-end system.
4. **Stage 6:** a scoring script over the 5 questions, then grow the set to 20–30.
5. **Stage 7:** critic agent and the search-again loop, measured against stage 6.
6. **Stage 8 (optional):** frontend.
