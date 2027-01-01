"""Registering and running a trusted custom Python validation rule."""

from __future__ import annotations

import pandas as pd

from dataguard import (
    ExecutionManager,
    RuleConfig,
    RuleRegistry,
    RuleResult,
    RuleStatus,
    RuleType,
    Severity,
)
from dataguard.validation import register_pandas_rules


def high_value_must_be_success(df: pd.DataFrame, rule: RuleConfig) -> RuleResult:
    """Business rule: transactions >= 10,000 must not remain in PENDING status."""
    violations = df[(df["amount"] >= 10_000) & (df["status"] == "PENDING")]
    total = len(df)
    failed = len(violations)
    return RuleResult(
        rule_id=rule.id,
        rule_name=rule.name,
        rule_type=rule.type,
        description=rule.description,
        severity=rule.severity,
        status=RuleStatus.PASSED if failed == 0 else RuleStatus.FAILED,
        total_records=total,
        passed_records=total - failed,
        failed_records=failed,
        failure_percentage=round((failed / total) * 100.0, 2) if total else 0.0,
    )


def main() -> None:
    registry = RuleRegistry()
    register_pandas_rules(registry)
    registry.register_custom_rule("high_value_must_be_success", high_value_must_be_success)

    df = pd.DataFrame(
        {
            "transaction_id": ["TX100", "TX101", "TX102"],
            "amount": [500, 15000, 25000],
            "status": ["PENDING", "PENDING", "SUCCESS"],
        }
    )

    manager = ExecutionManager(registry=registry)
    record = manager.validate_dataframe(
        df,
        dataset_name="high_value_audit",
        primary_key=["transaction_id"],
        rules=[
            RuleConfig(
                id="CUSTOM001",
                name="high_value_settlement_check",
                description="Transactions >= 10,000 cannot remain PENDING.",
                type=RuleType.CUSTOM_PYTHON_RULE,
                parameters={"function_name": "high_value_must_be_success"},
                severity=Severity.CRITICAL,
            )
        ],
    )
    print(f"Gate Passed: {record.quality_gate_passed} | Failed Rules: {record.failed_rules}")


if __name__ == "__main__":
    main()
