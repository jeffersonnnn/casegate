# redact (`src/casegate/redact.py`, 82 lines)

**30 seconds:** casegate saves agent output and error text, and the Action publishes both. This module finds live key values in that text and replaces them with `[redacted:NAME]` before anything is cached, scored or saved.

**2 minutes:** `Redactor.from_env` at `src/casegate/redact.py:46-53` `from_env` picks the secrets: variables named like one, the judge key, and variables used in an auth header of the target. `text` at `src/casegate/redact.py:55-67` `text` replaces each value and records the name in `found`. `value` at `src/casegate/redact.py:69-77` `value` walks nested tool results and state. `output` at `src/casegate/redact.py:79-82` `output` returns the same object when nothing was found, so a clean run does not change. The runner turns a hit into an error (`src/casegate/runner.py:47` `_leak_error`).

## Key lines
| Lines | What happens | Why it is done this way |
|---|---|---|
| `src/casegate/redact.py:18` | values under 8 characters are ignored | replacing `dev` or `true` would damage real answers |
| `src/casegate/redact.py:39` | whitespace around the value is stripped | an HTTP library escapes a stray line break when it quotes the header |
| `src/casegate/redact.py:61-66` | the start of a key counts only at the end of the text | messages are cut to 200 characters; every HS256 JWT starts alike |

## Trade-off
Redacting only at the final write is one call, but by then the cache, the judge provider and the scorers have the key. Redacting in the runner costs one more step per repeat.

## Failure modes
`tests/test_redact.py:64` `test_leaked_output_is_an_error_and_never_saved` covers a leak in text, tool results and state. `tests/test_redact.py:103` `test_key_in_a_target_error_is_redacted` covers the line break. An encoded key is not found (`docs/adr/0009-redact-keys-from-run-data.md`).

## What I would change
Run a Python target in a child process that gets only the variables its suite names, so the agent cannot read the judge key at all.
