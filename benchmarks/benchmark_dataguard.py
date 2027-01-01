"""Reproducible DataGuard performance benchmark for 10K, 100K, and 1M rows.

Records actual OS, CPU, Python, and Pandas versions alongside wall-clock timings.
"""

from __future__ import annotations

import json
import os
import platform
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from dataguard import ExecutionManager, RuleConfig, RuleType, Severity


def generate_transactions(n_rows: int, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    statuses = np.array(["SUCCESS", "PENDING", "FAILED"])
    return pd.DataFrame(
        {
            "transaction_id": [f"TX{i:07d}" for i in range(n_rows)],
            "customer_id": [f"C{c:05d}" for c in rng.integers(1, 50_000, size=n_rows)],
            "amount": np.round(rng.uniform(1.0, 5000.0, size=n_rows), 2),
            "status": statuses[rng.integers(0, 3, size=n_rows)],
        }
    )


def run_benchmark(sizes: tuple[int, ...] = (10_000, 100_000, 1_000_000)) -> dict[str, Any]:
    rules = [
        RuleConfig(id="B1", name="tx_unique", type=RuleType.UNIQUE, column="transaction_id", severity=Severity.CRITICAL),
        RuleConfig(id="B2", name="cust_nn", type=RuleType.NOT_NULL, column="customer_id", severity=Severity.HIGH),
        RuleConfig(id="B3", name="amt_pos", type=RuleType.MIN_VALUE, column="amount", parameters={"min": 0}, severity=Severity.HIGH),
        RuleConfig(
            id="B4",
            name="status_ok",
            type=RuleType.ACCEPTED_VALUES,
            column="status",
            parameters={"values": ["SUCCESS", "PENDING", "FAILED"]},
            severity=Severity.MEDIUM,
        ),
    ]
    manager = ExecutionManager()
    results: list[dict[str, Any]] = []

    for n in sizes:
        df = generate_transactions(n)

        t0 = time.perf_counter()
        val_rec = manager.validate_dataframe(
            df,
            dataset_name=f"bench_{n}",
            primary_key=["transaction_id"],
            rules=rules,
            persist=False,
        )
        val_s = round(time.perf_counter() - t0, 4)

        t1 = time.perf_counter()
        rec_res = manager.reconcile_datasets(
            df,
            df,
            dataset_name=f"bench_{n}",
            primary_key=["transaction_id"],
            use_row_hash=True,
        )
        rec_hash_s = round(time.perf_counter() - t1, 4)

        t2 = time.perf_counter()
        prof_res = manager.profile_dataset(df, dataset_name=f"bench_{n}")
        prof_s = round(time.perf_counter() - t2, 4)

        results.append(
            {
                "rows": n,
                "validation_4_rules_seconds": val_s,
                "reconcile_self_hash_seconds": rec_hash_s,
                "profile_seconds": prof_s,
                "quality_score": val_rec.quality_score.overall_score if val_rec.quality_score else None,
                "reconciled": rec_res.is_reconciled,
                "profiled_columns": prof_res.column_count,
            }
        )

    return {
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "cpu_count": os.cpu_count(),
        },
        "benchmarks": results,
    }


def main() -> None:
    report = run_benchmark()
    out_path = Path(__file__).resolve().parent / "latest_results.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
