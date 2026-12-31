# eval-gate (`.github/workflows/eval-gate.yml`, 123 lines)

**30 seconds:** The workflow that runs casegate on this repo. On a pull request it gates the PR against the baseline from the base branch and posts the sticky comment. On a push to `main` it only runs the suite and uploads the run, which becomes the next baseline.

**2 minutes:** It runs on pull requests (also on `labeled` and `unlabeled`), on pushes to `main`, and by hand, only when agent, eval, source or action files change (`.github/workflows/eval-gate.yml:3-20`). A new push to a PR cancels the old run; a push to `main` is never cancelled (`.github/workflows/eval-gate.yml:25-27`). It has two jobs (ADR 0010). The `run` job holds the API key and runs the agent, with a token that can only read (`.github/workflows/eval-gate.yml:22-23`, `.github/workflows/eval-gate.yml:30-74`). With no API key secret it writes a skip notice and every later step is skipped, so a fork PR is green and costs nothing (`.github/workflows/eval-gate.yml:38-44`). A change to `evals/baseline.json` without the label `baseline-update` fails before any spend (`.github/workflows/eval-gate.yml:54-66`). The `eval-gate` job runs only on a PR, on a fresh machine with no API key and the token that can write the comment (`.github/workflows/eval-gate.yml:76-84`). It fails when `run` failed (`.github/workflows/eval-gate.yml:86-91`), reads the baseline from the base branch (`.github/workflows/eval-gate.yml:100-105`), downloads the run (`.github/workflows/eval-gate.yml:107-112`) and gates it with the literal tolerance and must-pass tag (`.github/workflows/eval-gate.yml:114-123`).

## Key lines
| Lines | What happens | Why it is done this way |
|---|---|---|
| `.github/workflows/eval-gate.yml:5` | `labeled`, `unlabeled` triggers | adding `baseline-update` must start a new run; `gh run rerun` replays the old labels |
| `.github/workflows/eval-gate.yml:27` | cancel only PR runs | two quick pushes must not spend twice or post twice; a `main` run makes the baseline artifact |
| `.github/workflows/eval-gate.yml:38-44` | skip with a notice when there is no key | fork PRs get no secrets; a skip is honest, a red check would be noise |
| `.github/workflows/eval-gate.yml:52` | `persist-credentials: false` | the suite runs PR code with the API key; that code must not read the token in `.git/config` |
| `.github/workflows/eval-gate.yml:105` | `git show origin/$BASE_REF:evals/baseline.json` | a PR cannot lower its own bar (`docs/adr/0008-baseline-from-base-branch.md`) |
| `.github/workflows/eval-gate.yml:62-63` | save `git diff` output, then `grep -qx` | a pipe into `grep -q` can end in SIGPIPE under pipefail and make the check pass silently |
| `.github/workflows/eval-gate.yml:80` | the gate job runs on a PR even when `run` failed | on `main` there is nothing to compare with; a skipped job would count as a passed check |
| `.github/workflows/eval-gate.yml:82-84` | only this job can write to the PR | the agent never runs on this machine, so it cannot take that token |
| `.github/workflows/eval-gate.yml:120-123` | `max-drop: "0.08"`, `must-pass-tag: adversarial` as literals | a value read from PR files at run time would let the PR raise its own tolerance |

## Trade-off
The baseline is a committed file, updated by a labelled PR (BUILD.md runbook). The alternative, a baseline from the latest `main` run artifact, needs no commit but makes the bar invisible in review and depends on artifact retention. The committed file is reviewable and diffable.

## Failure modes
`max-drop` must equal `evals/tolerance.json` `max_drop` by hand; the re-measure runbook in BUILD.md updates both. Known limit: the run file comes from the machine the agent ran on, so a hostile agent can still forge its own result (ADR 0010). Known limit: a same-repo PR can edit this workflow or `action.yml` and so its own gate; CODEOWNERS and branch protection are out of scope (SPEC §18.3). The workflow has not run on GitHub yet: the M3 files are not pushed and the repo has no secret (M3 live notes). The demo PR (BLOCKED, then PASSED on the same comment) is a human step (BUILD.md "M3 demo PR").

## What I would change
Run the action and casegate from the base ref, not the PR head, so a PR cannot change the code that judges it. Cost: a second checkout and a `uses:` path into it; the PR's own `src/` changes then go untested by the gate.

## 10-minute version
The gate job reads the baseline from `$RUNNER_TEMP/baseline.json` (`.github/workflows/eval-gate.yml:119`). `HAS_LABEL` is read from the event of that run, not from the API, so a label added after the run started needs a new run (`.github/workflows/eval-gate.yml:60`). The three-dot diff `origin/$BASE_REF...HEAD` lists only the PR's own changes, not changes on the base branch since the fork point. Cost per PR run: about $0.27 at repeat 5 on a cold cache (BUILD.md cost model, an estimate from FACTS.md §4.5).
