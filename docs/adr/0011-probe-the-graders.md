# 0011 Probe the graders with near misses

Status: accepted (2027-01-01)

## Context
The unit tests check that each grader does what SPEC.md says. They do not check that what SPEC.md says is right. 34 probes, made up outputs with a known right score, were run against the six graders that need no judge. 24 scored correctly. The 10 wrong ones had five causes.

## Decision
Four causes are fixed:
- Curly quotes and no-break hyphens now equal the plain ones. Before, "can’t" did not match `can't`, so a correct reply failed and a banned phrase passed `not_contains`.
- An item that is only `.`, `!` or `?` is looked up with its punctuation. Before, it became empty, so `contains` always passed and `not_contains` always failed.
- `NaN` and `Infinity` are invalid JSON in `json_schema`. Python accepts them; other parsers do not.
- `set` mode in `tool_trajectory` pairs items and calls so that as many items as possible match. Before, a loose item could take the only call a strict item fits.

The fifth is kept as a known limit: `contains` is a plain substring match, so `$39` is found in `$390`. Grade amounts with `state_match` or the judge.

The probes live in `tests/scorers/test_probes.py`. The known limit is a strict expected failure there.

## Why
A word boundary rule would fix the fifth cause, but it would also stop `refund` from matching `refunded`, which existing suites can rely on.

## Consequences
A suite that passed or failed because of one of the four faults can change result. Rescoring the saved runs of the example suite changed no score. The judge graders are not covered: probing them needs paid calls.
