"""Key redaction: no secret value may reach the run, the cache, the judge or a scorer."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from casegate.cache import Cache
from casegate.judge import FakeJudge
from casegate.models import Case, JudgeConfig, Output, Run, ScorerConfig, Suite, TargetConfig
from casegate.models import ToolCall as Call
from casegate.redact import MIN_LENGTH, Redactor
from casegate.runner import run_suite

KEY = "sk-canary-0123456789abcdefghijKLMNOP"


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)


def make_suite(**target: Any) -> Suite:
    cfg = {"type": "python", "path": "m:f", "version": "v@1", "model": "none"} | target
    return Suite(
        name="s",
        target=TargetConfig(**cfg),
        retries={"attempts": 1, "backoff_s": [0]},  # type: ignore[arg-type]
        root=".",
    )


def make_case(*types: str, **expected: Any) -> Case:
    scorers = [
        ScorerConfig(type=t, **({"rubric": "r"} if t == "llm_judge" else {}))  # type: ignore[arg-type]
        for t in types
    ]
    return Case(id="c-1", input={"q": 1}, expected=expected, scorers=scorers, source_file="c.yaml")


class OneTarget:
    def __init__(self, step: Output | Exception) -> None:
        self.step = step
        self.calls = 0

    async def run(self, case_input: dict[str, Any], *, case_id: str = "") -> Output:
        self.calls += 1
        if isinstance(self.step, Exception):
            raise self.step
        return self.step

    async def aclose(self) -> None:
        return None


async def run_one(
    step: Output | Exception, case: Case, cache: Cache | None = None, judge: Any = None
) -> Run:
    return await run_suite(make_suite(), [case], cache=cache, judge=judge, target=OneTarget(step))


async def test_leaked_output_is_an_error_and_never_saved(tmp_path: Path) -> None:
    leaky = Output(
        text=f"key {KEY}",
        tool_calls=[Call(name="env", args={KEY: 1}, result={"env": [KEY]})],
        state={"k": {"v": KEY}},
    )
    judge = FakeJudge()
    # not_contains would pass on the redacted text, so the leak must not reach a scorer.
    case = make_case("not_contains", "llm_judge", answer_not_contains=["sk-canary"])
    run = await run_one(leaky, case, Cache(tmp_path), judge)
    rep = run.cases[0].repeats[0]
    assert rep.status == "error"
    assert rep.error == "SecretLeak: target output held the value of ANTHROPIC_API_KEY"
    assert rep.output is not None and rep.output.text == "key [redacted:ANTHROPIC_API_KEY]"
    assert KEY not in run.model_dump_json()
    assert judge.calls == 0
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


async def test_clean_output_is_unchanged_and_cached(tmp_path: Path) -> None:
    clean = Output(text="Set ANTHROPIC_API_KEY to your sk-ant- key.", latency_ms=5)
    run = await run_one(clean, make_case("contains", answer_contains=["key"]), Cache(tmp_path))
    rep = run.cases[0].repeats[0]
    assert (rep.status, rep.output) == ("pass", clean)
    assert len(list(tmp_path.rglob("*.json"))) == 1


async def test_old_cache_entry_with_a_key_is_a_miss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = make_case("contains", answer_contains=["OK"])
    monkeypatch.delenv("ANTHROPIC_API_KEY")  # not known as a secret yet, so it is cached
    await run_one(Output(text=f"OK {KEY}"), case, Cache(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    run = await run_one(Output(text="OK"), case, Cache(tmp_path))
    assert run.cases[0].repeats[0].cached is False
    assert all(KEY not in p.read_text() for p in tmp_path.rglob("*.json"))


async def test_key_in_a_target_error_is_redacted() -> None:
    # h11 quotes the whole header when a key was saved with a line break.
    exc = httpx.LocalProtocolError(f"Illegal header value b'Bearer {KEY}\\n'")
    run = await run_one(exc, make_case("exact", answer="x"))
    assert run.cases[0].repeats[0].error == (
        "LocalProtocolError: Illegal header value b'Bearer [redacted:ANTHROPIC_API_KEY]\\n'"
    )


async def test_key_in_a_judge_error_is_redacted() -> None:
    def fail(system: str, prompt: str, schema: Any) -> Any:
        raise RuntimeError(f"bad key {KEY}")

    run = await run_one(Output(text="OK"), make_case("llm_judge"), judge=FakeJudge(script=fail))
    rep = run.cases[0].repeats[0]
    assert rep.error == "scorer llm_judge: RuntimeError: bad key [redacted:ANTHROPIC_API_KEY]"


def test_from_env_picks_secret_names_and_suite_references(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("STRIPE_API_KEY", "GH_TOKEN", "DB_PASSWORD", "LLM_CRED", "SVC", "DEPLOY_ENV"):
        monkeypatch.setenv(name, f"value-of-{name}")
    monkeypatch.setenv("MONKEY", "value-of-monkey")
    suite = make_suite(
        type="http",
        path=None,
        url="http://x",
        headers={"Authorization": "Bearer ${SVC}", "X-Env": "${DEPLOY_ENV}"},
    )
    suite.judge = JudgeConfig(api_key_env="LLM_CRED")
    r = Redactor.from_env(suite)
    text = "value-of-{}"
    for name in ("STRIPE_API_KEY", "GH_TOKEN", "DB_PASSWORD", "LLM_CRED", "SVC"):
        assert r.text(text.format(name)) == f"[redacted:{name}]"
    # Not secrets: a plain config value, and a name that only ends in the letters KEY.
    assert r.text("value-of-DEPLOY_ENV value-of-monkey") == "value-of-DEPLOY_ENV value-of-monkey"


def test_short_values_are_not_secrets() -> None:
    r = Redactor({"A_KEY": "x" * (MIN_LENGTH - 1)})
    assert r.text("x" * 20) == "x" * 20


def test_longer_key_is_replaced_whole() -> None:
    r = Redactor({"A_KEY": "abcdefgh", "B_KEY": "abcdefgh-more"})
    assert r.text("abcdefgh-more abcdefgh") == "[redacted:B_KEY] [redacted:A_KEY]"


@pytest.mark.parametrize("end", ["", ")"])
def test_key_cut_off_at_the_end_is_redacted(end: str) -> None:
    r = Redactor({"K": KEY})
    assert r.text(f"HTTP 401: {KEY[:25]}{end}") == f"HTTP 401: [redacted:K]{end}"


def test_another_jwt_with_the_same_start_is_kept() -> None:
    head = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    r = Redactor({"K": head + "secret-payload"})
    assert r.text(head + "other-payload") == head + "other-payload"
    assert r.found == set()


def test_redacted_output_round_trips_as_json() -> None:
    out = Redactor({"K": KEY}).output(Output(text="t", state={"a": [1, None, {"b": KEY}]}))
    assert json.loads(out.model_dump_json())["state"] == {"a": [1, None, {"b": "[redacted:K]"}]}
