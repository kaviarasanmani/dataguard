"""Loosely-coupled adapter integrating DataGuard with ValidateX (v1.4.0+).

Verified against the published ValidateX public API:
- ``validatex.ExpectationSuite``
- ``validatex.validate(data, suite, engine=...)``
- Built-in expectations:
  - ``expect_column_to_not_be_null``
  - ``expect_column_values_to_be_unique``
  - ``expect_column_values_to_be_between``
  - ``expect_column_values_to_match_regex``
  - ``expect_column_values_to_be_in_set``
  - ``expect_column_values_to_be_of_type``
  - ``expect_table_row_count_to_equal``
  - ``expect_table_row_count_to_be_between``

Rules not directly supported by ValidateX (such as ``NOT_EMPTY``,
``REFERENTIAL_INTEGRITY``, ``CUSTOM_PYTHON_RULE``, or rules requiring
primary-key row references) remain cleanly handled by DataGuard's native engine.
"""

from __future__ import annotations

import importlib
import time
from typing import Any

from dataguard.config import RuleConfig
from dataguard.core.models import (
    FailedRowReference,
    RuleResult,
    RuleStatus,
    RuleType,
)
from dataguard.exceptions import EngineError
from dataguard.validation.rules import MASKED_VALUE, resolve_dimension

SUPPORTED_VALIDATEX_RULES: frozenset[RuleType] = frozenset(
    {
        RuleType.NOT_NULL,
        RuleType.UNIQUE,
        RuleType.MIN_VALUE,
        RuleType.MAX_VALUE,
        RuleType.VALUE_RANGE,
        RuleType.REGEX,
        RuleType.ACCEPTED_VALUES,
        RuleType.DATA_TYPE,
        RuleType.ROW_COUNT,
    }
)


def is_validatex_available() -> bool:
    """Return True if the ``validatex`` package is importable in the current environment."""
    try:
        importlib.import_module("validatex")
        return True
    except ImportError:
        return False


_VALIDATEX_TYPE_ALIASES: dict[str, str] = {
    "integer": "int",
    "float": "float",
    "string": "str",
    "boolean": "bool",
    "datetime": "datetime",
    "date": "date",
}


