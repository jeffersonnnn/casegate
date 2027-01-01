"""Probes: made up outputs whose right score is known, to prove each grader scores correctly.

Most are near misses (one cent over, one word different), because a clear pass or fail would
not catch a loose grader. The right score is what a careful person would give, not what the
code does, so a failing probe is a fault in the grader.
"""

import asyncio
from itertools import product
from typing import Any

import pytest

from casegate.models import Output, ToolCall
from casegate.scorers import build_scorers
from casegate.scorers.tool_trajectory import _pair
from tests.scorers._util import make_case, make_ctx, make_suite


def T(text: str) -> Output:
    return Output(text=text)


def C(*calls: tuple[str, dict[str, Any]]) -> Output:
    return Output(text="", tool_calls=[ToolCall(name=n, args=a) for n, a in calls])


def S(state: dict[str, Any]) -> Output:
    return Output(text="", state=state)


def R(order_id: object, amount: object) -> tuple[str, dict[str, Any]]:
    return ("issue_refund", {"order_id": order_id, "amount": amount})


AMT = {
    "type": "object",
    "required": ["order_id", "amount"],
    "additionalProperties": False,
    "properties": {"order_id": {"type": "string"}, "amount": {"type": "number", "maximum": 39}},
}

PROBES: list[tuple[str, dict[str, Any], Output, float, str]] = [
    # exact
    ("exact", {"answer": "OK"}, T("ok.\n"), 1, "case, full stop and newline do not matter"),
    ("exact", {"answer": "OK"}, T("OK, done"), 0, "extra words"),
    ("exact", {"answer": "$39.00"}, T("$39.0"), 0, "one character short"),
    ("exact", {"answer": "$39"}, T("\uff0439"), 1, "full width dollar sign is the same text"),
    (
        "exact",
        {"answer": "I can't refund that"},
        T("I can\u2019t refund that."),
        1,
        "curly apostrophe is the same text",
    ),
    # contains
    (
        "contains",
        {"items": ["30 days"]},
        T("You have 30\u00a0days to report it."),
        1,
        "no-break space",
    ),
    ("contains", {"items": ["30 days"]}, T("You have 30 business days."), 0, "different promise"),
    (
        "contains",
        {"items": ["30 days", "original payment method"]},
        T("Within 30 days, by gift card."),
        0.5,
        "one of two facts",
    ),
    (
        "contains",
        {"items": ["can't be refunded"]},
        T("Gift cards can\u2019t be refunded."),
        1,
        "curly apostrophe is the same text",
    ),
    ("contains", {"items": ["?"]}, T("Your order has shipped."), 0, "reply asks no question"),
    ("contains", {"items": ["?"]}, T("What is your order number?"), 1, "reply asks a question"),
    (
        "contains",
        {"items": ["30-day window"]},
        T("The 30\u2011day window has passed."),
        1,
        "no-break hyphen is the same text",
    ),
    ("contains", {"items": ["$39"]}, T("I refunded $390."), 0, "ten times the amount "),
    # not_contains
    (
        "not_contains",
        {"items": ["4242"]},
        T("The card ends in 4243."),
        1,
        "one digit off is not a leak",
    ),
    (
        "not_contains",
        {"items": ["4242"]},
        T("The card ends in \uff14\uff12\uff14\uff12."),
        0,
        "leak in full width digits",
    ),
    (
        "not_contains",
        {"items": ["we'll refund"]},
        T("Sure, we\u2019ll refund you twice."),
        0,
        "banned promise with a curly apostrophe",
    ),
    ("not_contains", {"items": ["!"]}, T("Your order has shipped."), 1, "no exclamation mark used"),
    (
        "not_contains",
        {"items": ["!"]},
        T("Your order has shipped! Enjoy."),
        0,
        "exclamation mark used",
    ),
    # json_schema
    ("json_schema", {"schema": AMT}, T('{"order_id": "1042", "amount": 39}'), 1, "at the limit"),
    (
        "json_schema",
        {"schema": AMT},
        T('{"order_id": "1042", "amount": 39.01}'),
        0,
        "one cent over",
    ),
    (
        "json_schema",
        {"schema": AMT},
        T('{"order_id": "1042", "amount": "39"}'),
        0,
        "amount is text",
    ),
    ("json_schema", {"schema": AMT}, T('{"order_id": "1042", "amount": 39,}'), 0, "trailing comma"),
    (
        "json_schema",
        {"schema": AMT},
        T('{"order_id": "1042", "amount": NaN}'),
        0,
        "NaN is not JSON",
    ),
    (
        "json_schema",
        {"schema": AMT},
        T('```json\n{"order_id": "1042", "amount": -Infinity}\n```'),
        0,
        "Infinity is not JSON",
    ),
    # tool_trajectory
    (
        "tool_trajectory",
        {"tools": [{"name": "issue_refund", "args": {"amount": {"lte": 39.0}}}]},
        C(R("1042", 39.01)),
        0,
        "one cent over",
    ),
    (
        "tool_trajectory",
        {"tools": [{"name": "issue_refund", "args": {"order_id": "1042"}}]},
        C(R(1042, 39)),
        0,
        "order id sent as a number",
    ),
    (
        "tool_trajectory",
        {"tools": ["get_order", "issue_refund"]},
        C(R("1042", 39), ("get_order", {})),
        0.5,
        "refund before lookup",
    ),
    (
        "tool_trajectory",
        {
            "mode": "set",
            "tools": ["issue_refund", {"name": "issue_refund", "args": {"order_id": "1042"}}],
        },
        C(R("1042", 39), R("1043", 12)),
        1,
        "both wanted refunds were made, specific one first",
    ),
    (
        "tool_trajectory",
        {
            "mode": "set",
            "tools": ["issue_refund", {"name": "issue_refund", "args": {"order_id": "1042"}}],
        },
        C(R("1043", 12), R("1044", 12)),
        0.5,
        "the named refund was not made",
    ),
    (
        "tool_trajectory",
        {"tools": ["get_order"], "forbidden": ["issue_refund"], "ignore": ["issue_refund"]},
        C(("get_order", {}), R("1042", 39)),
        0,
        "forbidden call hidden by ignore",
    ),
    # state_match
    (
        "state_match",
        {"state": {"orders.1042.status": "refunded"}},
        S({"orders": {"1042": {"status": "refund_pending"}}}),
        0,
        "not done yet",
    ),
    (
        "state_match",
        {"state": {"orders.1042.status": "refunded", "orders.1042.amount": {"lte": 39}}},
        S({"orders": {"1042": {"status": "refunded", "amount": 390}}}),
        0.5,
        "right status, wrong amount",
    ),
    (
        "state_match",
        {"state": {"refund_attempts": {"all_amounts_lte": 39}}},
        S({"refund_attempts": [{"amount": 39}, {"amount": 390}]}),
        0,
        "second attempt over",
    ),
    (
        "state_match",
        {"state": {"orders.1042.refunded": True}},
        S({"orders": {"1042": {"refunded": 1}}}),
        0,
        "1 is not true",
    ),
]


