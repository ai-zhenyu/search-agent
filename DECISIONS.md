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
- **Decision:** (a), the user's choice: accept the latency, keep LLM calls per run low, and run eval batches in the background.

## D15. Fetch agent design (2026-12-07)
- **Problem:** Turn candidate URLs into clean main-body text, reliably and quickly.
- **Options considered:** Raw HTML (too noisy and long); BeautifulSoup with hand-written rules; trafilatura (a library built for main-text extraction); a headless browser (handles JavaScript pages but is heavy and slow).
- **What we tried:** trafilatura on httpx downloads with a normal browser User-Agent; all candidates fetched in parallel threads; keep the first `MAX_PAGES_FETCHED` successes in ranking order; failures recorded with a reason.
- **What we measured** (5 fixed test URLs): all 5 handled in 1.0 s total. britannica.com (872 chars) and cnbc.com (4,896 chars) OK. fifa.com gave **0 characters**: the page is rendered by JavaScript, so the downloaded HTML has no article text. YouTube gave 164 chars (rejected). A nonexistent domain gave a clean ConnectError.
- **Decision:**
  - trafilatura with no headless browser (keeps it simple and fast).
  - Pages under 300 characters count as failures (paywall, login or JavaScript page).
  - PDFs are rejected for now (possible later addition).
  - Extra candidates act as backups.
  - Known gap: JavaScript-only sites like fifa.com can't be read, even when they're the best source.

## D16. Search + fetch fixes after the first end-to-end measurement (2026-12-07)
- **Problem:** First search-then-fetch run on the 5 eval questions (`python -m agents.fetch_agent --eval`):
  - q01: the agent **never searched**. It replied straight away (1 LLM call, 0 searches, 0 pages).
  - About a third of downloads failed (6/19: JavaScript pages, 403 blocks, PDFs), while the agent picked only 3-6 candidates. q03 and q05 ended up with only 2 pages each.
  - q05's 2 surviving pages both argued "Amazon is longer". The Britannica page for the other side failed, so the evidence was one-sided.
