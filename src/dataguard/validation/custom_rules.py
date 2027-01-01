"""Trusted custom Python rule execution: CUSTOM_PYTHON_RULE."""

from __future__ import annotations

import time
from typing import Any

from dataguard.config import RuleConfig
from dataguard.core.models import RuleResult, RuleStatus
from dataguard.core.registry import RuleRegistry, default_registry
from dataguard.exceptions import RuleRegistrationError
from dataguard.validation.rules import build_rule_result


def evaluate_custom_python_rule(
    data: Any,
    rule: RuleConfig,
    *,
    registry: RuleRegistry | None = None,
    **_: Any,
) -> RuleResult:
    """Invoke a pre-registered, trusted Python callable by its registered name."""
    started = time.perf_counter()
    reg = registry or default_registry
    fn_name = str(rule.parameters["function_name"])
    try:
        custom_fn = reg.get_custom_rule(fn_name)
    except RuleRegistrationError as exc:
        return build_rule_result(
            rule,
            total_records=len(data) if hasattr(data, "__len__") else 0,
            failed_records=0,
            error_details=str(exc),
            started_perf=started,
            status_override=RuleStatus.ERROR,
        )

    try:
        result = custom_fn(data, rule)
        if not isinstance(result, RuleResult):
            raise TypeError(
                f"Custom rule '{fn_name}' must return a RuleResult, got {type(result).__name__}."
            )
        if result.duration_ms == 0.0:
            result.duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return result
    except Exception as exc:
        return build_rule_result(
            rule,
            total_records=len(data) if hasattr(data, "__len__") else 0,
            failed_records=0,
            error_details=f"Custom rule '{fn_name}' raised an exception: {exc}",
            started_perf=started,
            status_override=RuleStatus.ERROR,
        )
