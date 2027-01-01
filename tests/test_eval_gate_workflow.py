"""The job that runs the agent must never hold a token that can write (ADR 0010)."""

from pathlib import Path
from typing import Any

import yaml

WORKFLOW = Path(__file__).parent.parent / ".github" / "workflows" / "eval-gate.yml"


def _workflow() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return data


def test_the_agent_job_can_only_read() -> None:
    wf = _workflow()
    assert wf["permissions"] == {"contents": "read"}
    assert "permissions" not in wf["jobs"]["run"]
    assert wf["jobs"]["run"]["steps"][-1]["with"]["gate"] is False


def test_the_gate_job_has_no_key_and_runs_no_agent() -> None:
    job = _workflow()["jobs"]["eval-gate"]
    assert "secrets." not in str(job)
    action_steps = [s for s in job["steps"] if s.get("uses") == "./"]
    assert action_steps and all(s["with"]["run-file"] for s in action_steps)


def test_a_failed_run_fails_the_gate_job() -> None:
    # GitHub counts a skipped job as a passed check, so the job must start and then fail.
    job = _workflow()["jobs"]["eval-gate"]
    assert "!cancelled()" in job["if"]
    assert job["steps"][0]["if"] == "needs.run.result != 'success'"
    assert "exit 1" in job["steps"][0]["run"]
