"""Source-to-target reconciliation example comparing banking source and target CSVs."""

from __future__ import annotations

from pathlib import Path

from dataguard import ExecutionManager, SourceConfig
from dataguard.ingestion import read_source


def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    source_df = read_source(SourceConfig(path=str(project_root / "datasets" / "source_transactions.csv")))
    target_df = read_source(SourceConfig(path=str(project_root / "datasets" / "target_transactions.csv")))

    manager = ExecutionManager()
    result = manager.reconcile_datasets(
        source_df,
        target_df,
        dataset_name="bank_transactions",
        primary_key=["transaction_id"],
        numeric_tolerance=0.0001,
        compare_aggregates=True,
    )

    print(f"Reconciled         : {result.is_reconciled}")
    print(f"Source / Target    : {result.source_row_count} / {result.target_row_count}")
    print(f"Missing in Target  : {result.missing_in_target_keys}")
    print(f"Target Duplicates  : {result.target_duplicate_keys}")
    print("Column Mismatches  :")
    for mismatch in result.column_mismatches:
        print(
            f"  - key={mismatch.primary_key} col={mismatch.column} "
            f"src={mismatch.source_value} tgt={mismatch.target_value} ({mismatch.difference_type})"
        )


if __name__ == "__main__":
    main()
