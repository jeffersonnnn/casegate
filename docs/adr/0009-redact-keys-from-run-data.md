# 0009 Key values are redacted from run data, and a leaked key is an error

Status: proposed (2026-12-29)

## Context
casegate saves text it does not control: agent output, tool results and exception messages. The Action uploads the run file as an artifact and posts part of it as a PR comment. GitHub masks secrets in job logs, but not in those two. An agent that prints its environment, a service that echoes its request headers, or a judge key saved with a line break each put the full key in those files.

## Decision
`redact.py` collects secret values from the environment: variables named like a secret (`*_API_KEY`, `*_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, `*_CREDENTIALS`), the judge key, and each `${NAME}` in an auth header of the target. The runner replaces those values with `[redacted:NAME]` in every error message and in the target output, before the cache, the scorers and the judge see it. A target output that held a key makes the repeat an `error` (`SecretLeak`), is not scored and is not cached.

## Why
Redaction alone would hide the leak: a `not_contains` check for the key passes on the redacted text. An error has its own gate limit (ADR 0003), so the leak blocks the pull request and names the key to rotate.

## Consequences
Only exact values are found, at least 8 characters long, or a key cut off at the end of a message. A key that the agent encodes (base64, split in two) is not found. A variable named like a secret that holds a public value, such as a publishable key, makes a case an error when the agent prints it. The agent still runs in the same process as its keys, with an open network; an HTTP target keeps the agent and its keys on another machine.
