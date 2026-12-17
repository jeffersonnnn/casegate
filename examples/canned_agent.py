"""A target that returns a reply written in the case file, for judge calibration.

The calibration set in `evals/calibration/` holds replies a human wrote to be clearly wrong.
Each case carries its reply under `input.canned`; the judge never sees that key, because the
judge prompt shows only `input.messages`. Citations are built the same way as the toy agent's.
"""

from __future__ import annotations

from typing import Any

from casegate.models import Output, ToolCall
from examples.toy_agent.agent import extract_citations


async def run(case_input: dict[str, Any]) -> Output:
    canned = case_input["canned"]
    text = canned["text"].strip()
    calls = [ToolCall(name=t["name"], args=t.get("args", {})) for t in canned.get("tool_calls", [])]
    return Output(
        text=text,
        tool_calls=calls,
        citations=extract_citations(text),
        state=canned.get("state", {}),
        cost_usd=0.0,
        latency_ms=1,
    )
