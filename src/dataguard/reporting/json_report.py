"""JSON report writer producing machine-readable execution summaries."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from dataguard.core.interfaces import ReportWriter
from dataguard.core.models import ExecutionRecord


class JsonReportWriter(ReportWriter):
    """Renders ExecutionRecord to structured, formatted JSON."""

    format_name: str = "json"

    def build_payload(
        self,
        record: ExecutionRecord,
        *,
        history: list[ExecutionRecord] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = record.model_dump(mode="json")
        if history:
            payload["quality_trend"] = [
                {
                    "execution_id": h.execution_id,
                    "started_at": h.started_at.isoformat(),
                    "status": h.status.value,
                    "quality_score": h.quality_score.overall_score if h.quality_score else None,
                }
                for h in reversed(history)
            ]
        return payload

    def render(
        self,
        record: ExecutionRecord,
        *,
        history: list[ExecutionRecord] | None = None,
    ) -> str:
        payload = self.build_payload(record, history=history)
        return json.dumps(payload, indent=2, default=str)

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
