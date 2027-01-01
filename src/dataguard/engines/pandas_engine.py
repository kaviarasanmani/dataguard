"""Pandas execution engine implementation with optional ValidateX delegation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pandas as pd

from dataguard.config import ReconciliationConfig, RuleConfig, SourceConfig
from dataguard.core.models import (
    ProfileResult,
    ReconciliationResult,
    RuleResult,
    RuleType,
    SchemaSnapshot,
)
from dataguard.core.registry import RuleRegistry, default_registry
from dataguard.engines.base import BaseEngine
from dataguard.engines.validatex_adapter import ValidateXAdapter
from dataguard.exceptions import EngineError
from dataguard.ingestion.readers import read_source
from dataguard.ingestion.schema_reader import extract_pandas_schema
from dataguard.profiling.profiler import profile_pandas_dataframe
from dataguard.reconciliation.comparator import reconcile_pandas
from dataguard.validation.engine import register_pandas_rules


class PandasEngine(BaseEngine):
    """Vectorized Pandas execution engine for DataGuard."""

    name: str = "pandas"

    def __init__(
        self,
        *,
        registry: RuleRegistry | None = None,
        use_validatex: bool = False,
        base_dir: Path | None = None,
    ) -> None:
        self.registry = registry or default_registry
        if not self.registry.has_evaluator("pandas", RuleType.NOT_NULL):
            register_pandas_rules(self.registry)
        self.use_validatex = use_validatex
        self.base_dir = base_dir
        self._vx_adapter = ValidateXAdapter(engine="pandas") if use_validatex else None

    def load_source(self, source: SourceConfig) -> pd.DataFrame:
        return read_source(source, base_dir=self.base_dir)

    def extract_schema(self, data: Any, dataset_name: str) -> SchemaSnapshot:
        if not isinstance(data, pd.DataFrame):
            raise EngineError(f"PandasEngine expected pd.DataFrame, got {type(data).__name__}.")
        return extract_pandas_schema(data, dataset_name)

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
        if not isinstance(data, pd.DataFrame):
            raise EngineError(f"PandasEngine expected pd.DataFrame, got {type(data).__name__}.")

        if self._vx_adapter is not None and self._vx_adapter.supports_rule(rule):
            return self._vx_adapter.evaluate_rule(
                data,
                rule,
                sensitive_columns=sensitive_columns,
                max_samples=max_samples,
            )

        evaluator = self.registry.get_evaluator("pandas", rule.type)
        return cast(
            RuleResult,
            evaluator(
                data,
                rule,
                primary_key=primary_key,
                sensitive_columns=sensitive_columns,
                max_samples=max_samples,
                reference_data=reference_data,
                registry=self.registry,
            ),
        )

    def reconcile(
        self,
        source_data: Any,
        target_data: Any,
        *,
        dataset_name: str,
        config: ReconciliationConfig,
        sensitive_columns: set[str] | None = None,
    ) -> ReconciliationResult:
        if not isinstance(source_data, pd.DataFrame) or not isinstance(target_data, pd.DataFrame):
            raise EngineError("PandasEngine.reconcile requires Pandas DataFrames.")
        return reconcile_pandas(
            source_data,
            target_data,
            dataset_name=dataset_name,
            config=config,
            sensitive_columns=sensitive_columns,
        )

    def profile(
        self,
        data: Any,
        *,
        dataset_name: str,
        sensitive_columns: set[str] | None = None,
    ) -> ProfileResult:
        if not isinstance(data, pd.DataFrame):
            raise EngineError(f"PandasEngine expected pd.DataFrame, got {type(data).__name__}.")
        return profile_pandas_dataframe(
            data,
            dataset_name=dataset_name,
            sensitive_columns=sensitive_columns,
        )
