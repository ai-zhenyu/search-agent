"""The hand-written agent loop: LLM + tools, repeated until the model gives a final answer.

    1. Send the conversation (plus the tool descriptions) to the LLM.
    2. If the reply asks for tool calls: run each tool, append its result to the conversation, go to 1.
    3. If the reply is plain text: that is the final answer. Stop.
    4. Safety: after max_steps, force a final answer by calling the LLM once more with tools disabled.
"""

import json
from dataclasses import dataclass, field
from typing import Callable

import config
from core.budget import Budget, BudgetExceeded
from core.llm import call_llm


@dataclass
class Tool:
    """A Python function the model is allowed to call."""
    name: str
    description: str                 # the model reads this to decide when to use the tool
    parameters: dict                 # JSON Schema of the arguments
    func: Callable[..., str]         # returns text that is sent back to the model

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


@dataclass
class AgentResult:
    final_text: str | None
    stopped_reason: str              # "final" | "max_steps" | "budget"
    steps: int
    trace: list[dict] = field(default_factory=list)   # one entry per tool call: {step, tool, args, result_preview}


def run_agent(
    system_prompt: str,
    user_message: str,
    tools: list[Tool],
    budget: Budget,
    max_steps: int = config.MAX_AGENT_STEPS,
    require_tool_first: bool = False,
) -> AgentResult:
    """require_tool_first: force a tool call on step 1 (e.g. the search agent must search at least once)."""
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]
    tools_by_name = {t.name: t for t in tools}
    tool_schemas = [t.schema() for t in tools]
    trace: list[dict] = []
    step = 0

    try:
        for step in range(1, max_steps + 1):
            choice = "required" if require_tool_first and step == 1 else None
            reply = call_llm(messages, budget, tools=tool_schemas, tool_choice=choice)
            messages.append(reply.message)

            if not reply.tool_calls:
                return AgentResult(reply.content, "final", step, trace)

            for call in reply.tool_calls:
                result = _run_tool(tools_by_name, call.function.name, call.function.arguments)
                trace.append({
                    "step": step,
                    "tool": call.function.name,
                    "args": call.function.arguments,
                    "result_preview": result[:200],
                })
                # Every tool call must get a matching "tool" message, linked by its id.
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

        # Out of steps: ask for a final answer with tools switched off.
        messages.append({"role": "user", "content": "Step limit reached. Give your final answer now."})
        reply = call_llm(messages, budget)
        return AgentResult(reply.content, "max_steps", max_steps, trace)

    except BudgetExceeded as e:
        trace.append({"step": step, "tool": None, "args": None, "result_preview": f"BUDGET: {e}"})
        return AgentResult(None, "budget", step, trace)


def _run_tool(tools_by_name: dict[str, Tool], name: str, raw_args: str) -> str:
    """Run one tool call. Errors are returned to the model as text so it can recover."""
    tool = tools_by_name.get(name)
    if tool is None:
        return f"ERROR: unknown tool '{name}'"
    try:
        args = json.loads(raw_args or "{}")
        return tool.func(**args)
    except BudgetExceeded:
        raise
    except Exception as e:
        return f"ERROR: {type(e).__name__}: {e}"
