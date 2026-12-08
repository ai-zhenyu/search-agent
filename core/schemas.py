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
class SearchAgentOutput:
    """What the search agent hands to the next stage."""
    queries: list[str]                    # queries actually sent to Serper, in order
    candidates: list[SearchResult]        # chosen URLs, best first (at most MAX_CANDIDATES)
    all_results: list[SearchResult]       # every result seen, including skipped domains (for recall scoring)
    notes: str = ""                       # the agent's one-line reasoning
    stopped_reason: str = "final"         # "final" | "max_steps" | "budget"
    used_fallback: bool = False           # True if the agent's selection couldn't be parsed and we used Google rank order
    trace: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