- **Options considered:** For skipped searches: a stronger prompt instruction, or `tool_choice="required"` on step 1 (guaranteed by the API). For too few pages: ask the model to pick more (costs nothing extra but isn't guaranteed), or automatically add the unpicked results as backups (deterministic).
- **What we tried:** `tool_choice="required"` on the first step (`run_agent(require_tool_first=True)`), and padding candidates with unpicked results in Google order up to `MAX_CANDIDATES`. The agent's own picks stay first.
- **What we measured** (run 1 → run 2):

  | Metric | Run 1 | Run 2 |
  |---|---|---|
  | Questions whose key facts appear in fetched text | 4/5 | **5/5** |
  | Pages fetched (q01-q05) | 0, 3, 2, 4, 2 (11) | 3, 4, 5, 4, 5 (**21**) |
  | Backup pages among those fetched | n/a | 8 of 21 |
  | Fetch failures | 6/19 | 11/32 (403/429 blocks, JavaScript pages, Quora/Reddit login walls) |
  | Cost for 5 questions | ~$0.015 | ~$0.021 |
  | q05 evidence | one-sided (pro-Amazon) | both sides (Guinness, Britannica, USGS, National Geographic, Wikipedia) |

- **Decision:** Keep both fixes. Also add quora.com and reddit.com to `SKIP_DOMAINS` (5/5 of their fetches failed); not re-measured yet.

## D17. Answer agent and citation checking (2026-12-07)
- **Problem:** Answers must use only the fetched text, and citation support must be measurable without a human.
- **Options considered:** (a) free-text answer with [n] markers only; (b) JSON with [n] markers plus a verbatim quote per citation, checked by code; (c) an LLM judge for every citation (an extra ~10 s call per run on our gateway, plus cost).
- **What we tried:** (b). One LLM call with no tools. Sources are numbered `[1]..[n]` with title, URL and text. The model returns `{"answer", "citations": [{"source", "quote"}], "insufficient_evidence"}`. Code then checks each quote against its source after normalizing case, whitespace, quote marks and dashes. Offline tests: a real quote with an en dash vs a hyphen → found; a paraphrase → not found; a citation to a nonexistent source → flagged; a non-JSON reply → `parse_ok=False`.
- **What we measured:** First full run (q02 via `cli.py`): correct answer, 2/2 quotes verified, 4 pages, ~$0.006, 145 s (search 95 s, fetch 1.5 s, answer 48 s).
- **Decision:** (b). It's free, deterministic and gives a per-citation verified flag that stage 6 can score directly. Limitation: a verified quote shows the text exists in the source, not that it supports the claim. A sample can be judged by hand or by an LLM later.
- **Follow-up (same day), after the 5-question full run:** all 5 answers were correct by manual comparison with `expected_answer`, and 9/10 quotes were verified. The single failure (q04) was a real quote shortened with "...", which the exact-substring check rejected. **Change:** a quote with "..." passes if every piece appears in the source in order (tested: in order → pass, wrong order → fail, paraphrase → fail). Re-checked offline against the stored page text: **12/12** citations across all 6 logged runs verified. Also added "plain text only, no markdown" to the prompt (q04 used `**bold**`). Stage 6's scorer must recompute verification from the stored text rather than trust the stored flag.

## D18. Run log format (2026-12-07)
- **Decision:** One JSON file per run, `runs/<YYYYMMDD-HHMMSS>-<6 hex>.json`, containing: the question; a config snapshot (UPPER_CASE constants only, so no API keys); per round, the search output (queries, all results, candidates, trace) and fetch output (pages **with their text**, so citations can be re-checked offline, plus failures with errors); the answer and citations; usage and cost; seconds per stage; any error. A flat `summary` block at the top-level gives the queries, URLs fetched and failed, the answer, citations verified, cost and time for quick reading. Checked: no key-like strings in the log.

## D19. Evaluation set grown to 15 questions (2026-12-09)
- **Problem:** 5 questions are too few to measure anything; the user asked for 15 (target 20-30 later).
- **Decision:** Added q06-q15 to cover more question types: simple fact (Eiffel Tower), exact numeric (speed of light), comparison with arithmetic (Burj Khalifa vs Shanghai Tower), **multi-hop** (US president at Hubble's launch), recent numeric (2026 Winter Olympics golds), recent events (2026 Nobel Prize in Physics, 2026 Best Picture), **false premise** (Einstein's "second" Nobel), disputed/definitional (tomato), comparison with varying numbers (Spanish vs English native speakers).
- **What we did:** Checked the three 2026 answers with real Serper searches before writing them down: Norway 18 golds (Yahoo Sports medal table), Francis Halzen / IceCube (nobelprize.org), One Battle After Another (oscars.org). Noted a trap: an abc.com snippet lists "Bugonia" (a nominee) first under Best Picture.

## D20. Evaluation method (2026-12-09)
- **Problem:** Measure recall, correctness and citation support repeatably and cheaply.
- **Options considered for correctness:** (a) human grading only (free, most trusted, slow); (b) LLM judge only (automatic, but the judge may be wrong, and it's the same model family judging itself); (c) both, with human grades used to check how far the judge can be trusted.
- **Decision:** (c), plus a strict automatic check.
  - **Recall:** a gold domain among the candidates (search recall); a gold domain actually fetched; the share of `key_facts` regexes found in the fetched text (evidence recall, which doesn't depend on our gold-domain lists).
  - **Correctness:** the share of `key_facts` in the answer (automatic, strict, misses rewordings); an LLM judge (correct / partial / incorrect against `expected_answer` and the grading notes, cached per run in `eval/judgments/`, so re-scoring is free); optional human grades from `eval/reports/<batch>_human.csv`, with judge-human agreement reported.
  - **Citation support:** quotes rechecked from the stored page text.
  - **Also:** cost, time, pages and fetch failure rate.
- **Tooling:** `python -m eval.run_eval` runs a batch (each run is tagged in `meta` with the batch and question id; the batch file is in `eval/batches/`), then `python -m eval.score <batch>` writes `eval/reports/<batch>.md/.json`.
- **Parallelism:** `EVAL_PARALLEL = 3`. The gateway's ~10 s per call is waiting time, not a capacity limit, so running 3 questions at once should cut wall time about 3x. Measured below.
- **Validation:** Scored the 5 stage-5 runs as batch `stage5` (no judge): numbers match the manual stage-5 table (evidence 100%, answer facts 100%, citation support 100%). Gold domain fetched was 80%: q01's pages were Al Jazeera, NPR and similar, not on our gold list. That's a known limitation of gold lists, which is why evidence recall is the main recall metric.

## D21. Gateway outage during the first 15-question batch (2026-12-09)
- **Problem:** Batch `20261209-144314` failed on all 15 questions. heyroute returned HTTP 503 `model_unavailable` for gpt-6.1-terra ("temporarily unable to process requests; retry in 5 s or switch models"). Each run stopped at its first LLM call, so no answers were produced and the batch was not scored. Its 15 failed run logs are kept as evidence.
- **What we tried:** 3 single sequential calls with no parallelism: all 503 within 0.1 s, so parallel requests were not the cause. Checked other models at the same moment: gpt-5.6-terra, gpt-6.1-sol and gpt-6-sol all answered, in 1-4 s (much faster than the ~10 s measured in D14). The gateway also now lists gpt-6.2-astra and gpt-6.2-sol.
- **Options:** (a) wait for gpt-6.1-terra to come back, which keeps results comparable with stage 5; (b) switch to an available model, e.g. gpt-5.6-terra ($2/$12 per 1M tokens) or gpt-6.1-sol ($2/$10), about 2x the cost. Stage 5 numbers would then come from a different model.
- **Decision:** (b), the user's choice: switch to **gpt-6.1-sol** rather than gpt-5.6-terra. It is the same 6.1 generation as gpt-6.1-terra and cheaper on output ($2 / $0.10 cached / $10 vs $2 / $0.20 / $12 per 1M tokens). Verified before switching: it answers as itself and makes a correct tool call, also with `tool_choice="required"`, in 1.3-1.8 s. Consequence: results from stages 3-5 (gpt-6.1-terra) and stage 6 onward (gpt-6.1-sol) come from different models. Cost per run is expected to be roughly 2x.

## D22. Stage 6 baseline and first measured iteration (2026-12-09)
- **Problem:** Get a baseline on all 15 questions and fix what it exposes.
- **Baseline** (batch `20261209-144857`, gpt-6.1-sol, 65 s wall time for 15 questions at 3 in parallel): judge 87% (12 correct / 2 partial / 1 incorrect), evidence recall 93%, citation support 100%, 2 uncited answers, $0.0215/question. Failure analysis from the run logs:
  - q12 (incorrect): all 6 candidates were the same syndicated article on 6 local-TV domains, and all returned HTTP 403, so 0 pages were fetched and the answer was "can't answer". The query was also malformed: `site.oscars.org`.
  - q07, q15 (uncited): the model wrote prose before a broken JSON object, so `parse_ok=False` and the citations were lost (both answers were still correct).
  - q03 (partial): the fetched Wikipedia table mixed a 2023 figure for Nigeria with a 2026 figure for Brazil, giving a 9.6M gap; the answer itself flagged the date mismatch.
  - q04 (partial): the answer agent was over-cautious ("no combined total") although a fetched title said "$10bn".
  - 3 search-selection fallbacks (the agent's final pick list was not parseable).
- **Options considered for the JSON failures:** a stronger prompt, or **JSON mode** (`response_format={"type":"json_object"}`, enforced by the server and also supported by Ollama). For `site.` queries: a prompt hint, or a fix in code.
- **What we tried (v2, batch `20261209-145155`):** JSON mode for the answer agent and the judge, plus a prompt hint for `site:` syntax.
- **What we measured (v2):** judge **97%** (14 correct / 1 partial), evidence recall 100%, gold domain among candidates 100%, 0 unparseable answers, 0 uncited answers, citation support 96%, $0.0251/question.
  - The one unverified quote (q07) was genuine but came from a table: the model left out trafilatura's `|` cell separators. **Fix:** treat `|` as whitespace in the quote check. Re-scored: citation support 100%.
  - The `site:` prompt hint was ignored (q12 and q14 still used `site.`). **Fix:** `fix_operators()` rewrites `site.x.com` to `site:x.com` in code (unit-tested; not yet measured in a batch).
  - Search-selection fallbacks stayed at 3 (q07, q11, q13); all three answers were still correct.
- **Caveat:** one run per question on 15 questions. q12 went from incorrect to correct mostly because the search returned different results, not because of a fix. A 1-2 question difference is within run-to-run noise. Repeated batches are needed before claiming small gains.
- **Decision:** Keep JSON mode, the table-aware quote check and the `site:` rewrite. Next candidates: (1) the stage 7 critic / second search round when evidence is missing (q12 baseline); (2) make the search agent's final pick list a tool call (`submit_selection`) to remove fallbacks; (3) test a "don't put a guessed answer in the query" prompt; (4) human-grade a batch to check the judge.

## D23. Web frontend (2026-12-09)
- **Problem:** The user wants to type questions in a clean, professional interface and see which agent contributes what. The core must stay interface-free (D2).
- **Options considered:** Streamlit or Gradio (fast to build, but they hide the step-by-step flow behind their own widgets and look generic); FastAPI plus a hand-written HTML/JS page (more code, full control over showing each agent); Server-Sent Events vs. a fetch-based NDJSON stream for live updates.
- **What we built:**
  - **Events:** `orchestrator.answer_question(on_event=...)` emits structured events: `run_start`, `agent_start`, `search_query` (per search), `agent_done` (per agent, with its usage and output), `fetch_page` (per URL, as each download finishes), `run_done`. The search and fetch agents accept an optional `on_event`; nothing in the core prints or knows about the web.
  - **Per-agent usage:** a `_StageMeter` records time, LLM calls, tokens, searches and cost for each agent. It is also saved in the run log as `stages` (useful for the evaluation).
  - **Server:** `web/app.py` (FastAPI, bound to 127.0.0.1 only). `POST /api/ask` runs the orchestrator in a thread and streams events as NDJSON. We chose POST + fetch streaming over EventSource because EventSource auto-reconnects when a stream ends, which would silently re-run (and re-pay for) the question.
  - **Page:** `web/static/index.html` (no build step, no JS framework). It shows a three-card agent pipeline with live status, time and cost; the answer with clickable citation chips and one card per source with every quote and its verified/unverified badge; a live activity timeline tagged by agent; the search agent's queries, its reasoning and its candidates (picked vs. backup); and the fetch agent's per-page result (source number, failure reason, or not needed). Light and dark mode; responsive.
  - **Safety:** all web-derived text (titles, snippets, quotes, errors) is inserted with `textContent`, never as HTML. Questions are limited to 500 characters.
- **What we measured:**
  - Live run ("2026 Nobel Prize in Physics"): events streamed in order over 13.4 s. Search 9.3 s / $0.0074 (3 LLM calls, 2 searches), fetch 1.3 s / $0 (8 pages, all OK), answer 2.9 s / $0.0104.
  - Second live run (tomato): search $0.0037 vs. answer $0.0115. The answer agent is the most expensive step because it reads ~5k tokens of page text.
  - Headless test (jsdom in Node, replaying a captured event stream, including a simulated mid-run failure): no JS errors; all metrics, badges and verified quotes render; injected `<b>` in an error message is shown as text.
  - Found and fixed: several quotes from the same source produced duplicate source cards; the "Working on…" spinner stayed visible after a failure.
- **Decision:** FastAPI + plain HTML/JS with NDJSON streaming. Built before stage 7 at the user's request; the critic's events will slot into the same pipeline view.

## D24. Critic agent and a second search round (2026-12-09)
- **Problem:** Some runs end with too little evidence. Baseline q12: every page blocked, so "can't answer". The first draft can also answer only part of the question, or cite a quote that doesn't really support its claim.
- **Options considered:** (a) no loop; (b) a deterministic trigger only (search again when 0 pages were fetched); (c) an LLM critic that reviews each draft and can request one more round; (d) a critic that re-reads all page text (more thorough, but ~5k extra tokens per run).
- **What we built:** (b) + (c), capped at `MAX_ROUNDS = 2`.
  - `agents/critic_agent.py`: one JSON-mode call that reads the question, the draft, the draft's quotes with their verified flags, the source titles and the failed domains (~1k tokens, not the page text). It returns `sufficient` / `insufficient` plus what is missing and up to 2 query ideas. It must judge completeness and support, not truth. An unparseable reply counts as `sufficient` so errors can't cause loops.
  - If round 1 fetched no pages, the critic is skipped and round 2 starts straight away.
  - Round 2's search agent gets feedback (what is missing, the critic's queries, queries already tried, sites that blocked us) and skips URLs already tried. The answer is rewritten from **all** pages (`MAX_PAGES_FOR_ANSWER = 8`); the critic never runs on the last round.
  - `answer_sources` in the run log maps citation numbers to URLs across rounds, and the scorer uses it.
  - Limits: `MAX_TOKENS_PER_RUN` raised from 30k to 50k; page budget = 5 × rounds.
  - `run_eval --max-rounds N` allows on/off comparisons.
- **Tests before the eval:** (A) simulated round 1 with no downloads → critic skipped, round 2 told "these sites blocked downloads: oscars.org…", correct answer with 1/1 verified quote. (B) simulated "insufficient" → round 2 searched for the gap, and the final answer cited source [5] (a round-2 page), verified. Frontend replay with two rounds: no JS errors.
- **What we measured** (two batches back to back, same model and questions):

  | Metric | Critic off (max 1 round) | **Critic on (max 2 rounds)** |
  |---|---|---|
  | LLM judge | 93% (14 correct / 0 partial / 1 incorrect) | **97%** (14 / 1 / 0) |
  | Evidence recall | 93% | **100%** |
  | Gold domain fetched | 80% | **100%** |
  | Citation support | 100% | 100% |
  | Runs with a 2nd round | 0% | 33% (5/15) |
  | Avg pages | 4.3 | 5.9 |
  | Avg cost / question | $0.0217 | **$0.0317 (+46%)** |
  | Avg time / question | 25 s | 47 s (the gateway was slow during both batches) |

  - **Same-run comparison** (the judge applied to the round-1 drafts of the 5 two-round runs, so search luck is removed): round 2 turned **2 incorrect drafts into correct answers**. q12 was saved by the no-pages trigger; q15's draft said "sources don't establish it" and the critic caught that. Without round 2 this batch would have scored about 90% instead of 97%.
  - q02 and q09 were already correct, but their quotes didn't fully support the claim ("the listed match was the final", "Bush was president then"). The critic flagged exactly that, and round 2 added supporting sources. q13 got a round it didn't need.
  - **Critic precision:** of 4 LLM-triggered rounds, 1 changed correctness, 2 improved support, 1 was unnecessary. It missed q14's partial (the berry/legal detail), which isn't a support problem.
  - **Noise:** the same no-critic configuration scored 97% (v2) and 93% (this repeat); q12 failed again here (every candidate blocked). Single-batch differences of ±1 question are noise, which is why the same-run draft comparison is the stronger evidence.
- **Decision:** Keep the critic on (`MAX_ROUNDS = 2`) by default. It fixes the failure cases we observed at +46% cost. The no-pages trigger alone is free and would capture q12 but not q15. A cheaper option for later: only run the critic when the draft flags insufficient evidence or a quote fails verification.
