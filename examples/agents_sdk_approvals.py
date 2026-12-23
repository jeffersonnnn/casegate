"""A target that replays OpenAI Agents SDK issue 6475 with a scripted model, so it needs no API key.

https://github.com/openai/openai-agents-python/issues/6475: a parent agent calls a child through
`Agent.as_tool()`, and the child asks for approval on two tool calls. A person rejects the first
and resumes the run. On 0.26.2 the parent then lists the second call twice, and approving it
raises `UserError`, so the run can never finish. The first release with the fix is 0.27.0.

The SDK is not a dependency of casegate. Pick the version to test on the command line:
`uv run --with openai-agents==0.26.2 casegate run evals/agents_sdk_approvals --no-cache`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from importlib.metadata import version
from typing import Any

from agents import Agent, Model, ModelResponse, RunConfig, Runner, Usage, function_tool
from agents.exceptions import UserError
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from casegate.models import Output, ToolCall

MAX_RESUMES = 5  # a run that never finishes must end as a fail, not as a timeout


class ScriptedModel(Model):
    """Plays fixed turns in order: the bug is in the SDK's bookkeeping, not in a model's choice."""

    def __init__(self, turns: list[list[Any]]) -> None:
        self.turns = list(turns)

    async def get_response(self, *args: Any, **kwargs: Any) -> ModelResponse:
        return ModelResponse(output=self.turns.pop(0), usage=Usage(), response_id=None)

    def stream_response(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        raise NotImplementedError("this target does not stream")


def _call(name: str, arguments: str = "{}") -> ResponseFunctionToolCall:
    return ResponseFunctionToolCall(
        type="function_call", name=name, call_id=f"call-{name}", arguments=arguments
    )


def _say(text: str) -> ResponseOutputMessage:
    part = ResponseOutputText(type="output_text", text=text, annotations=[])
    return ResponseOutputMessage(
        type="message", id="msg", role="assistant", status="completed", content=[part]
    )


async def run(case_input: dict[str, Any]) -> Output:
    decisions: dict[str, str] = case_input["decisions"]
    executed: list[ToolCall] = []

    # The body runs only when the SDK really executes the call, so `executed` is ground truth.
    def make_tool(name: str) -> Any:
        async def body() -> str:
            executed.append(ToolCall(name=name))
            return f"{name} done"

        return function_tool(body, name_override=name, needs_approval=True)

    child = Agent(
        name="child",
        model=ScriptedModel([[_call(name) for name in decisions], [_say("child done")]]),
        tools=[make_tool(name) for name in decisions],
    )
    parent = Agent(
        name="parent",
        model=ScriptedModel([[_call("ask_child", '{"input": "go"}')], [_say("parent done")]]),
        tools=[child.as_tool(tool_name="ask_child", tool_description="Ask the child agent.")],
    )

    config = RunConfig(tracing_disabled=True)
    result = await Runner.run(parent, "go", run_config=config)
    pending = [[item.name for item in result.interruptions]]
    error = "none"
    # One decision per resume, as a person clicking through a list of approvals would do it.
    while result.interruptions and len(pending) <= MAX_RESUMES:
        state = result.to_state()
        item = result.interruptions[0]
        try:
            if decisions[item.name or ""] == "approve":
                state.approve(item)
            else:
                state.reject(item)
        except UserError as exc:  # the reported symptom; anything else stays a casegate error
            error = f"{type(exc).__name__}: {exc}"
            break
        result = await Runner.run(parent, state, run_config=config)
        pending.append([item.name for item in result.interruptions])

    return Output(
        text=str(result.final_output or ""),
        tool_calls=executed,
        state={
            "sdk_version": version("openai-agents"),
            "pending": pending,
            "finished": not result.interruptions,
            "error": error,
        },
    )
