"""Per-run budget: counts tokens, searches, and fetches, and enforces the hard limits in config.py."""

from dataclasses import dataclass, field

import config


class BudgetExceeded(Exception):
    """Raised when a run hits one of the hard limits."""


def price_for(model: str) -> dict | None:
    """Prices for `model`, also matching dated snapshots like 'gpt-6-luna-2026-05-18'."""
    matches = [name for name in config.PRICES_PER_M_TOKENS if model.startswith(name)]
    return config.PRICES_PER_M_TOKENS[max(matches, key=len)] if matches else None


@dataclass
class Budget:
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    llm_calls: int = 0
    unpriced_llm_calls: int = 0      # calls whose model has no entry in config.PRICES_PER_M_TOKENS
    llm_cost: float = 0.0
    models_used: set = field(default_factory=set)   # models that ACTUALLY answered
    searches: int = 0
    pages_fetched: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def check_tokens(self) -> None:
        if self.total_tokens >= config.MAX_TOKENS_PER_RUN:
            raise BudgetExceeded(f"token limit reached ({self.total_tokens} >= {config.MAX_TOKENS_PER_RUN})")

    def add_llm_usage(self, model: str, input_tokens: int, cached_input_tokens: int, output_tokens: int) -> None:
        self.llm_calls += 1
        self.models_used.add(model)
        self.input_tokens += input_tokens
        self.cached_input_tokens += cached_input_tokens
        self.output_tokens += output_tokens

        prices = price_for(model)
        if prices is None:
            self.unpriced_llm_calls += 1
            return
        self.llm_cost += (
            (input_tokens - cached_input_tokens) * prices["input"]
            + cached_input_tokens * prices["cached_input"]
            + output_tokens * prices["output"]
        ) / 1_000_000

    def add_search(self) -> None:
        self.searches += 1

    def add_fetch(self) -> None:
        limit = config.MAX_PAGES_FETCHED * config.MAX_ROUNDS
        if self.pages_fetched >= limit:
            raise BudgetExceeded(f"page limit reached ({limit})")
        self.pages_fetched += 1

    def cost_usd(self) -> float:
        """Approximate cost of the run so far (LLM tokens + Serper queries)."""
        return self.llm_cost + self.searches * config.SERPER_COST_PER_QUERY

    def summary(self) -> str:
        unpriced = f", {self.unpriced_llm_calls} calls with UNKNOWN price" if self.unpriced_llm_calls else ""
        return (
            f"~${self.cost_usd():.5f} "
            f"({self.input_tokens:,} in / {self.output_tokens:,} out tokens, "
            f"{self.llm_calls} LLM calls, {self.searches} searches, {self.pages_fetched} pages"
            f"{unpriced}; models: {', '.join(sorted(self.models_used)) or '-'})"
        )

    def to_dict(self) -> dict:
        return {
            "models_used": sorted(self.models_used),
            "input_tokens": self.input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "output_tokens": self.output_tokens,
            "llm_calls": self.llm_calls,
            "unpriced_llm_calls": self.unpriced_llm_calls,
            "searches": self.searches,
            "pages_fetched": self.pages_fetched,
            "cost_usd": round(self.cost_usd(), 6),
        }
