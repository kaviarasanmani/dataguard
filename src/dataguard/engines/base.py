"""Abstract base class for DataGuard execution engines."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from dataguard.config import ReconciliationConfig, RuleConfig, SourceConfig
from dataguard.core.models import (
    ProfileResult,
    ReconciliationResult,
    RuleResult,
    SchemaSnapshot,
)


class BaseEngine(ABC):
    """Base execution engine defining common contract for Pandas and Spark engines."""

    name: str = "base"

    @abstractmethod
    def load_source(self, source: SourceConfig) -> Any:
        """Load a SourceConfig into the engine's native DataFrame."""

    @abstractmethod
    def extract_schema(self, data: Any, dataset_name: str) -> SchemaSnapshot:
        """Extract normalized column schema metadata."""

    @abstractmethod
    def evaluate_rule(
        self,
        data: Any,
        rule: RuleConfig,
        *,
        primary_key: list[str] | None = None,
        sensitive_columns: set[str] | None = None,
        max_samples: int = 50,
        reference_data: dict[str, Any] | None = None,
    ) -> RuleResult:
        """Evaluate a validation rule on the native DataFrame."""

    @abstractmethod
    def reconcile(
        self,
        source_data: Any,
        target_data: Any,
        *,
        dataset_name: str,
        config: ReconciliationConfig,
        sensitive_columns: set[str] | None = None,
    ) -> ReconciliationResult:
        """Run source-to-target reconciliation."""

    @abstractmethod
    def profile(
        self,
        data: Any,
        *,
        dataset_name: str,
        sensitive_columns: set[str] | None = None,
    ) -> ProfileResult:
        """Generate a statistical profile of the dataset."""