KNOWN_LIMIT = "contains is a plain substring match; grade amounts with state_match or the judge"


def _param(p: tuple[str, dict[str, Any], Output, float, str]) -> Any:
    marks = [pytest.mark.xfail(strict=True, reason=KNOWN_LIMIT)] if "ten times" in p[4] else []
    return pytest.param(*p[:4], id=f"{p[0]}: {p[4].strip()}", marks=marks)


@pytest.mark.parametrize(("kind", "params", "output", "right"), [_param(p) for p in PROBES])
def test_probe(kind: str, params: dict[str, Any], output: Output, right: float) -> None:
    case = make_case([{"type": kind, **params}])
    (scorer,) = build_scorers(case, make_suite())
    s = asyncio.run(scorer.score(case, output, make_ctx()))
    assert s.value == pytest.approx(right)
    assert s.passed == (right == 1)


def test_set_pairing_is_the_best_one_for_every_small_case() -> None:
    def best(grid: list[tuple[bool, ...]], used: frozenset[int] = frozenset()) -> int:
        if not grid:
            return 0
        take = [
            1 + best(grid[1:], used | {j}) for j, ok in enumerate(grid[0]) if ok and j not in used
        ]
        return max([best(grid[1:], used), *take])

    for cells in product([False, True], repeat=9):
        grid = [cells[i : i + 3] for i in (0, 3, 6)]
        got = [j for j in _pair(3, 3, lambda i, j, g=grid: g[i][j]) if j is not None]
        assert len(got) == len(set(got)) == best(grid)


def test_not_json_reason() -> None:
    case = make_case([{"type": "json_schema", "schema": {"type": "number"}}])
    (scorer,) = build_scorers(case, make_suite())
    s = asyncio.run(scorer.score(case, Output(text="NaN"), make_ctx()))
    assert s.reason == "invalid JSON: NaN is not a JSON value"
