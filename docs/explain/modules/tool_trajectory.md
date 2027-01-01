# scorers/tool_trajectory (`src/casegate/scorers/tool_trajectory.py`, 186 lines)

**30 seconds:** The `tool_trajectory` scorer: the agent must call the right tools, with the right arguments. An agent can give a good reply after it skipped a required lookup, or after it called a tool it must never call. This scorer compares the calls in one of three modes, and a forbidden call always scores 0.

**2 minutes:** `_resolve` at `src/casegate/scorers/tool_trajectory.py:41-56` `_resolve` takes `tools` and `forbidden` from the params, else from `expected.tools` and `expected.tools_forbidden`; at least one must exist. Each expected tool is a name or a `{name, args}` spec whose args are matchers (`src/casegate/scorers/tool_trajectory.py:26-29` `ToolSpec`). `score` at `src/casegate/scorers/tool_trajectory.py:127-186` `score` drops ignored tools from the comparison (`src/casegate/scorers/tool_trajectory.py:133-135`). In `exact` mode it counts the matching prefix (`src/casegate/scorers/tool_trajectory.py:141-151`). In `subsequence` mode it walks the actual calls once and moves a pointer on each match (`src/casegate/scorers/tool_trajectory.py:152-160`). In `set` mode `_pair` (`src/casegate/scorers/tool_trajectory.py:78-108` `_pair`) gives each expected spec its own matching call, for as many specs as possible (`src/casegate/scorers/tool_trajectory.py:161-173`). A forbidden call anywhere sets the value to 0 (`src/casegate/scorers/tool_trajectory.py:175-177`).

## Key lines
| Lines | What happens | Why it is done this way |
|---|---|---|
| `src/casegate/scorers/tool_trajectory.py:34` | the default mode is `subsequence` | the required order is checked and extra lookups are allowed, which fits most agents |
| `src/casegate/scorers/tool_trajectory.py:72-75` | a call matches by name and every listed arg | unlisted args are free; listed ones use matchers like `{lte: 39}` |
| `src/casegate/scorers/tool_trajectory.py:148` | exact mode: matched prefix over the longer list | an extra call at the end lowers the value |
| `src/casegate/scorers/tool_trajectory.py:175` | forbidden checks every call, ignored ones too | `ignore` cannot hide a forbidden call |
| `src/casegate/scorers/tool_trajectory.py:115-116` | `allow_extra: false` only in set mode | in the other modes the order rule already decides about extras |

## Trade-off
Edit distance between trajectories gives a smoother score, but its value is hard to explain and two very different mistakes can score the same. Three named modes with a "first unmatched" reason tell the author exactly what to fix.

## Failure modes
`tests/scorers/test_tool_trajectory.py:28` `test_subsequence_with_arg_matchers_passes`, `tests/scorers/test_tool_trajectory.py:69` `test_exact_mode`, `tests/scorers/test_tool_trajectory.py:79` `test_set_mode`, `tests/scorers/test_tool_trajectory.py:112` `test_empty_expected`, `tests/scorers/test_tool_trajectory.py:159` `test_forbidden_wins_over_ignore`, `tests/scorers/test_tool_trajectory.py:173` `test_load_errors`.

## What I would change
Name the call each spec was paired with in `details`, so a set mode fail is easier to read. Cost: a larger run file. Set mode was greedy until ADR 0011: a loose spec could use up the only call a stricter later spec fits. Greedy stays in subsequence mode, where it is safe: the earliest match always leaves the most calls for later specs.

## 10-minute version
`details` keep the expected names, the actual names, the matched count, the mode, the forbidden calls and the ignored count (`src/casegate/scorers/tool_trajectory.py:178-185`), so a report can show the trajectory. Reasons cut long lists after 8 names (`src/casegate/scorers/tool_trajectory.py:65-69` `_join`). With no expected tools, subsequence and set give 1.0 (`src/casegate/scorers/tool_trajectory.py:157`), so a case with only `forbidden` works.
