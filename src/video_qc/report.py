"""PASS / FAIL / ERROR checks and the report that collects them."""

from __future__ import annotations

import math
from typing import Any

OUTCOMES = frozenset({"PASS", "FAIL", "ERROR"})


def json_safe(value: Any) -> Any:
    """Replace non-finite floats so ``json.dumps`` can emit the report."""
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        if math.isinf(value):
            return "-inf" if value < 0 else "inf"
        return value
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [json_safe(item) for item in value]
    return value


def check_result(
    check_id: str,
    label: str,
    *,
    passed: bool,
    measured: Any,
    rule: str,
    detail: str | None,
    outcome: str | None = None,
) -> dict[str, Any]:
    if outcome not in OUTCOMES:
        outcome = "PASS" if passed else "FAIL"
    return {
        "id": check_id,
        "label": label,
        "passed": outcome == "PASS",
        "outcome": outcome,
        "measured": json_safe(measured),
        "rule": rule,
        "detail": detail,
    }


def with_outcome(check: dict[str, Any]) -> dict[str, Any]:
    """Ensure a check dict has the public fields. Only PASS is a pass."""
    outcome = check.get("outcome")
    if outcome not in OUTCOMES:
        outcome = "PASS" if bool(check.get("passed")) else "FAIL"
    check_id = str(check.get("id") or "extra")
    label = check.get("label") or check_id
    rule = check.get("rule")
    return {
        "id": check_id,
        "label": str(label),
        "passed": outcome == "PASS",
        "outcome": outcome,
        "measured": json_safe(check.get("measured")),
        "rule": "" if rule is None else str(rule),
        "detail": check.get("detail"),
    }


def overall_outcome(checks: list[dict[str, Any]]) -> str:
    """ERROR outranks FAIL. An empty list is PASS."""
    outcomes = [check.get("outcome") for check in checks]
    if "ERROR" in outcomes:
        return "ERROR"
    if "FAIL" in outcomes:
        return "FAIL"
    return "PASS"


def probe_error_check(check_id: str, label: str, rule: str, detail: str) -> dict[str, Any]:
    return check_result(
        check_id,
        label,
        passed=False,
        measured=None,
        rule=rule,
        detail=detail,
        outcome="ERROR",
    )


class Report:
    """The result of ``check``.

    ``passed`` is true only when every check is PASS. ``outcome`` is ERROR
    when any check is ERROR, otherwise FAIL when any check is FAIL, otherwise
    PASS.
    """

    def __init__(self, checks: list[dict[str, Any]]) -> None:
        self.checks = [with_outcome(check) for check in checks]
        self.outcome = overall_outcome(self.checks)
        self.passed = self.outcome == "PASS"

    def to_dict(self) -> dict[str, Any]:
        return json_safe(
            {
                "passed": self.passed,
                "outcome": self.outcome,
                "checks": self.checks,
            }
        )
