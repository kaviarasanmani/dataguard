"""ValidationEngine coordinating rule evaluation across engines and optional ValidateX adapter."""

from __future__ import annotations

from typing import Any

from dataguard.config import RuleConfig
from dataguard.core.interfaces import DataEngine
from dataguard.core.models import RuleResult, RuleStatus, RuleType
from dataguard.core.registry import RuleRegistry, default_registry
from dataguard.logging import get_logger
from dataguard.validation.custom_rules import evaluate_custom_python_rule
from dataguard.validation.format_checks import (
    evaluate_accepted_values,
    evaluate_data_type,
    evaluate_regex,
)
from dataguard.validation.null_checks import evaluate_not_empty, evaluate_not_null
from dataguard.validation.range_checks import (
    evaluate_max_value,
    evaluate_min_value,
    evaluate_row_count,
    evaluate_value_range,
)
from dataguard.validation.referential_integrity import evaluate_referential_integrity
from dataguard.validation.rules import resolve_dimension
from dataguard.validation.uniqueness import evaluate_unique

logger = get_logger("validation.engine")


def register_pandas_rules(registry: RuleRegistry) -> None:
    """Register all 12 built-in Pandas validation evaluators into the registry."""
    registry.register_evaluator("pandas", RuleType.NOT_NULL, evaluate_not_null)
    registry.register_evaluator("pandas", RuleType.NOT_EMPTY, evaluate_not_empty)
    registry.register_evaluator("pandas", RuleType.UNIQUE, evaluate_unique)
    registry.register_evaluator("pandas", RuleType.MIN_VALUE, evaluate_min_value)
    registry.register_evaluator("pandas", RuleType.MAX_VALUE, evaluate_max_value)
    registry.register_evaluator("pandas", RuleType.VALUE_RANGE, evaluate_value_range)
    registry.register_evaluator("pandas", RuleType.ROW_COUNT, evaluate_row_count)
    registry.register_evaluator("pandas", RuleType.REGEX, evaluate_regex)
    registry.register_evaluator("pandas", RuleType.ACCEPTED_VALUES, evaluate_accepted_values)
    registry.register_evaluator("pandas", RuleType.DATA_TYPE, evaluate_data_type)
    registry.register_evaluator(
        "pandas", RuleType.REFERENTIAL_INTEGRITY, evaluate_referential_integrity
    )
    registry.register_evaluator(
        "pandas", RuleType.CUSTOM_PYTHON_RULE, evaluate_custom_python_rule
    )


# Ensure default registry is populated on import
register_pandas_rules(default_registry)


class ValidationEngine:
    """Orchestrates execution of declarative rules using a DataEngine."""

    def __init__(
        self,
        engine: DataEngine,
        *,
        registry: RuleRegistry | None = None,
    ) -> None:
        self.engine = engine
        self.registry = registry or default_registry

    def validate(
        self,
        data: Any,
        rules: list[RuleConfig],
        *,
        primary_key: list[str] | None = None,
        sensitive_columns: set[str] | None = None,
        max_samples: int = 50,
        reference_data: dict[str, Any] | None = None,
    ) -> list[RuleResult]:
        """Evaluate all configured rules against *data* and return ordered RuleResults."""
        results: list[RuleResult] = []
        for rule in rules:
            if not rule.enabled:
                results.append(
                    RuleResult(
                        rule_id=rule.id,
                        rule_name=rule.name,
                        rule_type=rule.type,
                        description=rule.description,
                        column=rule.column,
                        severity=rule.severity,
                        dimension=resolve_dimension(rule),
                        status=RuleStatus.SKIPPED,
                    )
                )
                continue

            logger.debug(
                "Evaluating rule %s (%s) on column=%s using engine=%s",
                rule.id,
                rule.type.value,
                rule.column,
                self.engine.name,
            )
            result = self.engine.evaluate_rule(
                data,
                rule,
                primary_key=primary_key,
                sensitive_columns=sensitive_columns,
                max_samples=max_samples,
                reference_data=reference_data,
            )
            results.append(result)
        return results
