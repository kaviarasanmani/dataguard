"""DataGuard: Open-source Data Quality Observability and Validation Platform."""

from __future__ import annotations

from dataguard.config import (
    DataGuardConfig,
    DatasetConfig,
    EngineConfig,
    QualityGateConfig,
    ReconciliationConfig,
    RuleConfig,
    SourceConfig,
    load_config,
)
from dataguard.core.execution import ExecutionManager
from dataguard.core.models import (
    AnomalyFinding,
    ExecutionRecord,
    ExecutionStatus,
    ProfileResult,
    QualityDimension,
    QualityScore,
    ReconciliationResult,
    RuleResult,
    RuleStatus,
    RuleType,
    SchemaDiff,
    SchemaPolicyAction,
    SchemaSnapshot,
    Severity,
)
from dataguard.core.registry import RuleRegistry, default_registry

__version__ = "0.1.0"

__all__ = [
    "AnomalyFinding",
    "DataGuardConfig",
    "DatasetConfig",
    "EngineConfig",
    "ExecutionManager",
    "ExecutionRecord",
    "ExecutionStatus",
    "ProfileResult",
    "QualityDimension",
    "QualityGateConfig",
    "QualityScore",
    "ReconciliationConfig",
    "ReconciliationResult",
    "RuleConfig",
    "RuleRegistry",
    "RuleResult",
    "RuleStatus",
    "RuleType",
    "SchemaDiff",
    "SchemaPolicyAction",
    "SchemaSnapshot",
    "Severity",
    "SourceConfig",
    "__version__",
    "default_registry",
    "load_config",
]
