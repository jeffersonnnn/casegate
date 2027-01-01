# 0010 The gate runs in its own job, away from the agent

Status: accepted (2027-01-01)

## Context
A Python target runs in the casegate process, so an agent with a shell or file tool can reach what that machine holds. `eval-gate.yml` ran the agent, the gate and the PR comment in one job. In a local test with fake secrets, an agent that followed a planted order got the token that writes the comment. It also passed a failing run by rewriting the baseline file before the gate read it.

## Decision
`eval-gate.yml` has two jobs. `run` holds the API key, runs the suite and has a token that can only read. `eval-gate` starts on a fresh machine with the token that can write to the PR, reads the baseline from the base branch, and gates the run file it downloads. The Action has a new input, `run-file`, that gates a saved run and does not run the suite.

## Why
Jobs do not share a machine, so this holds for any agent. Clearing variables inside one job does not: the agent runs as the same user and can find the files. The gate job does not restore the uv cache, because the agent's job can write to it. It fails when `run` fails, because GitHub counts a skipped job as a passed check.

## Consequences
The agent still reaches its own API key, the network and the expected answers in the case files, so give it a key of its own with a spend limit. The run file comes from the agent's machine, so a hostile agent can still forge its own result. An HTTP target on another machine closes that. A workflow that calls the Action once, as before, still works and still has the wider reach. A second job adds a machine start to each PR.
