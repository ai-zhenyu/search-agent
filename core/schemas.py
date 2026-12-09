"""Data passed between agents. Each stage adds the dataclasses it needs."""

from dataclasses import asdict, dataclass, field


@dataclass
class SearchResult:
    """One Google result returned by Serper."""
    query: str      # the query that produced this result
    rank: int       # 1 = top result for that query
    title: str
    url: str
    snippet: str
    date: str | None = None   # publication date, when Google shows one

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FetchedPage:
    """Clean main-body text of one downloaded page."""
    url: str
    title: str
    text: str                 # truncated to MAX_CHARS_PER_PAGE
    chars: int                # length of the full extracted text, before truncation
    truncated: bool
    seconds: float

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FetchFailure:
    url: str
    error: str
    seconds: float

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FetchAgentOutput:
    pages: list[FetchedPage]          # successful pages, in candidate order (at most MAX_PAGES_FETCHED)
    failures: list[FetchFailure]
    unused: list[str]                 # fetched fine but not kept (the page limit was already reached)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Citation:
    source: int               # 1-based number of the source, as shown to the answer agent
    url: str
    quote: str                # verbatim supporting text, copied by the model from the source
    verified: bool            # True if the quote really appears in that source's fetched text

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Answer:
    text: str                             # answer with inline markers like [1], [2]
    citations: list[Citation]
    insufficient_evidence: bool = False   # the model said the sources don't answer the question
    parse_ok: bool = True                 # False if the model's JSON couldn't be parsed

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SearchAgentOutput:
    """What the search agent hands to the next stage."""
    queries: list[str]                    # queries actually sent to Serper, in order
    candidates: list[SearchResult]        # agent's picks first, then backups in Google order (at most MAX_CANDIDATES)
    selected_count: int                   # how many of `candidates` the agent picked itself
    all_results: list[SearchResult]       # every result seen, including skipped domains (for recall scoring)
    notes: str = ""                       # the agent's one-line reasoning
    stopped_reason: str = "final"         # "final" | "max_steps" | "budget"
    used_fallback: bool = False           # True if the agent's selection couldn't be parsed and we used Google rank order
    trace: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Critique:
    """The critic agent's review of a draft answer."""
    verdict: str                          # "sufficient" | "insufficient"
    missing: str = ""                     # what the draft lacks (guides the next search round)
    suggested_queries: list[str] = field(default_factory=list)
    reason: str = ""
    parse_ok: bool = True

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Round:
    """One search -> fetch -> answer (-> critic) pass. The critic may trigger another round."""
    number: int
    search: SearchAgentOutput
    fetch: FetchAgentOutput
    answer: Answer | None = None          # draft written from all pages gathered so far
    critique: Critique | None = None      # None if the critic didn't run (last round, or no pages)
    usage: dict = field(default_factory=dict)   # per agent, for this round

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RunResult:
    """Everything about one question, written to runs/<run_id>.json."""
    run_id: str
    started_at: str                       # ISO timestamp
    question: str
    config: dict                          # snapshot of config.py limits and model
    meta: dict = field(default_factory=dict)          # e.g. {"batch": ..., "qid": ...} for eval runs
    rounds: list[Round] = field(default_factory=list)
    answer: Answer | None = None
    answer_sources: list[str] = field(default_factory=list)   # URLs of sources [1]..[n] the final answer saw
    usage: dict = field(default_factory=dict)        # Budget.to_dict()
    seconds: dict = field(default_factory=dict)      # time per stage
    stages: dict = field(default_factory=dict)       # per agent: llm_calls, tokens, searches, cost_usd, seconds
    error: str | None = None              # set if the run stopped early

    def to_dict(self) -> dict:
        return asdict(self)
