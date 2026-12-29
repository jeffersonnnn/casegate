"""Test one claim: does medium effort beat high effort on the example suite?

Runs the 15 cases of `evals/` on one model at two effort levels, in alternating blocks (one
block = every case once at one level), and compares the pass rates. The decision rule below is
fixed before any run, so the numbers cannot pick the verdict. It makes real, paid API calls.

    # From the repo root, with ANTHROPIC_API_KEY set.
    # 1. Pilot: one block per level. Prints cost and errors only, never pass rates.
    uv run python -m scripts.effort_ab --out ../effort-run --repeats 1 --max-usd 5
    # 2. Full test: 20 blocks per level. Finished blocks, the pilot too, are reused.
    uv run python -m scripts.effort_ab --out ../effort-run --max-usd <pilot estimate + margin>

Decision rule, on d = pass rate at medium minus pass rate at high, with a 95% interval:
  MEDIUM BETTER  the whole interval is above 0
  HIGH BETTER    the whole interval is below 0
  NO WORSE       it holds 0 and stays above -5 points: medium matches high, "better" is not shown
  INCONCLUSIVE   anything else
  NO VERDICT     fewer than 20 blocks per level, or more than 2% of either level's runs errored

The result is about these 15 support cases. It says nothing about coding tasks.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path

from casegate import prices
from casegate.errors import SuiteError
from casegate.judge import JudgeClient, build_judge
from casegate.loader import load_suite
from casegate.models import Case, Run, Suite
from casegate.runner import run_suite
from casegate.targets.python import PythonTarget
from examples.toy_agent import agent

ARMS = ("medium", "high")
PLANNED_REPEATS = 20
MARGIN = 0.05
MAX_ERROR_RATE = 0.02
Z95 = 1.959964
# Thinking counts toward max_tokens. The agent's own 4000 could cut off only the high arm.
MAX_TOKENS = 16_000
TIMEOUT_S = 600.0
# Not in the built-in table yet. https://platform.claude.com/docs/en/about-claude/pricing,
# read 2026-12-29. CASEGATE_PRICES still wins.
EXTRA_PRICES = {"claude-opus-5-6": (4.00, 20.00)}


@dataclass(frozen=True)
class Tally:
    passed: int
    scored: int
    errors: int = 0

    @property
    def rate(self) -> float:
        return self.passed / self.scored if self.scored else math.nan

    @property
    def error_rate(self) -> float:
        total = self.scored + self.errors
        return self.errors / total if total else 0.0


def wilson(passed: int, n: int) -> tuple[float, float]:
    p, z2 = passed / n, Z95**2
    mid = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z95 / (1 + z2 / n) * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    return max(0.0, mid - half), min(1.0, mid + half)


def newcombe(a: Tally, b: Tally) -> tuple[float, float]:
    """95% interval for a.rate - b.rate. Unlike a bootstrap it stays open at 100% vs 100%."""
    (la, ua), (lb, ub) = wilson(a.passed, a.scored), wilson(b.passed, b.scored)
    d = a.rate - b.rate
    low = d - math.sqrt((a.rate - la) ** 2 + (ub - b.rate) ** 2)
    high = d + math.sqrt((ua - a.rate) ** 2 + (b.rate - lb) ** 2)
    return low, high


def permutation_p(pairs: list[tuple[Tally, Tally]], draws: int = 20_000, seed: int = 0) -> float:
    """Two-sided p-value: shuffle the level labels inside each case, never across cases."""
    rng = random.Random(seed)

    def stat(passes: list[int]) -> float:
        return abs(
            sum(
                x / a.scored - (a.passed + b.passed - x) / b.scored
                for x, (a, b) in zip(passes, pairs, strict=True)
            )
        )

    observed = stat([a.passed for a, _ in pairs])
    pools = [
        [1] * (a.passed + b.passed) + [0] * (a.scored + b.scored - a.passed - b.passed)
        for a, b in pairs
    ]
    hits = 0
    for _ in range(draws):
        sample = [
            sum(rng.sample(pool, a.scored)) for pool, (a, _) in zip(pools, pairs, strict=True)
        ]
        hits += stat(sample) >= observed - 1e-12
    return (hits + 1) / (draws + 1)


def decide(medium: Tally, high: Tally, repeats: int) -> str:
    if repeats < PLANNED_REPEATS or not medium.scored or not high.scored:
        return "NO VERDICT"
    if max(medium.error_rate, high.error_rate) > MAX_ERROR_RATE:
        return "NO VERDICT"
    low, up = newcombe(medium, high)
    if low > 0:
        return "MEDIUM BETTER"
    if up < 0:
        return "HIGH BETTER"
    return "NO WORSE" if low >= -MARGIN else "INCONCLUSIVE"


def tally_cases(blocks: list[Run]) -> dict[str, Tally]:
    out: dict[str, Tally] = {}
    for run in blocks:
        for case in run.cases:
            t = out.get(case.id, Tally(0, 0))
            for r in case.repeats:
                t = Tally(
                    t.passed + (r.status == "pass"),
                    t.scored + (r.status != "error"),
                    t.errors + (r.status == "error"),
                )
            out[case.id] = t
    return out


def total(tallies: dict[str, Tally]) -> Tally:
    ts = tallies.values()
    return Tally(sum(t.passed for t in ts), sum(t.scored for t in ts), sum(t.errors for t in ts))


def block_cost(run: Run) -> float:
    if run.summary.cost_usd is None and run.summary.n_error_repeats == 0:
        raise SuiteError(
            f"no price for {run.target_model} or {run.judge_model}: set CASEGATE_PRICES"
        )
    # An errored run reports no usage, so it is billed but not counted here.
    return sum(r.cost_usd or 0.0 for c in run.cases for r in c.repeats)


def agent_cost(blocks: list[Run]) -> float:
    outs = [r.output for b in blocks for c in b.cases for r in c.repeats if r.output]
    return sum(o.cost_usd or 0.0 for o in outs) / len(outs) if outs else math.nan


async def run_block(
    suite: Suite, cases: list[Case], judge: JudgeClient, model: str, effort: str
) -> Run:
    """Every case once at one level. The agent reads its settings from module constants."""
    agent.MODEL, agent.EFFORT, agent.MAX_TOKENS = model, effort, MAX_TOKENS
    target = suite.target.model_copy(
        update={"version": f"{suite.target.version}+{model}+{effort}", "model": model}
    )
    return await run_suite(
        suite.model_copy(update={"target": target}),
        cases,
        cache=None,  # the cache key has no effort in it, and each repeat must be a fresh sample
        judge=judge,
        target=PythonTarget(agent.run, TIMEOUT_S),
    )


async def collect(
    suite: Suite,
    cases: list[Case],
    judge: JudgeClient,
    *,
    model: str,
    repeats: int,
    max_usd: float,
    out: Path,
) -> tuple[dict[str, list[Run]], float]:
    """Run or reload blocks until `repeats` per level, or until the next pair could pass the cap."""
    blocks: dict[str, list[Run]] = {a: [] for a in ARMS}
    spent = dearest = 0.0
    for k in range(repeats):
        paths = {a: out / f"{a}-{k:02d}.json" for a in ARMS}
        todo = [a for a in ARMS if not paths[a].exists()]
        if todo and spent + len(todo) * dearest * 1.25 > max_usd:
            print(f"stopped after {k} blocks per level: next pair could pass ${max_usd:.2f}")
            break
        # The order alternates, so a slow or degraded hour does not land on one level.
        for arm in ARMS if k % 2 == 0 else ARMS[::-1]:
            if arm in todo:
                run = await run_block(suite, cases, judge, model, arm)
                if run.summary.n_scored_cases == 0:
                    first = next(r.error for c in run.cases for r in c.repeats)
                    raise SuiteError(f"every run of block {arm} {k} failed: {first}")
                paths[arm].write_text(run.model_dump_json(indent=1) + "\n", encoding="utf-8")
            else:
                run = Run.model_validate_json(paths[arm].read_text(encoding="utf-8"))
                version = f"{suite.target.version}+{model}+{arm}"
                if run.target_version != version or {c.id for c in run.cases} != {
                    c.id for c in cases
                }:
                    raise SuiteError(f"{paths[arm]} is from another test: use a new --out")
            cost = block_cost(run)
            spent, dearest = spent + cost, max(dearest, cost)
            blocks[arm].append(run)
            print(f"block {k + 1}/{repeats} {arm}: ${cost:.3f}, total ${spent:.2f}", flush=True)
    return blocks, spent


def report(blocks: dict[str, list[Run]], spent: float) -> dict[str, object]:
    repeats = len(blocks["medium"])
    per_case = {a: tally_cases(blocks[a]) for a in ARMS}
    med, high = total(per_case["medium"]), total(per_case["high"])
    result: dict[str, object] = {
        "model": blocks["medium"][0].target_model,
        "judge": blocks["medium"][0].judge_model,
        "blocks_per_level": repeats,
        "errors": {"medium": med.errors, "high": high.errors},
        "agent_cost_per_run_usd": {a: agent_cost(blocks[a]) for a in ARMS},
        "spent_usd": spent,
        "verdict": decide(med, high, repeats),
    }
    if repeats < PLANNED_REPEATS:  # pass rates stay hidden, so nobody stops on a lucky start
        result["estimated_full_cost_usd"] = spent / repeats * PLANNED_REPEATS
        return result
    ids = [
        i for i in per_case["medium"] if per_case["medium"][i].scored and per_case["high"][i].scored
    ]
    low, up = newcombe(med, high)
    result |= {
        "medium": f"{med.passed}/{med.scored}",
        "high": f"{high.passed}/{high.scored}",
        "difference": med.rate - high.rate,
        "interval_95": [low, up],
        "permutation_p": permutation_p([(per_case["medium"][i], per_case["high"][i]) for i in ids]),
        "too_easy": min(med.rate, high.rate) >= 0.98,
        "cases": {
            i: {a: f"{per_case[a][i].passed}/{per_case[a][i].scored}" for a in ARMS}
            for i in per_case["medium"]
        },
    }
    return result


async def _main(args: argparse.Namespace) -> int:
    for name, price in EXTRA_PRICES.items():
        prices.PRICES.setdefault(name, price)
    suite, cases = load_suite(args.suite)
    args.out.mkdir(parents=True, exist_ok=True)
    judge = build_judge(suite.judge)
    try:
        blocks, spent = await collect(
            suite,
            cases,
            judge,
            model=args.model,
            repeats=args.repeats,
            max_usd=args.max_usd,
            out=args.out,
        )
    finally:
        await judge.aclose()
    text = json.dumps(report(blocks, spent), indent=2)
    (args.out / "summary.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--suite", default="evals")
    parser.add_argument("--model", default="claude-opus-5-6")
    parser.add_argument("--repeats", type=int, default=PLANNED_REPEATS, help="blocks per level")
    parser.add_argument(
        "--max-usd",
        type=float,
        required=True,
        help="stop before a later pair of blocks could pass this",
    )
    parser.add_argument("--out", type=Path, required=True, help="directory for blocks and summary")
    args = parser.parse_args(argv)
    if args.repeats < 1 or args.max_usd <= 0:
        parser.error("--repeats and --max-usd must be above 0")
    try:
        return asyncio.run(_main(args))
    except SuiteError as err:
        print("\n".join(err.errors), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
