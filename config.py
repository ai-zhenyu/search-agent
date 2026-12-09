"""Central configuration: model choice, prices, and hard limits.

Everything you might want to tune lives here, so experiments only touch one file.
Run `python config.py` to check that your API keys are loaded (values are never printed).
"""

import os

from dotenv import load_dotenv

load_dotenv(override=True)  # .env wins over system environment variables

# --- LLM ---------------------------------------------------------------------
LLM_PROVIDER = "openai"          # OpenAI-compatible API; endpoint = OPENAI_BASE_URL in .env (heyroute.ai). Later: "ollama"
LLM_MODEL = "gpt-6.1-sol"        # must be a model the gateway actually serves (D9); switched from gpt-6.1-terra after its outage (D21)
LLM_REASONING_EFFORT = "low"     # none | low | medium | high ...
LLM_TIMEOUT_SECONDS = 60
LLM_MAX_RETRIES = 2

# USD per 1M tokens. OpenAI list prices (checked 2026-10-26), used as an ESTIMATE:
# heyroute's own per-token prices could not be read from its site, so check real spend on its dashboard.
PRICES_PER_M_TOKENS = {
    "gpt-6.1-terra": {"input": 1.00, "cached_input": 0.05,  "output": 5.00},
    "gpt-5.6-terra": {"input": 2.00, "cached_input": 0.20,  "output": 12.00},
    "gpt-6.1-sol":   {"input": 2.00, "cached_input": 0.10,  "output": 10.00},
    "gpt-6-luna":    {"input": 0.10, "cached_input": 0.01,  "output": 0.50},
}
SERPER_COST_PER_QUERY = 0.001    # ~$1 / 1k queries after free credits

# --- Hard limits (per run) ---------------------------------------------------
MAX_ROUNDS = 2                   # search rounds; 1 = no critic (stage 6 behaviour)
MAX_QUERIES_PER_ROUND = 3
RESULTS_PER_QUERY = 8
MAX_PAGES_FETCHED = 5            # per round
MAX_PAGES_FOR_ANSWER = 8         # pages from all rounds combined that the answer agent reads
MAX_CHARS_PER_PAGE = 6000
MAX_TOKENS_PER_RUN = 50_000      # raised from 30k for 2 rounds (D24)
MAX_OUTPUT_TOKENS_PER_CALL = 2000
MAX_AGENT_STEPS = 6
MAX_CANDIDATES = 8               # URLs the search agent may hand on (more than MAX_PAGES_FETCHED, to cover fetch failures)

# Pages that rarely give usable text (video, social, login walls). Hidden from the search agent; still kept in the logs.
SKIP_DOMAINS = (
    "youtube.com", "youtu.be", "facebook.com", "instagram.com", "tiktok.com",
    "x.com", "twitter.com", "linkedin.com", "pinterest.com",
    "quora.com", "reddit.com",   # always failed in stage 4 (login wall / JavaScript-only)
)
FETCH_TIMEOUT_SECONDS = 15

# --- Evaluation --------------------------------------------------------------
EVAL_PARALLEL = 3                # questions run at the same time (the gateway is slow, not busy)

# --- Paths -------------------------------------------------------------------
RUNS_DIR = "runs"


def get_key(name: str) -> str:
    """Return an API key from the environment, or fail with a clear message."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is missing. Add it to your .env file (see .env.example).")
    return value


if __name__ == "__main__":
    for key in ("OPENAI_API_KEY", "SERPER_API_KEY"):
        print(f"{key}: {'found' if os.getenv(key) else 'MISSING'}")
    print(f"Model: {LLM_MODEL} (reasoning effort: {LLM_REASONING_EFFORT})")
