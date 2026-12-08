# Design Decisions

Each entry: **Problem**, **Options considered**, **What we tried**, **What we measured**, **Decision**.
Newest entries at the bottom.

---

## D1. Search provider (2026-10-26)
- **Problem:** The search agent needs real Google results.
- **Options considered:** Scraping google.com HTML; Serper.dev; other search APIs.
- **What we tried:** n/a (decided up front).
- **What we measured:** n/a. Scraping violates Google's ToS and breaks easily; Serper returns Google results as JSON and has free signup credits.
- **Decision:** Serper.dev.

## D2. Agent architecture (2026-10-26)
- **Problem:** How to build and connect the agents.
- **Options considered:** Agent framework (LangChain, etc.); hand-written LLM + tool-calling loop.
- **What we tried:** n/a.
- **What we measured:** n/a.
- **Decision:** Hand-written loop, so every step is visible. A plain-Python orchestrator calls the agents in a fixed order and passes typed dataclasses between them. The fetch agent is deterministic (no LLM), which is allowed by the course and makes it cheaper and easier to measure.

## D3. LLM model (2026-10-26)
- **Problem:** Need a cheap but capable model with tool calling, within a ~$5 total budget.
- **Options considered** (USD per 1M tokens, input / output, from OpenAI's pricing page on 2026-10-26):
  - gpt-6-luna: 0.10 / 0.50, current "efficient" model, supports function calling, no retirement date.
  - gpt-5.4-mini: 0.75 / 4.50, stronger but ~8x the price.
  - gpt-5.4-nano: 0.20 / 1.25, scheduled for shutdown 2027-04-01.
  - gpt-5-mini / gpt-5-nano: cheap but shut down 2026-12-11, during the project.
  - gpt-4o-mini / gpt-4.1-mini: older, shut down 2027-01-14.
- **What we tried:** Not yet.
- **What we measured:** Estimated cost per run with gpt-6-luna is ~20k input + ~2k output tokens ≈ $0.003, so $5 covers more than 1,000 runs.
- **Decision:** gpt-6-luna with reasoning effort "low" as the default. Keep gpt-5.4-mini as a comparison model and re-check this choice once the eval set exists.

## D4. Python version (2026-10-26)
- **Problem:** Choose a Python version.
- **Options considered:** 3.14.7 (newest installed), 3.12.10.
- **What we tried:** Installed all dependencies on 3.14. Every package installed from wheels.
- **What we measured:** No install errors.
- **Decision:** Python 3.14. Fall back to 3.12 if a later dependency fails.

## D5. Initial hard limits (2026-10-26)
- **Problem:** Keep every run within budget and stop it from looping forever.
- **Options considered:** n/a (starting values).
- **What we tried:** Not yet.
- **What we measured:** Not yet.
- **Decision:** See `config.py`: 2 rounds, 3 queries per round, 8 results per query, 5 pages, 6,000 characters per page, 30k tokens per run, 6 agent steps. Revisit after the eval runs.

## D6. Which OpenAI API format (2026-10-26)
- **Problem:** OpenAI offers both the Chat Completions API and the newer Responses API. We may switch to a local Ollama model later.
- **Options considered:** Responses API (OpenAI-only features); Chat Completions (Ollama has a compatible endpoint).
- **What we tried:** One Chat Completions call to gpt-6-luna with reasoning_effort="low".
- **What we measured:** It worked: 26 input and 26 output tokens, cost ≈ $0.00002.
- **Decision:** Chat Completions, called only from `core/llm.py::call_llm()`.

## D7. Where API keys are read from (2026-10-26)
- **Problem:** The OpenAI key was also set as a Windows environment variable, which by default overrides `.env`, so a different key could be used without anyone noticing.
- **Options considered:** Rely on the environment variable; make `.env` win.
- **Decision:** `load_dotenv(override=True)`, so `.env` is the single source of truth.

## D8. Commit run logs to git (2026-11-04)
- **Problem:** Run logs are the evidence for the evaluation.
- **Options considered:** Commit `runs/`; ignore it in git.
- **Decision:** Commit `runs/`. The files are small JSON and give a graded history of every run.

## D9. LLM gateway silently substitutes the model (2026-11-04)
- **Problem:** The new OpenAI-format key in `.env` goes to a third-party gateway (`OPENAI_BASE_URL` = heyroute.ai), not to OpenAI. The gateway offers 8 models and none is gpt-6-luna. A request for `gpt-6-luna` was answered by `gpt-6.1-sol` with no error.
- **What we measured:** `response.model` = `gpt-6.1-sol`. At OpenAI list prices that is $2 / $10 per 1M tokens instead of $0.10 / $0.50, about 20x more. The gateway's own prices are unknown.
- **What we changed:** `call_llm()` now records the model that actually answered, prices each call by that model (unknown models are counted as "unpriced"), and warns when it differs from the one requested. Run logs list `models_used`.
- **Options considered:** (a) keep the gateway (the user has credit there) and pick one of its models explicitly; (b) use an official OpenAI key with gpt-6-luna.
- **What we tried:** A tool-calling test ("What time is it in Tokyo?" with a `get_time` tool) on gpt-6.1-terra and gpt-5.6-terra.
- **What we measured:** Both answered as themselves (no substitution) and made a correct tool call: `get_time({"city":"Tokyo"})`, 51 input / 18 output tokens. heyroute's pricing page loads its prices with JavaScript, so the real prices couldn't be read.
- **Decision:** (a) heyroute with **gpt-6.1-terra** (OpenAI list price $1 / $5 per 1M tokens, half of gpt-6.1-sol and cheaper than gpt-5.6-terra). Cost estimates use OpenAI list prices; check real spend on the heyroute dashboard. This replaces the model choice in D3.

## D10. Search tool output (2026-11-04)
- **Problem:** What the search tool returns to the agents.
- **What we tried:** One real query ("who won the 2026 FIFA World Cup"), plus one with an invalid key.
- **What we measured:** 8 organic results in about 1 s; the top 3 were correct and authoritative (FIFA, Britannica). 3 of 8 were video or social pages (YouTube, Facebook) that won't give useful text, and 1 was off-topic. With an invalid key we got a clean `SearchError` (HTTP 403) and the key was not shown.
- **Decision:** Return only organic results as `SearchResult(query, rank, title, url, snippet, date)`. Skip video and social domains later, in the fetch stage (note for stage 4).

## D11. First evaluation set (2026-12-07)
- **Problem:** We need real questions to measure each stage against, before the full eval in stage 6.
- **Options considered:** Wait for stage 6; draft 5 now and grow to 20-30 later.
- **Decision:** 5 draft questions in `eval/questions.jsonl`, one of each type: simple fact, recent event, comparison, numeric, disputed. Each has `expected_answer`, `key_facts` (regexes a correct answer must match), `gold_domains` (trusted sites, used to measure recall) and `notes`. To be reviewed by the user.

## D12. Search agent design (2026-12-07)
- **Problem:** How the search agent picks queries and hands on URLs.
- **Options considered:** (a) The LLM writes queries and we return every result; (b) the LLM writes queries AND picks results; (c) the LLM returns URLs vs. result IDs.
- **What we tried:** (b) with IDs. Each result is shown to the model as `[R7] title | domain (date) / snippet`, and the model ends with `{"selected": ["R3", ...], "notes": ...}`.
- **Decision:**
  - IDs instead of URLs, so the model can't mistype or invent a URL; unknown IDs are dropped.
  - Video and social domains (`SKIP_DOMAINS`) are hidden from the model but kept in `all_results` for recall scoring. This moves the filtering from stage 4 (D10) into the search agent, so the model doesn't waste picks on them.
  - Duplicate URLs across queries are shown only once.
  - The query limit is enforced inside the tool: past the limit, the tool returns an error telling the model to finish.
  - If the selection can't be parsed, fall back to Google's order (`used_fallback` is logged).
  - Today's date goes in the prompt, so time-sensitive questions search for recent pages.
  - Up to `MAX_CANDIDATES = 8` candidates (more than the 5 pages fetched, to cover fetch failures).
- **What we measured** (the 5 eval questions, `python -m agents.search_agent --eval`):

  | Q | Searches | LLM calls | Candidates | Gold-domain hits | Cost | Time |
  |---|---|---|---|---|---|---|
  | q01 Everest | 1 | 2 | 3 | bbc.com | $0.0026 | 109 s |
  | q02 World Cup | 1 | 2 | 5 | fifa.com, britannica.com, foxsports.com | $0.0025 | 44 s |
  | q03 Nigeria vs Brazil | 3 (in parallel) | 2 | 4 | un.org, worldbank.org, worldometers.info | $0.0056 | 78 s |
  | q04 JWST cost | 3 | 4 | 4 | science.nasa.gov | $0.0069 | 149 s |
  | q05 Nile vs Amazon | 2 | 3 | 4 | britannica.com, nationalgeographic.com | $0.0046 | 151 s |

  - 5/5 questions have at least one gold-domain candidate; total cost $0.022.
  - The agent adapts: 1 search for easy questions, up to 3 for harder ones. It used `site:` queries on its own (q04, q05) and ran 3 searches at once in q03.
  - It picked 3-5 candidates, never 8, so there are few backups if fetching fails.
  - **Risk noticed:** the model sometimes puts the answer it already believes into the query ("8848.86", "$9.7 billion"). That can bias the search toward confirming what it already thinks. Watch this in stage 6; a possible prompt fix is "don't include a suspected answer in queries".

## D13. LLM request timeout (2026-12-07)
- **Problem:** The first eval run hung for over 400 s with no output. The OpenAI SDK's default timeout is 10 minutes, so one slow gateway request blocks the whole run.
- **Decision:** `LLM_TIMEOUT_SECONDS = 60` with `LLM_MAX_RETRIES = 2` in `config.py`, passed to the client in `core/llm.py`.

## D14. Gateway latency (2026-12-07) — OPEN
- **Problem:** Search-agent runs took 44-151 s each.
- **What we tried:** Timed a one-word request ("Reply with one word: ok"), with no retries.
- **What we measured:** gpt-6.1-terra took about 10-11 s per call (one cold call took 24 s), the same with reasoning effort "low" or "none". gpt-5.6-terra and gpt-6.1-sol took 11-12 s. So the heyroute gateway adds a fixed ~10 s to every call, whatever the model. It is not our code and not the model's reasoning.
- **Impact:** A full run (search agent 2-4 calls + answer agent 1 + critic 1-2) will take roughly 1-2 minutes. A 30-question eval would take about 1 hour.
- **Options:** (a) accept it and keep LLM calls per run low; (b) ask heyroute support; (c) use an official OpenAI key for speed.
- **Decision:** Pending (user).
