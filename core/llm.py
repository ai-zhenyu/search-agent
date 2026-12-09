"""The ONLY place that talks to an LLM.

Every agent calls `call_llm()`. To switch to a local Ollama model later, only this file
(and config.py) need to change. We use the Chat Completions format because Ollama
also serves an OpenAI-compatible Chat Completions endpoint.
"""

import warnings
from dataclasses import dataclass, field

from openai import OpenAI

import config
from core.budget import Budget

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        # The SDK's default timeout is 10 minutes; fail fast instead and let it retry.
        _client = OpenAI(
            api_key=config.get_key("OPENAI_API_KEY"),
            timeout=config.LLM_TIMEOUT_SECONDS,
            max_retries=config.LLM_MAX_RETRIES,
        )
    return _client


@dataclass
class LLMResponse:
    content: str | None                              # the model's text (None if it only called tools)
    tool_calls: list = field(default_factory=list)   # tool calls the model asked us to run
    message: dict = field(default_factory=dict)      # assistant message to append to the history


def call_llm(
    messages: list[dict],
    budget: Budget,
    tools: list[dict] | None = None,
    tool_choice: str | None = None,
    json_mode: bool = False,
) -> LLMResponse:
    """Send a conversation to the LLM, record token usage in `budget`, and return the reply.

    tool_choice: None/"auto" lets the model decide; "required" forces it to call a tool.
    json_mode:   the server guarantees the reply is one valid JSON object (the prompt must still
                 describe the fields and mention JSON).
    """
    budget.check_tokens()

    kwargs = {
        "model": config.LLM_MODEL,
        "messages": messages,
        "max_completion_tokens": config.MAX_OUTPUT_TOKENS_PER_CALL,
    }
    if config.LLM_REASONING_EFFORT:
        kwargs["reasoning_effort"] = config.LLM_REASONING_EFFORT
    if tools:
        kwargs["tools"] = tools
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    response = _get_client().chat.completions.create(**kwargs)

    # Some gateways silently substitute another model; record and price the one that ACTUALLY answered.
    if not response.model.startswith(config.LLM_MODEL):
        warnings.warn(f"requested model '{config.LLM_MODEL}' but '{response.model}' answered", stacklevel=2)

    usage = response.usage
    details = usage.prompt_tokens_details
    cached = (details.cached_tokens or 0) if details else 0
    budget.add_llm_usage(response.model, usage.prompt_tokens, cached, usage.completion_tokens)

    msg = response.choices[0].message
    return LLMResponse(
        content=msg.content,
        tool_calls=msg.tool_calls or [],
        message=msg.model_dump(exclude_none=True),
    )


if __name__ == "__main__":
    # Stage 1 demo: one real call, then print the reply and the cost.
    b = Budget()
    reply = call_llm(
        [
            {"role": "system", "content": "You are a concise assistant."},
            {"role": "user", "content": "In one sentence: what is an AI agent?"},
        ],
        budget=b,
    )
    print("Reply:", reply.content)
    print("Cost: ", b.summary())
