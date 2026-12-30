import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from casegate.judge import FakeJudge
from examples.toy_agent import agent
from scripts import effort_ab as ab
from scripts.effort_ab import Tally, decide, newcombe, permutation_p


@pytest.fixture(autouse=True)
def _restore_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("MODEL", "EFFORT", "MAX_TOKENS", "_client"):
        monkeypatch.setattr(agent, name, getattr(agent, name))
    monkeypatch.setattr(ab.prices, "PRICES", dict(ab.prices.PRICES))


class FakeClient:
    """Answers "OK" to every request and keeps the requests."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self._create)

    async def _create(self, **kw: Any) -> Any:
        self.requests.append(kw)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="OK")],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=1000, output_tokens=100),
        )


def _run(monkeypatch: pytest.MonkeyPatch, out: Path, *flags: str) -> tuple[int, FakeClient]:
    client = FakeClient()
    monkeypatch.setattr(agent, "_client", client)
    monkeypatch.setattr(ab, "build_judge", lambda cfg: FakeJudge())
    return ab.main(["--out", str(out), *flags]), client


def test_newcombe_matches_published_example() -> None:
    # Newcombe 1998, method 10, example (a): 56/70 vs 48/80 gives 0.0524 to 0.3339.
    low, high = newcombe(Tally(56, 70), Tally(48, 80))
    assert (low, high) == (pytest.approx(0.0524, abs=1e-4), pytest.approx(0.3339, abs=1e-4))


def test_interval_stays_open_at_the_ceiling() -> None:
    low, high = newcombe(Tally(300, 300), Tally(300, 300))
    assert low < 0 < high


@pytest.mark.parametrize(
    ("medium", "high", "verdict"),
    [
        (Tally(297, 300), Tally(270, 300), "MEDIUM BETTER"),
        (Tally(270, 300), Tally(297, 300), "HIGH BETTER"),
        (Tally(300, 300), Tally(300, 300), "NO WORSE"),
        (Tally(240, 300), Tally(245, 300), "INCONCLUSIVE"),
        (Tally(280, 290, 10), Tally(300, 300), "NO VERDICT"),
    ],
)
def test_decide(medium: Tally, high: Tally, verdict: str) -> None:
    assert decide(medium, high, 20) == verdict


def test_no_verdict_before_the_planned_runs() -> None:
    assert decide(Tally(285, 285), Tally(200, 285), 19) == "NO VERDICT"


def test_permutation_stays_inside_a_case() -> None:
    # The levels are identical in each case, so nothing is as extreme as less than zero.
    assert permutation_p([(Tally(5, 5), Tally(5, 5)), (Tally(0, 5), Tally(0, 5))], 200) == 1.0
    assert permutation_p([(Tally(20, 20), Tally(0, 20))], 2000) < 0.01


def test_pilot_sends_both_levels_and_hides_pass_rates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, client = _run(monkeypatch, tmp_path, "--repeats", "1", "--max-usd", "5")
    assert code == 0
    sent = [(r["model"], r["output_config"]["effort"], r["max_tokens"]) for r in client.requests]
    assert (
        sent
        == [("claude-opus-5-6", "medium", 16000)] * 15 + [("claude-opus-5-6", "high", 16000)] * 15
    )
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["verdict"] == "NO VERDICT"
    assert "difference" not in summary and "cases" not in summary
    assert summary["agent_cost_per_run_usd"]["high"] == pytest.approx(0.006)
    assert summary["estimated_full_cost_usd"] == pytest.approx(30 * 0.006 * 20)


def test_full_run_reuses_the_pilot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run(monkeypatch, tmp_path, "--repeats", "1", "--max-usd", "5")
    code, client = _run(monkeypatch, tmp_path, "--max-usd", "50")
    assert code == 0 and len(client.requests) == 19 * 30
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["verdict"] != "NO VERDICT" and len(summary["cases"]) == 15


def test_budget_stops_before_the_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, client = _run(monkeypatch, tmp_path, "--max-usd", "0.5")  # a pair costs $0.18
    assert code == 0 and len(client.requests) == 60
    assert json.loads((tmp_path / "summary.json").read_text())["spent_usd"] <= 0.5


def test_other_model_needs_a_new_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run(monkeypatch, tmp_path, "--repeats", "1", "--max-usd", "5")
    code, _ = _run(monkeypatch, tmp_path, "--max-usd", "5", "--model", "claude-opus-5-5")
    assert code == 2


def test_documented_command_without_a_key(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    cmd = [sys.executable, "-m", "scripts.effort_ab", "--out", str(tmp_path), "--max-usd", "5"]
    root = Path(__file__).parents[1]
    done = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 2
    assert "ANTHROPIC_API_KEY is not set" in done.stderr
