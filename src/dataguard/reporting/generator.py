"""Unified ReportGenerator facade supporting JSON, HTML, and CSV outputs."""

from __future__ import annotations

import re
from pathlib import Path

from dataguard.core.interfaces import ReportWriter
from dataguard.core.models import ExecutionRecord
from dataguard.exceptions import ConfigurationError
from dataguard.reporting.csv_report import CsvReportWriter
from dataguard.reporting.html_report import HtmlReportWriter
from dataguard.reporting.json_report import JsonReportWriter

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _safe_filename_segment(value: str) -> str:
    cleaned = _SAFE_FILENAME_RE.sub("_", value).strip("._")
    return cleaned or "dataset"


class ReportGenerator:
    """Dispatches report rendering and file generation across supported formats."""

    def __init__(self) -> None:
        self._writers: dict[str, ReportWriter] = {
            "json": JsonReportWriter(),
            "html": HtmlReportWriter(),
            "csv": CsvReportWriter(),
        }

    def get_writer(self, fmt: str) -> ReportWriter:
        key = fmt.strip().lower()
        if key not in self._writers:
            raise ConfigurationError(
                f"Unsupported report format '{fmt}'. Supported formats: json, html, csv."
            )
        return self._writers[key]

    def render(
        self,
        record: ExecutionRecord,
        *,
        fmt: str = "json",
        history: list[ExecutionRecord] | None = None,
    ) -> str:
        return self.get_writer(fmt).render(record, history=history)

    def generate(
        self,
        record: ExecutionRecord,
        output_dir: str | Path,
        *,
        formats: tuple[str, ...] = ("json", "html"),
        history: list[ExecutionRecord] | None = None,
    ) -> dict[str, Path]:
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        written: dict[str, Path] = {}
        safe_dataset = _safe_filename_segment(record.dataset_name)
        safe_exec_id = _safe_filename_segment(record.execution_id)
        for fmt in formats:
            writer = self.get_writer(fmt)
            filename = f"{safe_dataset}_{safe_exec_id}.{writer.format_name}"
            written[writer.format_name] = writer.write(
                record, out_dir / filename, history=history
            )
        return written
