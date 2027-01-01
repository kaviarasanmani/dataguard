"""CSV report exporter for rule validation results."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from dataguard.core.interfaces import ReportWriter
from dataguard.core.models import ExecutionRecord


class CsvReportWriter(ReportWriter):
    """Exports rule-level results to RFC 4180 CSV without leaking raw sensitive rows."""

    format_name: str = "csv"

    def render(
        self,
        record: ExecutionRecord,
        *,
        history: list[ExecutionRecord] | None = None,
    ) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "execution_id",
                "dataset_name",
                "rule_id",
                "rule_name",
                "rule_type",
                "column",
                "severity",
                "dimension",
                "status",
                "total_records",
                "passed_records",
                "failed_records",
                "failure_percentage",
                "duration_ms",
                "error_details",
            ]
        )
        for rr in record.rule_results:
            writer.writerow(
                [
                    record.execution_id,
                    record.dataset_name,
                    rr.rule_id,
                    rr.rule_name,
                    rr.rule_type.value,
                    rr.column or "",
                    rr.severity.value,
                    rr.dimension.value,
                    rr.status.value,
                    rr.total_records,
                    rr.passed_records,
                    rr.failed_records,
                    rr.failure_percentage,
                    rr.duration_ms,
                    rr.error_details or "",
                ]
            )
        return buf.getvalue()

    def write(
        self,
        record: ExecutionRecord,
        output_path: str | Path,
        *,
        history: list[ExecutionRecord] | None = None,
    ) -> Path:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.render(record, history=history), encoding="utf-8")
        return path
