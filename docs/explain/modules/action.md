# action (`action.yml`, 172 lines)

**30 seconds:** The GitHub Action that any repo can use. It installs casegate with uv, runs the suite, gates the run against a baseline, uploads the run file, and posts or edits one sticky comment on the pull request. Its check is red when the gate exit code is not 0.

**2 minutes:** It is a composite action with 12 inputs and 3 outputs (`action.yml:9-72`). Step 1 sets up uv (`action.yml:77-78`). The Run step picks what to install: the action's own checkout, or the `casegate-source` requirement used verbatim (`action.yml:94`). It runs `casegate run` with `--no-project`, so uv does not sync the caller's own project first, and saves the exit code instead of failing (`action.yml:98-108`). The Gate step runs only when the run exit code is 0 and `gate` is true (`action.yml:112`); it turns the space-separated `must-pass-tag` into flags and writes the comment file (`action.yml:121-129`). The Upload step always runs, so a failed run still leaves its file (`action.yml:131-140`). The Comment step edits or posts the sticky comment (`action.yml:142-160`). The Result step decides the check: run exit code first, then gate exit code, and an empty code counts as 1 (`action.yml:162-172` `Result`).

## Key lines
| Lines | What happens | Why it is done this way |
|---|---|---|
| `action.yml:85-91` | inputs reach the script only through `env:` | no `${{ }}` inside a `run:` script, so an input value cannot inject shell code (SPEC §18.1) |
| `action.yml:94` | install from `GITHUB_ACTION_PATH` by default | the action runs the casegate of the same commit; a pinned PyPI version is opt-in |
| `action.yml:98-108` | `set +e`, save the exit code, `exit 0` | the upload and the comment must run even when `run` fails; the last step returns the real code |
| `action.yml:107` | `pass-rate` from `jq`, empty when null | an output is a string; a null pass rate must not print "null" |
| `action.yml:95-96` | a `casegate-source` with a newline fails the step | a newline would write a second, forged key into `GITHUB_OUTPUT` (SPEC §18.1, 2026-11-11) |
| `action.yml:122` | `MP=()` loop over `$MUST_PASS`, inside `set -f` | an empty input passes no flag, so the run file's tags apply; `set -f` stops a `*` or `?` in a tag from expanding to file names |
| `action.yml:151-153` | find the comment by bot login and marker | a user can paste the marker; only the bot's own comment is edited |
| `action.yml:155-160` | a failed PATCH or POST prints a notice | a fork PR token cannot comment; the job summary still has the table |
| `action.yml:170-171` | `${RUN_EXIT:-1}`, `${GATE_EXIT:-1}` | `exit` with an empty value exits 0 in bash (FACTS.md §7), so empty must mean failure |
| `action.yml:99-103` | with `run-file`, copy that run instead of running the suite | a second job can gate the run on a machine the agent never touched (ADR 0010) |
| `action.yml:79-81` | no uv cache restore when `run-file` is set | the job that ran the agent can write to that cache |

## Trade-off
A composite action is plain YAML and bash: no build step and no JavaScript bundle to audit. A JavaScript action would give typed inputs and a native API client, at the cost of a `dist/` bundle that must be rebuilt and committed. The comment uses `gh api` from the runner image, not a marketplace comment action, so there is one less third-party pin.

## Failure modes
The action was checked with actionlint and shellcheck, and the Run and Gate steps ran locally with `bash -eo pipefail` on `tests/fixtures/suite_fake` (M3 build notes; not a committed test). It has not run on GitHub yet: the M3 files are not pushed, so the sticky comment edit (OPEN-2, SPEC §20) is not observed. Hardening not done: a newline in `casegate-source` could add a step output, and `for t in $MUST_PASS` is unquoted, so a tag `*` expands to file names. Both inputs come from the workflow author, not from PR content.

## What I would change
Write the outputs with the heredoc form of `$GITHUB_OUTPUT` and quote the tag loop. Cost: a few lines, and the SPEC scripts change.

## 10-minute version
Outputs: `passed` is `true` only on gate exit 0, `false` otherwise, and empty when `gate` is false (`action.yml:63-72`). The artifact `casegate-run` holds `casegate-run.json` and `casegate-comment.md` at its root, and `overwrite: true` lets a re-run upload the same name again (`action.yml:131-140`). The baseline is an input: the action does not know where it came from; the workflow decides that (`modules/eval-gate.md`). The comment body comes from `gate --comment-out` (`src/casegate/gate.py:184-191` `write_comment`), which also appends it to the job summary.
