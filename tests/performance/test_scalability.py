"""Performance sanity tests verifying 10,000-row validation and reconciliation latency."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
import pytest

from dataguard import ExecutionManager, RuleConfig, RuleType, Severity


@pytest.mark.performance
def test_10k_rows_validation_and_reconciliation_completes_quickly() -> None:
    rng = np.random.default_rng(7)
    n = 10_000
    df = pd.DataFrame(
        {
            "transaction_id": [f"TX{i:06d}" for i in range(n)],
            "customer_id": [f"C{c:04d}" for c in rng.integers(1, 2000, size=n)],
            "amount": np.round(rng.uniform(1.0, 1000.0, size=n), 2),
            "status": rng.choice(["SUCCESS", "PENDING", "FAILED"], size=n),
        }
    )

    rules = [
        RuleConfig(id="P1", name="uniq", type=RuleType.UNIQUE, column="transaction_id", severity=Severity.CRITICAL),
        RuleConfig(id="P2", name="nn", type=RuleType.NOT_NULL, column="customer_id", severity=Severity.HIGH),
        RuleConfig(id="P3", name="min0", type=RuleType.MIN_VALUE, column="amount", parameters={"min": 0}),
        RuleConfig(
            id="P4",
            name="status",
            type=RuleType.ACCEPTED_VALUES,
            column="status",
            parameters={"values": ["SUCCESS", "PENDING", "FAILED"]},
        ),
    ]
    manager = ExecutionManager()

    t0 = time.perf_counter()
    rec = manager.validate_dataframe(df, dataset_name="perf_10k", primary_key=["transaction_id"], rules=rules)
    val_elapsed = time.perf_counter() - t0
    assert rec.quality_gate_passed is True
    assert val_elapsed < 10.0

    t1 = time.perf_counter()
    recon = manager.reconcile_datasets(df, df, dataset_name="perf_10k", primary_key=["transaction_id"], use_row_hash=True)
    rec_elapsed = time.perf_counter() - t1
    assert recon.is_reconciled is True
    assert rec_elapsed < 10.0
