"""Data passed between agents. Each stage adds the dataclasses it needs."""

from dataclasses import asdict, dataclass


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
