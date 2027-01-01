"""Distributed PySpark execution engine with zero full-dataset driver collection."""

from __future__ import annotations

import importlib
import time
from pathlib import Path
from typing import Any

from dataguard.config import ReconciliationConfig, RuleConfig, SourceConfig
from dataguard.core.models import (
    AggregateComparison,
    ColumnMismatch,
    ColumnProfile,
    FailedRowReference,
    ProfileResult,
    ReconciliationResult,
    RuleResult,
    RuleStatus,
    RuleType,
    SchemaSnapshot,
)
from dataguard.core.registry import RuleRegistry, default_registry
from dataguard.engines.base import BaseEngine
from dataguard.engines.validatex_adapter import ValidateXAdapter
from dataguard.exceptions import EngineError, IngestionError, ReconciliationError
from dataguard.ingestion.schema_reader import extract_spark_schema, normalize_dtype
from dataguard.validation.rules import MASKED_VALUE, build_rule_result


def is_pyspark_available() -> bool:
    """Return True if pyspark is importable."""
    try:
        importlib.import_module("pyspark.sql")
        return True
    except ImportError:
        return False


class SparkEngine(BaseEngine):
    """Distributed PySpark execution engine.

    Designed for large-scale datasets: never collects full DataFrames into Pandas
    or the Spark driver. Only bounded sample slices (``max_samples``) are fetched
    for reporting failed row references and reconciliation mismatches.
    """

    name: str = "spark"

    def __init__(
        self,
        spark: Any | None = None,
        *,
        app_name: str = "DataGuard",
        master: str = "local[*]",
        registry: RuleRegistry | None = None,
        use_validatex: bool = False,
        base_dir: Path | None = None,
    ) -> None:
        self._spark = spark
        self.app_name = app_name
        self.master = master
        self.registry = registry or default_registry
        self.use_validatex = use_validatex
        self.base_dir = base_dir
        self._vx_adapter = ValidateXAdapter(engine="spark") if use_validatex else None

    @property
    def spark(self) -> Any:
        if self._spark is None:
            try:
                pyspark_sql = importlib.import_module("pyspark.sql")
                self._spark = (
                    pyspark_sql.SparkSession.builder.appName(self.app_name)
                    .master(self.master)
                    .getOrCreate()
                )
            except ImportError as exc:
                raise EngineError(
                    "PySpark is not installed. Install with: pip install 'dataguard[spark]'"
                ) from exc
            except Exception as exc:
                raise EngineError(f"Failed to initialize SparkSession: {exc}") from exc
        return self._spark

    @staticmethod
    def _functions() -> Any:
        try:
            return importlib.import_module("pyspark.sql.functions")
        except ImportError as exc:
            raise EngineError(
                "PySpark is not installed. Install with: pip install 'dataguard[spark]'"
            ) from exc

    def load_source(self, source: SourceConfig) -> Any:
        """Load CSV, Parquet, or JDBC SQL source into a Spark DataFrame."""
        if source.format == "sql" or source.connection_url is not None:
            raise IngestionError(
                "SparkEngine SQL loading requires a JDBC URL via SparkSession.read.jdbc; "
                "pass a pre-loaded Spark DataFrame or configure a file source."
            )
        assert source.path is not None
        raw = Path(source.path)
        resolved = raw if raw.is_absolute() or self.base_dir is None else self.base_dir / raw
        if not resolved.exists():
            raise IngestionError(f"Input path not found for SparkEngine: {resolved}")

        fmt = source.format
        if fmt == "auto":
            fmt = "parquet" if resolved.suffix.lower() in (".parquet", ".pq") else "csv"

        try:
            if fmt == "csv":
                return (
                    self.spark.read.option("header", "true")
                    .option("inferSchema", "true")
                    .option("sep", source.delimiter)
                    .option("encoding", source.encoding)
                    .csv(str(resolved))
                )
            if fmt == "parquet":
                return self.spark.read.parquet(str(resolved))
            raise IngestionError(f"Unsupported format '{fmt}' for SparkEngine.")
        except IngestionError:
            raise
        except Exception as exc:
            raise IngestionError(f"SparkEngine failed to read '{resolved}': {exc}") from exc

    def extract_schema(self, data: Any, dataset_name: str) -> SchemaSnapshot:
        return extract_spark_schema(data, dataset_name, include_row_count=False)

    def _collect_failed_samples(
        self,
        failed_df: Any,
        *,
        column: str | None,
        primary_key: list[str] | None,
        sensitive_columns: set[str],
        max_samples: int,
        reason: str,
    ) -> list[FailedRowReference]:
        if max_samples <= 0:
            return []
        cols_in_df = set(failed_df.columns)
        pk_cols = [c for c in (primary_key or []) if c in cols_in_df]
        select_cols = list(dict.fromkeys(pk_cols + ([column] if column and column in cols_in_df else [])))
        if not select_cols:
            return []

        rows = failed_df.select(*select_cols).limit(max_samples).collect()
        refs: list[FailedRowReference] = []
        for row in rows:
            row_dict = row.asDict(recursive=True)
            pk_dict = {
                k: (MASKED_VALUE if k in sensitive_columns else row_dict.get(k))
                for k in pk_cols
            }
            observed = None
            if column and column in row_dict:
                observed = MASKED_VALUE if column in sensitive_columns else row_dict.get(column)
            refs.append(
                FailedRowReference(
                    primary_key=pk_dict,
                    column=column,
                    observed_value=observed,
                    reason=reason,
                )
            )
        return refs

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
        started = time.perf_counter()
        sensitive = sensitive_columns or set()

        if rule.type == RuleType.CUSTOM_PYTHON_RULE:
            fn_name = str(rule.parameters["function_name"])
            try:
                custom_fn = self.registry.get_custom_rule(fn_name)
                result = custom_fn(data, rule)
                if not isinstance(result, RuleResult):
                    raise TypeError(
                        f"Custom rule '{fn_name}' must return RuleResult, got {type(result).__name__}."
                    )
                if result.duration_ms == 0.0:
                    result.duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
                return result
            except Exception as exc:
                return build_rule_result(
                    rule,
                    total_records=0,
                    failed_records=0,
                    error_details=f"Custom rule '{fn_name}' failed: {exc}",
                    started_perf=started,
                    status_override=RuleStatus.ERROR,
                )

        if self._vx_adapter is not None and self._vx_adapter.supports_rule(rule):
            return self._vx_adapter.evaluate_rule(
                data,
                rule,
                sensitive_columns=sensitive,
                max_samples=max_samples,
            )

        F = self._functions()
        col = rule.column
        if rule.type != RuleType.ROW_COUNT and (col is None or col not in data.columns):
            return build_rule_result(
                rule,
                total_records=0,
                failed_records=0,
                error_details=f"Column '{col}' does not exist in Spark DataFrame.",
                started_perf=started,
                status_override=RuleStatus.ERROR,
            )

        total = int(data.count())

        if rule.type == RuleType.ROW_COUNT:
            exact = rule.parameters.get("exact")
            min_rows = rule.parameters.get("min")
            max_rows = rule.parameters.get("max")
            passed = True
            if exact is not None and total != int(exact):
                passed = False
            if min_rows is not None and total < int(min_rows):
                passed = False
            if max_rows is not None and total > int(max_rows):
                passed = False
            return build_rule_result(
                rule,
                total_records=1,
                failed_records=0 if passed else 1,
                metadata={"actual_row_count": total},
                started_perf=started,
            )

        assert col is not None
        c = F.col(col)

        if rule.type == RuleType.NOT_NULL:
            failed_df = data.filter(c.isNull())
            reason = f"Column '{col}' is null"
        elif rule.type == RuleType.NOT_EMPTY:
            strip_ws = bool(rule.parameters.get("strip_whitespace", True))
            expr = c.isNull() | (F.trim(c.cast("string")) == "") if strip_ws else c.isNull() | (c.cast("string") == "")
            failed_df = data.filter(expr)
            reason = f"Column '{col}' is null or empty"
        elif rule.type == RuleType.UNIQUE:
            ignore_nulls = bool(rule.parameters.get("ignore_nulls", True))
            base_df = data.filter(c.isNotNull()) if ignore_nulls else data
            dup_keys = base_df.groupBy(col).count().filter(F.col("count") > 1).select(col)
            failed_df = base_df.join(dup_keys, on=[col], how="inner")
            reason = f"Duplicate value detected in '{col}'"
        elif rule.type == RuleType.MIN_VALUE:
            min_val = float(rule.parameters["min"])
            strict = bool(rule.parameters.get("strict", False))
            allow_null = bool(rule.parameters.get("allow_null", True))
            num = c.cast("double")
            cond = (num <= min_val) if strict else (num < min_val)
            expr = c.isNotNull() & (num.isNull() | cond)
            if not allow_null:
                expr = c.isNull() | expr
            failed_df = data.filter(expr)
            reason = f"Value in '{col}' below min {min_val}"
        elif rule.type == RuleType.MAX_VALUE:
            max_val = float(rule.parameters["max"])
            strict = bool(rule.parameters.get("strict", False))
            allow_null = bool(rule.parameters.get("allow_null", True))
            num = c.cast("double")
            cond = (num >= max_val) if strict else (num > max_val)
            expr = c.isNotNull() & (num.isNull() | cond)
            if not allow_null:
                expr = c.isNull() | expr
            failed_df = data.filter(expr)
            reason = f"Value in '{col}' above max {max_val}"
        elif rule.type == RuleType.VALUE_RANGE:
            min_val = float(rule.parameters["min"])
            max_val = float(rule.parameters["max"])
            inclusive = bool(rule.parameters.get("inclusive", True))
            allow_null = bool(rule.parameters.get("allow_null", True))
            num = c.cast("double")
            cond = ((num < min_val) | (num > max_val)) if inclusive else ((num <= min_val) | (num >= max_val))
            expr = c.isNotNull() & (num.isNull() | cond)
            if not allow_null:
                expr = c.isNull() | expr
            failed_df = data.filter(expr)
            reason = f"Value in '{col}' outside range [{min_val}, {max_val}]"
        elif rule.type == RuleType.REGEX:
            pattern = str(rule.parameters["pattern"])
            full_match = bool(rule.parameters.get("full_match", True))
            allow_null = bool(rule.parameters.get("allow_null", True))
            spark_pat = (
                f"^(?:{pattern})$"
                if full_match and not (pattern.startswith("^") and pattern.endswith("$"))
                else pattern
            )
            expr = c.isNotNull() & ~c.cast("string").rlike(spark_pat)
            if not allow_null:
                expr = c.isNull() | expr
            failed_df = data.filter(expr)
            reason = f"Value in '{col}' does not match pattern '{pattern}'"
        elif rule.type == RuleType.ACCEPTED_VALUES:
            allowed = list(rule.parameters["values"])
            case_sensitive = bool(rule.parameters.get("case_sensitive", True))
            allow_null = bool(rule.parameters.get("allow_null", True))
            if case_sensitive:
                not_in_set = ~c.isin(allowed)
            else:
                not_in_set = ~F.lower(c.cast("string")).isin([str(v).lower() for v in allowed])
            expr = c.isNotNull() & not_in_set
            if not allow_null:
                expr = c.isNull() | expr
            failed_df = data.filter(expr)
            reason = f"Value in '{col}' not in accepted values"
        elif rule.type == RuleType.DATA_TYPE:
            expected_norm = normalize_dtype(str(rule.parameters["expected_type"]))
            field = next(f for f in data.schema.fields if f.name == col)
            actual_norm = normalize_dtype(field.dataType.simpleString())
            matched = actual_norm == expected_norm or (expected_norm == "float" and actual_norm == "integer")
            return build_rule_result(
                rule,
                total_records=total,
                failed_records=0 if matched else total,
                metadata={"expected_type": expected_norm, "actual_type": actual_norm},
                started_perf=started,
            )
        elif rule.type == RuleType.REFERENTIAL_INTEGRITY:
            ref_col = str(rule.parameters["reference_column"])
            if "reference_values" in rule.parameters:
                allowed = list(rule.parameters["reference_values"])
                failed_df = data.filter(c.isNotNull() & ~c.isin(allowed))
            else:
                ref_name = str(rule.parameters.get("reference_source", ""))
                if not reference_data or ref_name not in reference_data:
                    return build_rule_result(
                        rule,
                        total_records=total,
                        failed_records=0,
                        error_details=f"Reference source '{ref_name}' not provided.",
                        started_perf=started,
                        status_override=RuleStatus.ERROR,
                    )
                ref_df = reference_data[ref_name].select(F.col(ref_col).alias("__ref_key")).distinct()
                failed_df = data.filter(c.isNotNull()).join(
                    ref_df, c == F.col("__ref_key"), how="left_anti"
                )
            reason = f"Foreign key '{col}' missing from reference '{ref_col}'"
        else:
            raise EngineError(f"Unsupported rule type '{rule.type.value}' in SparkEngine.")

        failed_count = int(failed_df.count())
        refs = self._collect_failed_samples(
            failed_df,
            column=col,
            primary_key=primary_key,
            sensitive_columns=sensitive,
            max_samples=max_samples,
            reason=reason,
        )
        return build_rule_result(
            rule,
            total_records=total,
            failed_records=failed_count,
            failed_row_references=refs,
            started_perf=started,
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
        """Distributed Spark source-to-target reconciliation using joins and groupBys."""
        started = time.perf_counter()
        F = self._functions()
        sensitive = sensitive_columns or set()
        pk = list(config.primary_key)
        if not pk:
            raise ReconciliationError("Reconciliation requires at least one primary_key column.")

        for k in pk:
            if k not in source_data.columns:
                raise ReconciliationError(f"Primary key '{k}' missing from source Spark DataFrame.")
            if k not in target_data.columns:
                raise ReconciliationError(f"Primary key '{k}' missing from target Spark DataFrame.")

        src_count = int(source_data.count())
        tgt_count = int(target_data.count())

        # Null key filtering
        src_null_cond = F.lit(False)
        tgt_null_cond = F.lit(False)
        for k in pk:
            src_null_cond = src_null_cond | F.col(k).isNull()
            tgt_null_cond = tgt_null_cond | F.col(k).isNull()

        src_null_count = int(source_data.filter(src_null_cond).count())
        tgt_null_count = int(target_data.filter(tgt_null_cond).count())

        src_valid = source_data.filter(~src_null_cond)
        tgt_valid = target_data.filter(~tgt_null_cond)

        # Duplicate key detection
        src_dup_df = src_valid.groupBy(*pk).count().filter(F.col("count") > 1).select(*pk)
        tgt_dup_df = tgt_valid.groupBy(*pk).count().filter(F.col("count") > 1).select(*pk)
        src_dup_count = int(src_dup_df.count())
        tgt_dup_count = int(tgt_dup_df.count())

        src_dedup = src_valid.dropDuplicates(pk)
        tgt_dedup = tgt_valid.dropDuplicates(pk)

        missing_df = src_dedup.select(*pk).join(tgt_dedup.select(*pk), on=pk, how="left_anti")
        extra_df = tgt_dedup.select(*pk).join(src_dedup.select(*pk), on=pk, how="left_anti")
        missing_count = int(missing_df.count())
        extra_count = int(extra_df.count())

        def _sample_keys(df: Any) -> list[dict[str, Any]]:
            rows = df.limit(config.max_sample_mismatches).collect()
            return [
                {
                    k: (MASKED_VALUE if k in sensitive else r.asDict()[k])
                    for k in pk
                }
                for r in rows
            ]

        source_only = [c for c in source_data.columns if c not in target_data.columns]
        target_only = [c for c in target_data.columns if c not in source_data.columns]
        common_non_key = [c for c in source_data.columns if c in target_data.columns and c not in pk]
        if config.compare_columns is not None:
            missing_cmp = [
                c
                for c in config.compare_columns
                if c not in source_data.columns or c not in target_data.columns
            ]
            if missing_cmp:
                raise ReconciliationError(
                    f"Configured compare_columns missing from source or target: {', '.join(missing_cmp)}"
                )
            compare_cols = [
                c for c in config.compare_columns if c not in pk and c not in config.exclude_columns
            ]
        else:
            compare_cols = [c for c in common_non_key if c not in config.exclude_columns]

        # Join on primary keys for field-level diff
        src_aliased = src_dedup.select(
            *[F.col(k) for k in pk],
            *[F.col(c).alias(f"{c}__src") for c in compare_cols],
        )
        tgt_aliased = tgt_dedup.select(
            *[F.col(k) for k in pk],
            *[F.col(c).alias(f"{c}__tgt") for c in compare_cols],
        )
        joined = src_aliased.join(tgt_aliased, on=pk, how="inner")
        matched_count = int(joined.count())

        any_mismatch_expr = F.lit(False)
        mismatches: list[ColumnMismatch] = []
        src_types = {f.name: normalize_dtype(f.dataType.simpleString()) for f in source_data.schema.fields}
        tgt_types = {f.name: normalize_dtype(f.dataType.simpleString()) for f in target_data.schema.fields}

        for col in compare_cols:
            sc = F.col(f"{col}__src")
            tc = F.col(f"{col}__tgt")
            is_num = src_types.get(col) in ("integer", "float", "decimal") and tgt_types.get(col) in (
                "integer",
                "float",
                "decimal",
            )
            if is_num:
                s_num = sc.cast("double")
                t_num = tc.cast("double")
                if config.decimal_precision is not None:
                    s_num = F.round(s_num, config.decimal_precision)
                    t_num = F.round(t_num, config.decimal_precision)
                val_diff = F.abs(s_num - t_num) > config.numeric_tolerance
            else:
                val_diff = sc.cast("string") != tc.cast("string")

            col_diff_expr = (sc.isNull() != tc.isNull()) | (sc.isNotNull() & tc.isNotNull() & val_diff)
            any_mismatch_expr = any_mismatch_expr | col_diff_expr

            if len(mismatches) < config.max_sample_mismatches:
                remaining = config.max_sample_mismatches - len(mismatches)
                bad_rows = (
                    joined.filter(col_diff_expr)
                    .select(*pk, f"{col}__src", f"{col}__tgt")
                    .limit(remaining)
                    .collect()
                )
                for row in bad_rows:
                    d = row.asDict(recursive=True)
                    sv = d[f"{col}__src"]
                    tv = d[f"{col}__tgt"]
                    diff_type = (
                        "NULL_MISMATCH"
                        if (sv is None) != (tv is None)
                        else ("TOLERANCE_EXCEEDED" if is_num and config.numeric_tolerance > 0 else "VALUE_MISMATCH")
                    )
                    mismatches.append(
                        ColumnMismatch(
                            primary_key={k: (MASKED_VALUE if k in sensitive else d[k]) for k in pk},
                            column=col,
                            source_value=MASKED_VALUE if col in sensitive else sv,
                            target_value=MASKED_VALUE if col in sensitive else tv,
                            difference_type=diff_type,
                        )
                    )

        mismatched_rows = int(joined.filter(any_mismatch_expr).count()) if compare_cols else 0
        exact_matches = matched_count - mismatched_rows

        # Distributed aggregate comparisons
        aggregates: list[AggregateComparison] = []
        if config.compare_aggregates:
            agg_cols = config.aggregate_columns or [
                c for c in common_non_key if src_types.get(c) in ("integer", "float", "decimal")
            ]
            for col in agg_cols:
                if col not in source_data.columns or col not in target_data.columns:
                    continue
                s_row = source_data.agg(
                    F.count(F.col(col)).alias("cnt"),
                    F.sum(F.col(col).cast("double")).alias("s"),
                    F.min(F.col(col).cast("double")).alias("mn"),
                    F.max(F.col(col).cast("double")).alias("mx"),
                    F.avg(F.col(col).cast("double")).alias("av"),
                ).collect()[0]
                t_row = target_data.agg(
                    F.count(F.col(col)).alias("cnt"),
                    F.sum(F.col(col).cast("double")).alias("s"),
                    F.min(F.col(col).cast("double")).alias("mn"),
                    F.max(F.col(col).cast("double")).alias("mx"),
                    F.avg(F.col(col).cast("double")).alias("av"),
                ).collect()[0]
                for metric_name, key in (
                    ("non_null_count", "cnt"),
                    ("sum", "s"),
                    ("min", "mn"),
                    ("max", "mx"),
                    ("mean", "av"),
                ):
                    sv = float(s_row[key]) if s_row[key] is not None else None
                    tv = float(t_row[key]) if t_row[key] is not None else None
                    diff = round(tv - sv, 8) if (sv is not None and tv is not None) else None
                    ok = (sv is None and tv is None) or (
                        diff is not None and abs(diff) <= config.numeric_tolerance
                    )
                    aggregates.append(
                        AggregateComparison(
                            column=col,
                            metric=metric_name,
                            source_value=sv,
                            target_value=tv,
                            difference=diff,
                            within_tolerance=ok,
                        )
                    )

        is_reconciled = (
            src_count == tgt_count
            and missing_count == 0
            and extra_count == 0
            and src_dup_count == 0
            and tgt_dup_count == 0
            and src_null_count == 0
            and tgt_null_count == 0
            and mismatched_rows == 0
            and all(a.within_tolerance for a in aggregates)
        )

        return ReconciliationResult(
            dataset_name=dataset_name,
            primary_key=pk,
            source_row_count=src_count,
            target_row_count=tgt_count,
            matched_key_count=matched_count,
            exact_match_count=exact_matches,
            missing_in_target_count=missing_count,
            extra_in_target_count=extra_count,
            source_duplicate_key_count=src_dup_count,
            target_duplicate_key_count=tgt_dup_count,
            source_null_key_count=src_null_count,
            target_null_key_count=tgt_null_count,
            mismatched_row_count=mismatched_rows,
            missing_in_target_keys=_sample_keys(missing_df),
            extra_in_target_keys=_sample_keys(extra_df),
            source_duplicate_keys=_sample_keys(src_dup_df),
            target_duplicate_keys=_sample_keys(tgt_dup_df),
            column_mismatches=mismatches,
            aggregate_comparisons=aggregates,
            compared_columns=compare_cols,
            source_only_columns=source_only,
            target_only_columns=target_only,
            is_reconciled=is_reconciled,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )

    def profile(
        self,
        data: Any,
        *,
        dataset_name: str,
        sensitive_columns: set[str] | None = None,
    ) -> ProfileResult:
        """Compute distributed dataset statistics using Spark aggregations."""
        started = time.perf_counter()
        F = self._functions()
        sensitive = sensitive_columns or set()
        row_count = int(data.count())
        col_count = len(data.columns)
        distinct_rows = int(data.distinct().count()) if row_count > 0 else 0
        dup_rows = max(0, row_count - distinct_rows)

        col_profiles: list[ColumnProfile] = []
        type_dist: dict[str, int] = {}

        for field in data.schema.fields:
            col_name = field.name
            raw_type = field.dataType.simpleString()
            norm_type = normalize_dtype(raw_type)
            type_dist[norm_type] = type_dist.get(norm_type, 0) + 1
            is_sens = col_name in sensitive
            c = F.col(col_name)

            agg_exprs = [
                F.sum(F.when(c.isNull(), 1).otherwise(0)).alias("nulls"),
                F.countDistinct(c).alias("distincts"),
            ]
            if norm_type in ("integer", "float", "decimal"):
                agg_exprs.extend(
                    [
                        F.min(c).alias("min_v"),
                        F.max(c).alias("max_v"),
                        F.avg(c.cast("double")).alias("mean_v"),
                        F.stddev_pop(c.cast("double")).alias("std_v"),
                    ]
                )
            elif norm_type in ("date", "datetime", "string"):
                agg_exprs.extend([F.min(c).alias("min_v"), F.max(c).alias("max_v")])

            row = data.agg(*agg_exprs).collect()[0].asDict(recursive=True)
            null_count = int(row.get("nulls") or 0)
            distinct_count = int(row.get("distincts") or 0)
            non_null_count = max(0, row_count - null_count)
            null_pct = round((null_count / row_count) * 100.0, 4) if row_count > 0 else 0.0

            col_profiles.append(
                ColumnProfile(
                    name=col_name,
                    data_type=norm_type,
                    raw_type=raw_type,
                    row_count=row_count,
                    null_count=null_count,
                    null_percentage=null_pct,
                    distinct_count=distinct_count,
                    duplicate_count=max(0, non_null_count - distinct_count),
                    min_value=MASKED_VALUE if is_sens else row.get("min_v"),
                    max_value=MASKED_VALUE if is_sens else row.get("max_v"),
                    mean=round(float(row["mean_v"]), 6) if row.get("mean_v") is not None else None,
                    median=None,
                    std_dev=round(float(row["std_v"]), 6) if row.get("std_v") is not None else None,
                    masked=is_sens,
                )
            )

        return ProfileResult(
            dataset_name=dataset_name,
            row_count=row_count,
            column_count=col_count,
            duplicate_row_count=dup_rows,
            data_type_distribution=type_dist,
            columns=col_profiles,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )
