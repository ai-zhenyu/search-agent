# Multi-Agent Web Search Assistant — Project Writeup

*A living report, updated at the end of every work session. Detailed design rationale is in [DECISIONS.md](DECISIONS.md).*

**Status (2026-12-09):** All stages (0–8) are done. On 15 evaluation questions (model gpt-6.1-sol), the full system with the stage 7 critic scores **97% correct** (LLM judge, 0 incorrect), **100% evidence recall** and **100% citation support**, at about $0.032 per question. In the same session, the same pipeline without the critic scored 93%. Judging the round-1 drafts directly shows the second round turned 2 wrong drafts into correct answers (D24). **A web frontend** (`python -m web.app`, then open http://127.0.0.1:8000) shows each of the four agents working live, including the critic's verdict and any second round. Next: human-grade a batch to check the judge, and make the critic cheaper.

---

## Summary: how the search agent was built with tools

### The idea in one paragraph

An LLM on its own can only produce text: it cannot search the web, and its knowledge stops at its training date. **Tool calling** fixes that. We describe Python functions to the model, the model replies "call `web_search` with this query" instead of answering, **our code** runs the function, and the result goes back into the conversation. Repeating this until the model gives a final answer is an **agent loop**. We wrote that loop by hand (about 40 lines, no framework) and built three agents around it, coordinated by plain Python.

### Step by step

1. **One gateway to the LLM** (`core/llm.py`). Every model call goes through `call_llm()`, which also records tokens and cost in a per-run `Budget` and enforces hard limits (tokens, searches, pages). This made swapping models trivial: we changed models twice, once because the gateway silently substituted a model and once because of an outage.
2. **Tools are plain functions** (`tools/`). `serper_search(query)` returns Google results through the Serper API; `fetch_url(url)` downloads a page and extracts its main text with trafilatura. Neither uses an LLM.
3. **The agent loop** (`core/agent_loop.py`). Each tool is described to the model with a name, a description and a JSON Schema of its arguments. Each turn, the model either requests tool calls (we run them and append each result as a `tool` message linked by its call id) or answers in plain text, which ends the loop. Safeguards:
   - a step limit, after which one final call with tools disabled forces an answer;
   - tool errors are returned to the model as text so it can recover instead of crashing;
   - `tool_choice="required"` on the first step, because the model once answered from memory without searching at all.
4. **The search agent** (`agents/search_agent.py`) is the real tool-using agent. It writes its own queries, decides whether to search again (1 search for easy questions, up to 3 for hard ones, sometimes several at once), and picks the best results. Design choices that made it reliable:
   - results are shown to the model with short IDs (`[R7] title | domain | snippet`) and the model returns IDs, never URLs, so it can't invent a link;
   - limits are enforced **inside** the tool (past the limit, it tells the model to stop);
   - things the model kept getting wrong are fixed in code rather than in the prompt (`site.x.com` → `site:x.com`);
   - its picks are padded with backups, because about a third of web pages can't be downloaded.
5. **The fetch agent** (`agents/fetch_agent.py`) is deliberately **not** an LLM. Downloading and cleaning pages is deterministic, so it's faster, free and testable. It downloads all candidates in parallel and keeps the first 5 that work, in ranking order.
6. **The answer agent** (`agents/answer_agent.py`) is one LLM call with no tools. It sees only the fetched text, as numbered sources, and must return JSON (enforced with **JSON mode**) containing the answer with `[n]` markers and an exact supporting quote for each citation. Our code then checks every quote against its source, giving a free, automatic citation-support score.
7. **The critic agent** (`agents/critic_agent.py`) is one LLM call with no tools. It reads the draft answer, which of its quotes were verified, and the source titles (not the full page text, to keep it cheap), and replies in JSON: `sufficient`, or `insufficient` plus what is missing and up to 2 query ideas. It must judge completeness and support, not whether the answer is true.
8. **The orchestrator** (`orchestrator.py`) runs search → fetch → answer → critic. If the critic says "insufficient", or if no pages could be downloaded at all, it runs **one more round**: the search agent gets the critic's feedback, the queries already tried and the sites that blocked us, and skips URLs already tried; then the answer is rewritten from the pages of **both** rounds. `MAX_ROUNDS = 2` is a hard cap, and the critic never runs on the last round, so it can't loop. The orchestrator also measures time and cost per agent, saves a structured JSON log of every run, and emits events that the terminal app and the web frontend display. The core never prints, so both interfaces share it.
9. **Evaluation** (`eval/`). 15 questions of 9 types, scored for recall, correctness (key facts plus an LLM judge plus optional human grades) and citation support. The baseline scored 87%; reading the failed runs' logs led to JSON mode and two small fixes (97%). Adding the critic took a same-session repeat from 93% to 97% with 0 incorrect answers, at +46% cost.

### Lessons learned

- **Prompts are suggestions; code is a guarantee.** Searching, the JSON format and the `site:` syntax were all unreliable as prompt instructions and became reliable once enforced by the API (`tool_choice`, JSON mode) or by our code.
- **Not every agent needs an LLM.** The deterministic fetch agent is the fastest and cheapest part of the system, and it never makes things up.
- **Logs make agents debuggable.** Every fix was found by reading a run log, not by guessing.
- **The environment is the hardest part.** Gateway model substitution, an outage, a 10 s per-call latency, and websites that block downloads (36% of fetches) took more effort than the agent logic itself.
- **Measure noise before claiming gains.** With 15 questions and one run each, a 1–2 question difference can be luck. The identical no-critic setup scored 97% once and 93% the next time. The stronger evidence for the critic came from comparing each run's own round-1 draft with its final answer.
- **A reviewer is good at "is this supported?", not "is this true?".** The critic caught drafts that dodged the question or cited quotes that didn't really back the claim. It didn't catch a subtle partial answer whose citations looked fine.

### Is this a supervisor or a network architecture?

**Neither exactly, but much closer to a supervisor. It is a hub-and-spoke topology whose hub is ordinary code, not an LLM: a mostly fixed workflow with one LLM-driven decision point (the critic).**

| | Network architecture | Supervisor architecture | **This project** |
|---|---|---|---|
| Who decides which agent runs next? | Each agent decides and hands off to any other agent | A central **LLM** supervisor decides | Central **Python** orchestrator, fixed order; the **critic (LLM)** decides only "stop, or one more round" |
| Do agents talk to each other? | Yes, peer to peer | No, only through the supervisor | **No**, only through the orchestrator |
| Shape | Many-to-many graph | Hub and spoke | **Hub and spoke**, run as a pipeline |
| Predictability, cost control | Lowest | Medium | **Highest** |

- **Why not a network:** our agents never call or hand off to each other. Each receives a typed input from the orchestrator and returns a typed output (`SearchAgentOutput`, `FetchAgentOutput`, `Answer`).
- **Why "supervisor-style":** all coordination and data flows through one central component, as in a supervisor architecture. Even the critic doesn't talk to the search agent directly: it returns a verdict, and the orchestrator turns it into feedback for the next round.
- **Why not a full supervisor:** an LLM supervisor would choose freely among all agents at every step. Here the order is hard-coded, and the critic's choice is limited to "done" or "one more round", with a hard cap of 2 rounds. The other "agentic" decisions happen **inside** the search agent (which queries, how many, which results).
- **Stage 7 moved it toward a supervisor:** the critic is a "reflection" (generate, then review) step. It is the one place where an LLM decides what happens next. That's the supervisor's key ingredient, but in a constrained form we can still cost-cap and measure.
- **Why this was the right choice here:** the project is graded on measurable recall, correctness and citation support within a ~$5 budget. A near-fixed pipeline makes every run predictable, cheap and comparable across evaluation batches. Run cost is bounded: at most 2 rounds, about $0.06 worst case.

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
| Critic agent | Yes | Reviews the draft: is every part answered and supported by verified quotes? If not, says what is missing and sends the search agent out again (at most `MAX_ROUNDS = 2`) |

### Data flow

```
question
  round 1:
  → SearchAgent  → SearchAgentOutput (queries, ranked candidates: picks + backups)
  → FetchAgent   → list[FetchedPage] + list[FetchFailure]
  → AnswerAgent  → Answer {text, citations: [{source_n, url, quote, verified}]}
  → CriticAgent  → Critique {verdict, missing, suggested_queries}
       sufficient → done
       insufficient (or 0 pages fetched) → round 2:
  → SearchAgent (+ feedback, skipping URLs already tried) → FetchAgent
  → AnswerAgent on the pages of BOTH rounds (max 8) → done (no critic on the last round)
  → RunLog JSON in runs/ (every round, every critique, answer_sources)
```

A plain-Python **orchestrator** (not an LLM) calls the agents in order and passes typed dataclasses between them. The core logic has no `print` or `input`, so a frontend can be added later without rewriting it.

### Key building blocks

- **`core/llm.py` → `call_llm()`:** the only function that talks to an LLM. Swapping providers (for example a local Ollama model) only touches this file and `config.py`.
- **`core/budget.py` → `Budget`:** one per run. It counts tokens, searches and pages, estimates the cost, and stops the run when a hard limit is reached.
- **`config.py`:** the model, prices and all hard limits in one place.
- **`core/agent_loop.py` → `run_agent()`:** the hand-written agent loop. Each turn, the LLM either asks for tool calls (we run them and send back the results) or gives a final answer. After `MAX_AGENT_STEPS`, one last call with tools disabled forces an answer. Tool errors go back to the model as text so it can recover.
- **`agents/search_agent.py`:** the model searches with a `web_search` tool. It sees results as short IDs (`[R7] title | domain (date) / snippet`) and finishes with `{"selected": ["R3", ...], "notes": ...}`. Picking IDs instead of URLs means it can't invent a URL. Video and social sites are hidden from it, and duplicates are removed. The first step uses `tool_choice="required"`, so it must search at least once. Its picks are padded with unpicked results as backups, up to 8 candidates.
- **`agents/answer_agent.py`:** one LLM call with no tools. It sees only the fetched pages, numbered `[1]..[n]`, and returns JSON: an answer with `[n]` markers, a verbatim supporting quote per citation, and an `insufficient_evidence` flag. Code then checks every quote against its source's text (ignoring case, spacing, quote-mark and dash differences, and allowing "..." for skipped words). That gives a free, automatic citation-support check.
- **`agents/critic_agent.py`:** one JSON-mode LLM call (~1k tokens) on the draft, its quotes' verified flags, source titles and failed domains. An unreadable reply counts as "sufficient", so a glitch can never cause an extra round (D24).
- **`orchestrator.py` → `answer_question()`:** plain Python that runs the rounds (search → fetch → answer → critic), builds the round-2 feedback, combines pages across rounds, times each agent, catches errors, and saves the run log. It reports progress through a callback instead of printing, so a frontend can reuse it.
- **`web/app.py` + `web/static/index.html`:** the web frontend. The orchestrator emits a structured event for each step (each search, each page download, each agent finishing with its usage), and the server streams them to the browser as they happen. The page shows the agent pipeline with live status, time and cost; the answer with clickable citations and a verified badge for every quote; a live activity timeline tagged by agent; and the search agent's candidates and the fetch agent's per-page results (D23).
- **`cli.py`:** the terminal app. It prints progress, the answer, the sources, how many quotes were verified, the cost and the log path.
- **`agents/fetch_agent.py`** (no LLM): downloads all candidates in parallel with httpx and extracts the main text with trafilatura. It keeps the first 5 successes in ranking order and records every failure with a reason (HTTP 403, timeout, JavaScript page, PDF, ...).

### Hard limits (per run)

| Limit | Value |
|---|---|
| Search rounds (critic loop) | 2 |
| Queries per round | 3 |
| Results per query | 8 |
| Pages fetched per round | 5 |
| Pages the answer agent reads (all rounds) | 8 |
| Characters kept per page | 6,000 |
| Tokens per run | 50,000 (raised from 30,000 for 2 rounds) |
| Agent steps | 6 |

## 3. Technology choices (summary)

| Area | Choice | Why (details in DECISIONS.md) |
|---|---|---|
| Language | Python 3.14 | All dependencies install cleanly (D4) |
| Search | Serper.dev | Real Google results as JSON; scraping google.com is against Google's terms (D1) |
| LLM access | heyroute.ai gateway, OpenAI-compatible API | The user has credit there (D9) |
| Model | `gpt-6.1-sol`, reasoning effort "low" | Originally gpt-6.1-terra (D9); switched during a terra outage, after verifying identity and tool calling (D21) |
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

**Spend so far (2026-12-09):** about $2.0 in LLM calls (estimated; mostly the four 15-question batches), out of the $5 budget, plus Serper searches from the free credits.

### Stage 6: evaluation tooling (built; full batch pending)

- **Question set:** 15 questions (D19), covering simple fact, numeric, comparison, multi-hop, recent events (2026), false premise and disputed/definitional. The 2026 answers were checked with real searches first.
- **`python -m eval.run_eval`:** runs a batch, 3 questions at a time, tagging each run log with its batch and question id.
- **`python -m eval.score <batch>`:** produces a Markdown and JSON report (D20):
  - Recall: a trusted domain among candidates and among fetched pages; the share of key facts present in the fetched text.
  - Correctness: key facts present in the answer (automatic); an LLM judge (correct / partial / incorrect, cached); optional human grades from a CSV, with judge-human agreement.
  - Citation support: quotes rechecked against the stored page text.
  - Cost, time, pages and fetch failure rate.
- **Scorer check on the 5 stage-5 runs** (batch `stage5`, no judge): evidence recall 100%, key facts in answer 100%, citation support 100%, trusted domain fetched 80% (q01's pages were Al Jazeera and similar, which aren't on the gold list; this is why evidence recall is the main recall metric). Average $0.0076 and 162 s per question, fetch failure rate 43%.
- **First 15-question batch:** failed. The gateway returned 503 `model_unavailable` for gpt-6.1-terra on every request, while other models on the gateway still worked (D21). We switched to **gpt-6.1-sol** (the user's choice), which is the same 6.1 generation and was verified for identity and tool calling. On this model the gateway answered in 1–2 s instead of about 10 s.

### Stage 6: baseline vs. first iteration (15 questions, gpt-6.1-sol)

| Metric | Baseline | v2 (JSON mode) |
|---|---|---|
| **Correctness: LLM judge** | 87% (12 correct / 2 partial / 1 incorrect) | **97%** (14 / 1 / 0) |
| Correctness: key facts in answer (auto) | 93% | 100% |
| **Recall: key facts in fetched text** | 93% | **100%** |
| Recall: trusted domain among candidates / fetched | 80% / 80% | 100% / 93% |
| **Citation support** (quotes verified) | 100% | **100%** (after the table fix) |
| Answers with no citations | 2 | 0 |
| Unparseable answers / search-selection fallbacks | 2 / 3 | 0 / 3 |
| Fetch failure rate | 39% | 30% |
| Avg cost / time per question | $0.0215 / 13 s | $0.0251 / 13 s |
| Wall time for 15 questions (3 in parallel) | 65 s | 72 s |

**What the baseline exposed** (from the run logs):
- **q12, incorrect:** all 6 candidates were one syndicated article on 6 local-TV sites, and all blocked us (HTTP 403). 0 pages were fetched, so the answer was "can't answer". A second search round would have saved it, which is the motivation for stage 7.
- **q07 and q15, uncited:** the model wrapped broken JSON in prose, so the citations were lost. **Fix:** JSON mode (the server guarantees valid JSON).
- **q03, partial:** a Wikipedia table mixed 2023 and 2026 population figures. The answer noticed and said so, but the gap was off.
- **q04, partial:** the answer agent was over-cautious, saying there was "no combined total" even though a page title said "$10bn".
- **Model ignored instructions:** it kept writing `site.oscars.org` despite a prompt hint, so the tool now fixes it in code. Prompts are suggestions; code is guaranteed.
- **Quote-checker gap:** a genuine quote from a table failed because the model dropped the `|` separators; fixed.

**Honest caveat:** this is one run per question on 15 questions. q12 flipped mostly because the search results differed between runs, so differences of 1–2 questions are within noise. Repeated batches are needed before claiming small gains.

**Cost note:** gpt-6.1-sol costs about $0.025 per question, roughly 3× gpt-6.1-terra. A 15-question batch costs about $0.38.

### Stage 8: web frontend (built before stage 7, at the user's request)

- **What you see:** three agent cards (Search → Fetch → Answer), each with live status and its own time and cost; the answer with clickable `[n]` citations; one card per source with every supporting quote and a ✓/✗ "quote found in source" badge; a live activity timeline tagged by agent; the search agent's queries, reasoning and candidates (picked vs. backup); and the fetch agent's per-page outcome (source number, failure reason, or not needed).
- **How it streams:** the core emits events through an optional callback, so it still has no idea a web page exists. The server runs the agents in a thread and streams one JSON line per event.
- **Per-agent cost** (now also in every run log as `stages`): in a tomato-question run, search was 5.1 s / $0.0037, fetch 0.9 s / $0, answer 2.7 s / $0.0115. **The answer agent is the most expensive step** because it reads about 5k tokens of page text. That makes `MAX_CHARS_PER_PAGE` the main cost lever.
- **Testing:** a live streamed run, plus a headless browser test (jsdom) that replays a captured event stream, including a simulated failure. No JS errors; web text is never inserted as HTML. Two display bugs were found and fixed (duplicate source cards; a leftover spinner after a failure).
- **Stage 7 update:** a fourth card (Critic, with verdict and rounds), a "Round 2 of 2" indicator, round dividers in the search and fetch panels, critic verdicts in the timeline, and a banner when the answer was rewritten in round 2. Replays of a two-round run, an old one-round stream and a failure all passed with no JS errors.

### Stage 7: critic agent and a second search round (D24)

**Tests before the evaluation:** (A) round 1 was simulated to download nothing: the critic was skipped, round 2 was told which sites had blocked us, and it found a correct, verified answer. (B) The critic was forced to say "insufficient": round 2 searched for the gap, and the final answer cited a round-2 page.

**Evaluation:** two batches back to back on the same 15 questions; critic off (max 1 round) vs. critic on (max 2 rounds).

| Metric | Critic off | **Critic on** |
|---|---|---|
| **Correctness: LLM judge** | 93% (14 correct / 0 partial / 1 incorrect) | **97%** (14 / 1 / 0) |
| Recall: key facts in fetched text | 93% | **100%** |
| Recall: trusted domain fetched | 80% | **100%** |
| Citation support | 100% | 100% |
| Runs that used a 2nd round | 0% | 33% (5 of 15) |
| Avg pages the answer read | 4.3 | 5.9 |
| Avg cost per question | $0.0217 | $0.0317 (**+46%**) |
| Avg time per question | 25 s | 47 s (gateway was slow during both batches) |

**What the second round did** (each run's round-1 draft judged directly, so search luck is removed):

| Q | Why round 2 ran | Round-1 draft | Final |
|---|---|---|---|
| q12 Oscars | 0 pages downloaded (all blocked) | none (incorrect) | **correct** |
| q15 Spanish vs English | Draft said "sources don't establish it" | incorrect | **correct** (484M vs 390M, cited) |
| q02 World Cup | Quote didn't show the match was *the final* | correct | correct, better supported |
| q09 Hubble / Bush | Quote didn't connect Bush to the launch date | correct | correct, better supported |
| q13 Einstein | Draft hedged on the false premise | correct | correct (unneeded round) |

- Without round 2, this batch would have scored about 90%; with it, 97%. 2 of the 5 second rounds fixed a wrong answer, 2 strengthened the evidence, and 1 wasn't needed.
- The critic didn't flag q14 (tomato, judged partial), because that is a missing nuance rather than unsupported evidence.
- **Noise check:** the no-critic setup scored 97% in the earlier v2 batch and 93% here (q12 failed again because every candidate blocked us). Batch-to-batch differences of ±1 question are noise; the per-run draft comparison is the more reliable evidence.
- **Decision:** keep the critic on. The no-pages trigger alone is free and would have saved q12 but not q15.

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
- First 15-question batch failed: the gateway's gpt-6.1-terra returned 503 for every request; other gateway models worked. Switched to gpt-6.1-sol at the user's request (D21).
- Baseline batch: judge 87%. Analyzed the failures from the logs, then added JSON mode, the `site:` rewrite and the table-aware quote check. v2 batch: judge 97%, evidence recall 100%, citation support 100% (D22).
- **Stage 8 (frontend, moved ahead of stage 7 at the user's request):** event streaming from the orchestrator, per-agent usage tracking, a FastAPI server and a live web page showing each agent's work (D23).
- Investigated the fetch failures across all 248 logged downloads: about 36% fail, mostly because sites block automated downloads (401/403; all 401s were reuters.com), JavaScript-only pages, PDFs and timeouts. Options are listed under next steps; deferred by the user.
- Added the summary section at the top of this writeup: how the search agent was built with tools, and how the architecture compares with supervisor and network architectures.
- **Stage 7:** critic agent, a capped second search round with feedback, answers built from the pages of all rounds, `answer_sources` in the run log, round-aware scoring and `run_eval --max-rounds`, and a critic card in the frontend (D24). Critic off vs. on: judge 93% → 97%, evidence recall 93% → 100%, cost +46%. Round 2 turned 2 wrong drafts into correct answers.

## 8. Next steps

1. **Human grading:** fill `human_verdict` in `eval/reports/20261209-154048_human.csv` (the critic batch) and re-run `python -m eval.score 20261209-154048` to get judge-human agreement.
2. **Cheaper critic:** run it only when the draft flags insufficient evidence, has an unverified quote, or has few citations, then measure how much of the +46% cost that saves without losing q15-type fixes.
3. **Evaluation:** grow to 20–30 questions; run each configuration 2–3 times to measure noise.
4. **Search agent:** make the final pick list a tool call (`submit_selection`) to remove fallbacks; test a "don't put a guessed answer in the query" prompt.
5. **Frontend polish (optional):** a history of past runs.
6. **Fetch failures (deferred):** deprioritize domains that always fail in our logs (reuters.com, gao.gov, fifa.com, ...); add PDF support. A headless browser is not worth it.
