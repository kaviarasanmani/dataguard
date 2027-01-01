"""Extensible RuleRegistry supporting built-in rules and trusted custom Python rules."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from dataguard.core.interfaces import CustomRuleCallable
from dataguard.core.models import QualityDimension, RuleType
from dataguard.exceptions import RuleRegistrationError

# Default mapping from RuleType to its primary quality scoring dimension
DEFAULT_RULE_DIMENSIONS: dict[RuleType, QualityDimension] = {
    RuleType.NOT_NULL: QualityDimension.COMPLETENESS,
    RuleType.NOT_EMPTY: QualityDimension.COMPLETENESS,
    RuleType.UNIQUE: QualityDimension.UNIQUENESS,
    RuleType.MIN_VALUE: QualityDimension.VALIDITY,
    RuleType.MAX_VALUE: QualityDimension.VALIDITY,
    RuleType.VALUE_RANGE: QualityDimension.VALIDITY,
    RuleType.REGEX: QualityDimension.VALIDITY,
    RuleType.ACCEPTED_VALUES: QualityDimension.VALIDITY,
    RuleType.DATA_TYPE: QualityDimension.VALIDITY,
    RuleType.REFERENTIAL_INTEGRITY: QualityDimension.CONSISTENCY,
    RuleType.ROW_COUNT: QualityDimension.COMPLETENESS,
    RuleType.CUSTOM_PYTHON_RULE: QualityDimension.ACCURACY,
}


class RuleRegistry:
    """Central registry for built-in evaluators and trusted Python custom rules.

    Security note: Custom Python rules can ONLY be registered from trusted Python
    code using :meth:`register_custom_rule`. Untrusted YAML or API requests may
    only reference registered function names by identifier.
    """

    def __init__(self) -> None:
        self._evaluators: dict[tuple[str, RuleType], Callable[..., Any]] = {}
        self._custom_rules: dict[str, CustomRuleCallable] = {}

    def register_evaluator(
        self,
        engine_name: str,
        rule_type: RuleType,
        evaluator: Callable[..., Any],
    ) -> None:
        """Register an engine-specific evaluator for a built-in RuleType."""
        self._evaluators[(engine_name.lower(), rule_type)] = evaluator

    def get_evaluator(self, engine_name: str, rule_type: RuleType) -> Callable[..., Any]:
        """Look up an evaluator for a given engine and RuleType."""
        key = (engine_name.lower(), rule_type)
        if key not in self._evaluators:
            raise RuleRegistrationError(
                f"No evaluator registered for rule type '{rule_type.value}' on engine '{engine_name}'."
            )
        return self._evaluators[key]

    def has_evaluator(self, engine_name: str, rule_type: RuleType) -> bool:
        return (engine_name.lower(), rule_type) in self._evaluators

    def register_custom_rule(self, name: str, fn: CustomRuleCallable) -> None:
        """Register a trusted Python callable under a unique name."""
        if not name or not name.strip():
            raise RuleRegistrationError("Custom rule name must be a non-empty string.")
        if not callable(fn):
            raise RuleRegistrationError(f"Custom rule '{name}' must be callable.")
        self._custom_rules[name.strip()] = fn

    def get_custom_rule(self, name: str) -> CustomRuleCallable:
        """Retrieve a previously registered custom Python rule callable."""
        if name not in self._custom_rules:
            available = ", ".join(sorted(self._custom_rules)) or "<none>"
            raise RuleRegistrationError(
                f"Custom rule '{name}' is not registered. Registered custom rules: {available}"
            )
        return self._custom_rules[name]

    def unregister_custom_rule(self, name: str) -> None:
        """Remove a custom rule from the registry if present."""
        self._custom_rules.pop(name, None)

    def list_custom_rules(self) -> list[str]:
        return sorted(self._custom_rules.keys())

    def list_supported_rules(self, engine_name: str) -> list[RuleType]:
        eng = engine_name.lower()
        return sorted(
            (rt for (e, rt) in self._evaluators if e == eng),
            key=lambda x: x.value,
        )

    @staticmethod
    def default_dimension(rule_type: RuleType) -> QualityDimension:
        return DEFAULT_RULE_DIMENSIONS.get(rule_type, QualityDimension.VALIDITY)


# Module-level default registry instance (dependency-injectable where needed)
default_registry = RuleRegistry()
