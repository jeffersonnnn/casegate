"""Join the cases of several run files into one run, so `casegate calibrate` can read them.

Calibration reads one run. The judge calibration set (`evals/calibration/`) is its own suite,
so its run is joined to the baseline run here. Only `cases` is combined: the summary stays the
first run's and is not recomputed, so use the output for `calibrate`, never for `gate`.

    uv run python scripts/merge_runs.py evals/baseline.json evals/calibration/fails-run.json \
        --out evals/calibration/combined-run.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from casegate.models import Run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", type=Path, help="run JSON files, first one kept as base")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    runs = [Run.model_validate_json(p.read_text(encoding="utf-8")) for p in args.runs]
    seen: dict[str, Path] = {}
    for path, run in zip(args.runs, runs, strict=True):
        for case in run.cases:
            if case.id in seen:
                print(f"case {case.id} is in {seen[case.id]} and {path}", file=sys.stderr)
                return 2
            seen[case.id] = path
    merged = runs[0].model_copy(
        update={
            "suite": "+".join(r.suite for r in runs),
            "cases": [c for r in runs for c in r.cases],
        }
    )
    args.out.write_text(merged.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {len(merged.cases)} cases from {len(runs)} runs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
