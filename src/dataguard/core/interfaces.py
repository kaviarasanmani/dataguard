"""Core abstract interfaces and protocols for engines, storage, and reporting."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from dataguard.core.models import (
    ExecutionRecord,
    ProfileResult,
    ReconciliationResult,
    RuleResult,
    SchemaSnapshot,
)

if TYPE_CHECKING:
    from dataguard.config import ReconciliationConfig, RuleConfig, SourceConfig

# Signature for trusted Python custom rules:
# Receives (data, rule_config) and returns a RuleResult.
CustomRuleCallable = Callable[[Any, "RuleConfig"], RuleResult]


@runtime_checkable
class DataEngine(Protocol):
    """Engine abstraction implemented by PandasEngine and SparkEngine."""

    name: str

    def load_source(self, source: SourceConfig) -> Any:
        """Load data from a SourceConfig into the engine's native DataFrame."""
        ...

    def extract_schema(self, data: Any, dataset_name: str) -> SchemaSnapshot:
        """Extract a normalized SchemaSnapshot from the engine's native DataFrame."""
        ...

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
        """Evaluate a single validation rule against the engine's native DataFrame."""
        ...

    def reconcile(
        self,
        source_data: Any,
        target_data: Any,
        *,
        dataset_name: str,
        config: ReconciliationConfig,
        sensitive_columns: set[str] | None = None,
    ) -> ReconciliationResult:
        """Reconcile source and target datasets using primary keys and aggregates."""
        ...

    def profile(
        self,
        data: Any,
        *,
        dataset_name: str,
        sensitive_columns: set[str] | None = None,
    ) -> ProfileResult:
        """Compute dataset and column statistics."""
        ...


class MetadataStore(ABC):
    """Persistence contract for execution history, schemas, and metrics."""

    @abstractmethod
    def initialize(self) -> None:
        """Initialize database schema and apply pending migrations."""

    @abstractmethod
    def save_execution(self, record: ExecutionRecord) -> None:
        """Persist an execution record along with rule and reconciliation results."""

    @abstractmethod
    def get_execution(self, execution_id: str) -> ExecutionRecord | None:
        """Retrieve a complete execution record by its ID."""

    @abstractmethod
    def list_executions(
        self,
        *,
        dataset_name: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ExecutionRecord]:
        """List historical execution records in reverse chronological order."""

    @abstractmethod
    def list_datasets(self) -> list[str]:
        """Return distinct dataset names recorded in the store."""

    @abstractmethod
    def save_schema_snapshot(self, snapshot: SchemaSnapshot) -> None:
        """Store a schema snapshot for drift detection."""

    @abstractmethod
    def get_latest_schema_snapshot(self, dataset_name: str) -> SchemaSnapshot | None:
        """Retrieve the most recent schema snapshot for a dataset."""


class ReportWriter(ABC):
    """Contract for report generators (JSON, HTML, CSV)."""

    format_name: str

    @abstractmethod
    def render(self, record: ExecutionRecord, *, history: list[ExecutionRecord] | None = None) -> str:
        """Render the execution record to a string representation."""

    @abstractmethod
    def write(
        self,
        record: ExecutionRecord,
        output_path: str | Path,
        *,
        history: list[ExecutionRecord] | None = None,
    ) -> Path:
        """Write rendered report content to disk."""
