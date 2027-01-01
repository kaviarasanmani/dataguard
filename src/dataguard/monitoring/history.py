"""Historical quality score and profile trend queries."""

from __future__ import annotations

from typing import Any

from dataguard.core.interfaces import MetadataStore
from dataguard.core.models import ExecutionRecord, ProfileResult


class HistoryMonitor:
    """Provides historical quality trends and baseline extraction from a MetadataStore."""

    def __init__(self, store: MetadataStore) -> None:
        self.store = store

    def get_dataset_history(
        self,
        dataset_name: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ExecutionRecord]:
        return self.store.list_executions(
            dataset_name=dataset_name,
            limit=limit,
            offset=offset,
        )

    def get_quality_trend(
        self,
        dataset_name: str,
        *,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Return chronological quality score trend points for a dataset."""
        records = self.store.list_executions(dataset_name=dataset_name, limit=limit)
        chronological = list(reversed(records))
        return [
            {
                "execution_id": r.execution_id,
                "timestamp": r.started_at.isoformat(),
                "status": r.status.value,
                "quality_score": r.quality_score.overall_score if r.quality_score else None,
                "failed_rules": r.failed_rules,
                "total_rules": r.total_rules,
            }
            for r in chronological
        ]

    def get_historical_profiles(
        self,
        dataset_name: str,
        *,
        limit: int = 20,
    ) -> list[ProfileResult]:
        """Extract chronological historical ProfileResults for anomaly baselines."""
        records = self.store.list_executions(dataset_name=dataset_name, limit=limit)
        profiles = [r.profile for r in reversed(records) if r.profile is not None]
        return profiles