class ValidateXAdapter:
    """Translates supported DataGuard RuleConfigs to ValidateX expectations and back.

    Maintains loose coupling: ValidateX is imported lazily so DataGuard has zero
    hard runtime dependency on ValidateX.
    """

    def __init__(self, *, engine: str = "pandas") -> None:
        self.engine = engine

    @staticmethod
    def supports_rule(rule: RuleConfig) -> bool:
        """Check whether *rule* can be translated with exact semantic parity to ValidateX."""
        if rule.type not in SUPPORTED_VALIDATEX_RULES:
            return False
        p = rule.parameters
        if p.get("allow_null") is False and rule.type in (
            RuleType.MIN_VALUE,
            RuleType.MAX_VALUE,
            RuleType.VALUE_RANGE,
            RuleType.REGEX,
            RuleType.ACCEPTED_VALUES,
        ):
            return False
        if rule.type == RuleType.UNIQUE and p.get("mark_all_duplicates") is False:
            return False
        if rule.type == RuleType.DATA_TYPE and not bool(p.get("strict_dtype", False)):
            return False
        return not (
            rule.type == RuleType.ACCEPTED_VALUES and p.get("case_sensitive") is False
        )

    def _import_validatex(self) -> Any:
        try:
            return importlib.import_module("validatex")
        except ImportError as exc:
            raise EngineError(
                "ValidateX is not installed. Install it with `pip install 'dataguard[validatex]'` "
                "or disable `engine.use_validatex` to use DataGuard's native validation engine."
            ) from exc

    def translate_rule(self, rule: RuleConfig) -> tuple[str, str | None, dict[str, Any]]:
        """Map a DataGuard RuleConfig to ``(expectation_type, column, kwargs)``."""
        p = rule.parameters
        if rule.type == RuleType.NOT_NULL:
            return ("expect_column_to_not_be_null", rule.column, {})
        if rule.type == RuleType.UNIQUE:
            return ("expect_column_values_to_be_unique", rule.column, {})
        if rule.type == RuleType.MIN_VALUE:
            return (
                "expect_column_values_to_be_between",
                rule.column,
                {"min_value": p["min"], "strict_min": bool(p.get("strict", False))},
            )
        if rule.type == RuleType.MAX_VALUE:
            return (
                "expect_column_values_to_be_between",
                rule.column,
                {"max_value": p["max"], "strict_max": bool(p.get("strict", False))},
            )
        if rule.type == RuleType.VALUE_RANGE:
            strict = not bool(p.get("inclusive", True))
            return (
                "expect_column_values_to_be_between",
                rule.column,
                {
                    "min_value": p["min"],
                    "max_value": p["max"],
                    "strict_min": strict,
                    "strict_max": strict,
                },
            )
        if rule.type == RuleType.REGEX:
            pattern = str(p["pattern"])
            if bool(p.get("full_match", True)) and not (
                pattern.startswith("^") and pattern.endswith("$")
            ):
                pattern = f"^(?:{pattern})$"
            return (
                "expect_column_values_to_match_regex",
                rule.column,
                {"regex": pattern},
            )
        if rule.type == RuleType.ACCEPTED_VALUES:
            return (
                "expect_column_values_to_be_in_set",
                rule.column,
                {"value_set": list(p["values"])},
            )
        if rule.type == RuleType.DATA_TYPE:
            raw_expected = str(p["expected_type"]).strip().lower()
            mapped = _VALIDATEX_TYPE_ALIASES.get(raw_expected, raw_expected)
            return (
                "expect_column_values_to_be_of_type",
                rule.column,
                {"expected_type": mapped},
            )
        if rule.type == RuleType.ROW_COUNT:
            if "exact" in p and p["exact"] is not None:
                return ("expect_table_row_count_to_equal", None, {"value": int(p["exact"])})
            kwargs: dict[str, Any] = {}
            if "min" in p and p["min"] is not None:
                kwargs["min_value"] = int(p["min"])
            if "max" in p and p["max"] is not None:
                kwargs["max_value"] = int(p["max"])
            return ("expect_table_row_count_to_be_between", None, kwargs)
        raise EngineError(f"Rule type '{rule.type.value}' is not supported by ValidateXAdapter.")

    def evaluate_rule(
        self,
        data: Any,
        rule: RuleConfig,
        *,
        sensitive_columns: set[str] | None = None,
        max_samples: int = 50,
    ) -> RuleResult:
        """Evaluate a single DataGuard RuleConfig through ValidateX and adapt the result."""
        vx = self._import_validatex()
        started = time.perf_counter()
        exp_type, col, kwargs = self.translate_rule(rule)

        suite = vx.ExpectationSuite(name=f"dataguard_{rule.id}")
        suite.add(exp_type, column=col, **kwargs)

        # Match DataGuard's SQL UNIQUE default (ignore_nulls=True) on Pandas DataFrames
        eval_data = data
        if (
            rule.type == RuleType.UNIQUE
            and bool(rule.parameters.get("ignore_nulls", True))
            and col is not None
            and hasattr(data, "dropna")
            and hasattr(data, "columns")
            and col in data.columns
        ):
            eval_data = data.dropna(subset=[col])

        vx_validation = vx.validate(eval_data, suite, engine=self.engine)
        exp_result = vx_validation.results[0]
        duration_ms = round((time.perf_counter() - started) * 1000.0, 3)

        sensitive = sensitive_columns or set()
        if exp_result.exception_info:
            status = RuleStatus.ERROR
        elif exp_result.success:
            status = RuleStatus.PASSED
        else:
            status = RuleStatus.FAILED

        total = int(exp_result.element_count)
        if rule.type == RuleType.ROW_COUNT:
            total = 1
            failed = 0 if exp_result.success else 1
        else:
            failed = int(exp_result.unexpected_count)
            if not exp_result.success and failed == 0 and total > 0:
                failed = total

        passed = max(0, total - failed)
        failure_pct = round((failed / total) * 100.0, 4) if total > 0 else 0.0

        refs: list[FailedRowReference] = []
        for val in (exp_result.unexpected_values or [])[:max_samples]:
            refs.append(
                FailedRowReference(
                    column=col,
                    observed_value=MASKED_VALUE if (col in sensitive) else val,
                    reason=f"ValidateX expectation '{exp_type}' failed",
                )
            )

        return RuleResult(
            rule_id=rule.id,
            rule_name=rule.name,
            rule_type=rule.type,
            description=rule.description,
            column=rule.column,
            severity=rule.severity,
            dimension=resolve_dimension(rule),
            status=status,
            total_records=total,
            passed_records=passed,
            failed_records=failed,
            failure_percentage=failure_pct,
            failed_row_references=refs,
            error_details=exp_result.exception_info,
            metadata={
                "adapter": "validatex",
                "validatex_version": getattr(vx, "__version__", "unknown"),
                "validatex_expectation": exp_type,
                "validatex_details": exp_result.details,
            },
            duration_ms=duration_ms,
        )
