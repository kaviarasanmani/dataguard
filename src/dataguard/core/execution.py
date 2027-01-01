"""ExecutionManager orchestrating ingestion, validation, reconciliation, profiling, drift, anomalies, scoring, and persistence."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from dataguard.anomaly.detector import AnomalyDetector
from dataguard.config import (
    DataGuardConfig,
    ReconciliationConfig,
    RuleConfig,
    load_config,
)
from dataguard.core.interfaces import DataEngine, MetadataStore
from dataguard.core.models import (
    AnomalyFinding,
    ExecutionRecord,
    ExecutionStatus,
    ProfileResult,
    QualityScore,
    ReconciliationResult,
    RuleResult,
    RuleStatus,
    SchemaDiff,
    Severity,
    utc_now,
)
from dataguard.core.registry import RuleRegistry, default_registry
from dataguard.engines.pandas_engine import PandasEngine
from dataguard.engines.spark_engine import SparkEngine
from dataguard.exceptions import ConfigurationError, EngineError, IngestionError
from dataguard.logging import get_logger
from dataguard.monitoring.history import HistoryMonitor
from dataguard.monitoring.metrics import compute_quality_score
from dataguard.schema.drift_detector import detect_schema_drift
from dataguard.schema.validator import validate_expected_schema
from dataguard.storage.repository import SqlMetadataRepository
from dataguard.validation.engine import ValidationEngine

logger = get_logger("core.execution")


def build_engine(
    engine_type: str,
    *,
    use_validatex: bool = False,
    registry: RuleRegistry | None = None,
    base_dir: Path | None = None,
    spark_session: Any | None = None,
    spark_app_name: str = "DataGuard",
    spark_master: str = "local[*]",
) -> DataEngine:
    """Factory creating the requested DataEngine instance."""
    norm = engine_type.strip().lower()
    if norm == "pandas":
        return PandasEngine(
            registry=registry,
            use_validatex=use_validatex,
            base_dir=base_dir,
        )
    if norm in ("spark", "pyspark"):
        return SparkEngine(
            spark=spark_session,
            app_name=spark_app_name,
            master=spark_master,
            registry=registry,
            use_validatex=use_validatex,
            base_dir=base_dir,
        )
    raise EngineError(f"Unsupported engine '{engine_type}'. Supported engines: pandas, spark.")


class ExecutionManager:
    """Central coordinator separating platform workflow logic from CLI and API layers."""

    def __init__(
        self,
        *,
        store: MetadataStore | None = None,
        registry: RuleRegistry | None = None,
    ) -> None:
        self.store = store
        self.registry = registry or default_registry

    def _resolve_store(self, config: DataGuardConfig) -> MetadataStore | None:
        if self.store is not None:
            return self.store
        if config.storage.url:
            return SqlMetadataRepository.from_url(config.storage.url, echo=config.storage.echo)
        return None

    def _evaluate_quality_gate(
        self,
        config: DataGuardConfig,
        *,
        rule_results: list[RuleResult],
        quality_score: QualityScore,
        reconciliation: ReconciliationResult | None,
        schema_diff: SchemaDiff | None,
    ) -> tuple[bool, list[str]]:
        gate = config.quality_gate
        reasons: list[str] = []

        if quality_score.overall_score < gate.minimum_score:
            reasons.append(
                f"Quality score {quality_score.overall_score:.2f} is below minimum threshold "
                f"{gate.minimum_score:.2f}."
            )

        if gate.fail_on_critical:
            failed_critical = [
                r
                for r in rule_results
                if r.severity == Severity.CRITICAL
                and r.status in (RuleStatus.FAILED, RuleStatus.ERROR)
            ]
            if failed_critical:
                ids = ", ".join(r.rule_id for r in failed_critical)
                reasons.append(f"Critical rule(s) failed: {ids}.")

        if (
            gate.fail_on_reconciliation_mismatch
            and reconciliation is not None
            and not reconciliation.is_reconciled
        ):
            reasons.append("Source-to-target reconciliation detected mismatches.")

        if (
            gate.fail_on_schema_drift
            and schema_diff is not None
            and schema_diff.status == ExecutionStatus.FAILED
        ):
            reasons.append("Schema drift violated FAIL policy.")

        return (len(reasons) == 0), reasons

    def run_config(
        self,
        config: DataGuardConfig,
        *,
        engine: DataEngine | None = None,
        data: Any | None = None,
        target_data: Any | None = None,
        base_dir: Path | None = None,
        persist: bool = True,
        run_profile: bool = True,
        run_schema_check: bool = True,
        run_anomaly_check: bool = True,
        validate_target: bool = True,
    ) -> ExecutionRecord:
        """Execute a complete DataGuard workflow driven by a DataGuardConfig."""
        started_at = utc_now()
        started_perf = time.perf_counter()

        active_engine = engine or build_engine(
            config.engine.type,
            use_validatex=config.engine.use_validatex,
            registry=self.registry,
            base_dir=base_dir,
            spark_app_name=config.engine.spark_app_name,
            spark_master=config.engine.spark_master,
        )

        # Resolve source and target DataFrames
        src_data = data
        if src_data is None and config.dataset.source is not None:
            src_data = active_engine.load_source(config.dataset.source)

        tgt_data = target_data
        if tgt_data is None and config.dataset.target is not None:
            tgt_data = active_engine.load_source(config.dataset.target)

        # Determine primary dataset subject to validation:
        # When both source and target exist and validate_target=True, validate target (typical ETL test)
        # while still reconciling source -> target. If only source exists, validate source.
        validation_subject = tgt_data if (validate_target and tgt_data is not None) else src_data
        if validation_subject is None:
            raise IngestionError(
                f"No input dataset available for '{config.dataset.name}'. "
                "Provide dataset.source, dataset.target, or pass data directly."
            )

        # Load reference sources if configured
        reference_data: dict[str, Any] = {}
        for ref_name, ref_src in config.dataset.reference_sources.items():
            reference_data[ref_name] = active_engine.load_source(ref_src)

        sensitive = set(config.dataset.sensitive_columns) | set(
            config.reporting.mask_sensitive_columns
        )
        store = self._resolve_store(config) if persist else None
        close_store = store is not None and store is not self.store

        try:
            # 1. Schema extraction & drift check
            schema_diff: SchemaDiff | None = None
            current_snapshot = active_engine.extract_schema(
                validation_subject, config.dataset.name
            )
            if run_schema_check:
                if config.schema_policy.expected_columns:
                    schema_diff = validate_expected_schema(
                        current_snapshot,
                        config.schema_policy.expected_columns,
                        policy=config.schema_policy,
                    )
                elif store is not None:
                    previous_snapshot = store.get_latest_schema_snapshot(config.dataset.name)
                    if previous_snapshot is not None:
                        schema_diff = detect_schema_drift(
                            previous_snapshot,
                            current_snapshot,
                            policy=config.schema_policy,
                        )

            # 2. Profiling
            profile_result: ProfileResult | None = None
            if run_profile:
                profile_result = active_engine.profile(
                    validation_subject,
                    dataset_name=config.dataset.name,
                    sensitive_columns=sensitive,
                )

            # 3. Validation rules
            val_engine = ValidationEngine(active_engine, registry=self.registry)
            rule_results = val_engine.validate(
                validation_subject,
                config.validation.rules,
                primary_key=config.dataset.primary_key,
                sensitive_columns=sensitive,
                max_samples=min(
                    config.validation.max_failed_row_samples,
                    config.reporting.max_failed_row_samples,
                ),
                reference_data=reference_data,
            )

            # 4. Source-to-target reconciliation
            recon_result: ReconciliationResult | None = None
            if config.reconciliation.enabled and src_data is not None and tgt_data is not None:
                recon_cfg = config.reconciliation
                if not recon_cfg.primary_key and config.dataset.primary_key:
                    recon_cfg = recon_cfg.model_copy(
                        update={"primary_key": list(config.dataset.primary_key)}
                    )
                recon_result = active_engine.reconcile(
                    src_data,
                    tgt_data,
                    dataset_name=config.dataset.name,
                    config=recon_cfg,
                    sensitive_columns=sensitive,
                )

            # 5. Anomaly detection against historical baselines and within-dataset IQR outliers
            anomalies: list[AnomalyFinding] = []
            if run_anomaly_check and config.anomaly_detection.enabled and profile_result is not None:
                import pandas as pd

                detector = AnomalyDetector(config.anomaly_detection)
                if store is not None:
                    monitor = HistoryMonitor(store)
                    hist_profiles = monitor.get_historical_profiles(config.dataset.name)
                    anomalies.extend(detector.detect_from_history(profile_result, hist_profiles))
                if isinstance(validation_subject, pd.DataFrame):
                    anomalies.extend(detector.detect_numeric_outliers(validation_subject))

            # 6. Quality scoring
            quality_score = compute_quality_score(
                rule_results,
                reconciliation=recon_result,
                config=config.scoring,
            )

            # 7. Quality gate
            gate_passed, gate_reasons = self._evaluate_quality_gate(
                config,
                rule_results=rule_results,
                quality_score=quality_score,
                reconciliation=recon_result,
                schema_diff=schema_diff,
            )

            evaluated_rules = [r for r in rule_results if r.status != RuleStatus.SKIPPED]
            passed_count = sum(1 for r in evaluated_rules if r.status == RuleStatus.PASSED)
            failed_count = sum(
                1 for r in evaluated_rules if r.status in (RuleStatus.FAILED, RuleStatus.ERROR)
            )
            has_errors = any(r.status == RuleStatus.ERROR for r in evaluated_rules)

            if not gate_passed:
                overall_status = ExecutionStatus.FAILED
            elif has_errors:
                overall_status = ExecutionStatus.ERROR
            elif failed_count > 0 or (schema_diff and schema_diff.status == ExecutionStatus.WARN):
                overall_status = ExecutionStatus.WARN
            else:
                overall_status = ExecutionStatus.PASSED

            ended_at = utc_now()
            duration_ms = round((time.perf_counter() - started_perf) * 1000.0, 3)

            error_msgs = [r.error_details for r in evaluated_rules if r.error_details]
            error_summary = "; ".join(error_msgs) if error_msgs else (
                "; ".join(gate_reasons) if gate_reasons else None
            )

            record = ExecutionRecord(
                dataset_name=config.dataset.name,
                engine=active_engine.name,
                started_at=started_at,
                ended_at=ended_at,
                duration_ms=duration_ms,
                status=overall_status,
                quality_gate_passed=gate_passed,
                quality_gate_reasons=gate_reasons,
                quality_score=quality_score,
                total_rules=len(evaluated_rules),
                passed_rules=passed_count,
                failed_rules=failed_count,
                rule_results=rule_results,
                reconciliation=recon_result,
                schema_diff=schema_diff,
                profile=profile_result,
                anomalies=anomalies,
                error_summary=error_summary,
                metadata={
                    "use_validatex": config.engine.use_validatex,
                    "primary_key": config.dataset.primary_key,
                },
            )

            if store is not None:
                store.save_execution(record)
                store.save_schema_snapshot(current_snapshot)

            logger.info(
                "Completed execution %s for dataset='%s' status=%s score=%.2f",
                record.execution_id,
                record.dataset_name,
                record.status.value,
                quality_score.overall_score,
            )
            return record
        finally:
            if close_store and isinstance(store, SqlMetadataRepository):
                store.close()

    def run_config_file(
        self,
        config_path: str | Path,
        *,
        dataset_override: str | None = None,
        engine_override: str | None = None,
        persist: bool = True,
        validate_target: bool = True,
    ) -> ExecutionRecord:
        """Load a YAML configuration file and run the complete workflow."""
        cfg_path = Path(config_path)
        config = load_config(cfg_path)
        if dataset_override:
            config.dataset.name = dataset_override
        if engine_override:
            if engine_override.lower() not in ("pandas", "spark"):
                raise ConfigurationError(
                    f"Invalid engine override '{engine_override}'. Must be 'pandas' or 'spark'."
                )
            config.engine.type = engine_override.lower()  # type: ignore[assignment]

        # Resolve relative source paths against CWD first, then config parent
        base_dir = Path.cwd()
        if config.dataset.source and config.dataset.source.path:
            p = Path(config.dataset.source.path)
            if not p.is_absolute() and not (base_dir / p).exists():
                candidate = cfg_path.parent.parent / p
                if candidate.exists():
                    base_dir = cfg_path.parent.parent
                elif (cfg_path.parent / p).exists():
                    base_dir = cfg_path.parent

        return self.run_config(
            config,
            base_dir=base_dir,
            persist=persist,
            validate_target=validate_target,
        )

    def validate_dataframe(
        self,
        data: Any,
        *,
        dataset_name: str,
        rules: list[RuleConfig],
        primary_key: list[str] | None = None,
        engine_type: str = "pandas",
        use_validatex: bool = False,
        minimum_score: float = 90.0,
        fail_on_critical: bool = True,
        sensitive_columns: list[str] | None = None,
        persist: bool = False,
    ) -> ExecutionRecord:
        """Convenience programmatic API to validate an in-memory DataFrame."""
        from dataguard.config import (
            DatasetConfig,
            EngineConfig,
            QualityGateConfig,
            ValidationConfig,
        )

        config = DataGuardConfig(
            dataset=DatasetConfig(
                name=dataset_name,
                primary_key=primary_key or [],
                sensitive_columns=sensitive_columns or [],
            ),
            engine=EngineConfig(
                type="spark" if engine_type.lower() in ("spark", "pyspark") else "pandas",
                use_validatex=use_validatex,
            ),
            validation=ValidationConfig(rules=rules),
            quality_gate=QualityGateConfig(
                minimum_score=minimum_score,
                fail_on_critical=fail_on_critical,
            ),
        )
        return self.run_config(
            config,
            data=data,
            persist=persist,
            run_schema_check=False,
            run_anomaly_check=False,
            validate_target=False,
        )

    def reconcile_datasets(
        self,
        source_data: Any,
        target_data: Any,
        *,
        dataset_name: str,
        primary_key: list[str],
        numeric_tolerance: float = 0.0,
        decimal_precision: int | None = None,
        compare_columns: list[str] | None = None,
        compare_aggregates: bool = True,
        use_row_hash: bool = False,
        engine_type: str = "pandas",
        sensitive_columns: set[str] | None = None,
    ) -> ReconciliationResult:
        """Convenience programmatic API for source-to-target reconciliation."""
        active_engine = build_engine(engine_type, registry=self.registry)
        recon_cfg = ReconciliationConfig(
            enabled=True,
            primary_key=primary_key,
            compare_columns=compare_columns,
            numeric_tolerance=numeric_tolerance,
            decimal_precision=decimal_precision,
            compare_aggregates=compare_aggregates,
            use_row_hash=use_row_hash,
        )
        return active_engine.reconcile(
            source_data,
            target_data,
            dataset_name=dataset_name,
            config=recon_cfg,
            sensitive_columns=sensitive_columns,
        )

    def profile_dataset(
        self,
        data: Any,
        *,
        dataset_name: str,
        engine_type: str = "pandas",
        sensitive_columns: set[str] | None = None,
    ) -> ProfileResult:
        """Convenience programmatic API for dataset profiling."""
        active_engine = build_engine(engine_type, registry=self.registry)
        return active_engine.profile(
            data,
            dataset_name=dataset_name,
            sensitive_columns=sensitive_columns,
        )
