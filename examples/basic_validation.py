"""Basic DataGuard validation example using the banking transactions YAML config."""

from __future__ import annotations

from pathlib import Path

from dataguard import ExecutionManager
from dataguard.reporting import ReportGenerator


def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    config_path = project_root / "configs" / "bank_transactions.yaml"

    manager = ExecutionManager()
    record = manager.run_config_file(config_path, persist=False)

    print(f"Execution ID : {record.execution_id}")
    print(f"Dataset      : {record.dataset_name}")
    print(f"Status       : {record.status.value}")
    print(f"Quality Score: {record.quality_score.overall_score if record.quality_score else 'N/A'}/100")
    print(f"Gate Passed  : {record.quality_gate_passed}")
    for rr in record.rule_results:
        print(f"  - {rr.rule_id} ({rr.rule_name}): {rr.status.value} ({rr.failed_records}/{rr.total_records} failed)")

    reports = ReportGenerator().generate(record, project_root / "reports", formats=("json", "html"))
    print("Generated reports:", {k: str(v) for k, v in reports.items()})


if __name__ == "__main__":
    main()
