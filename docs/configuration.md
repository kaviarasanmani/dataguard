# Configuration Guide

DataGuard uses YAML configuration validated by Pydantic v2 (`yaml.safe_load`). Invalid rules, duplicate rule IDs, or unsafe inline Python expressions raise `ConfigurationError` or `SecurityError` immediately.

## Environment Variable Expansion

String values support `${ENV_VAR}` expansion (for example `${DATAGUARD_DB_URL}`). Never commit credentials in YAML files.

## Full Configuration Example

See [`configs/bank_transactions.yaml`](../configs/bank_transactions.yaml) and [`configs/default.yaml`](../configs/default.yaml) for complete working examples.

### Key Sections

- **`dataset`**: `name`, `primary_key`, `source`, optional `target`, `sensitive_columns`, and `reference_sources`.
- **`engine`**: `type` (`pandas` or `spark`), `use_validatex` (`true`/`false`), Spark app/master settings.
- **`validation.rules`**: List of rule definitions with `id`, `name`, `type`, `column`, `parameters`, `severity`, `dimension`, and `enabled`.
- **`reconciliation`**: `enabled`, `primary_key`, `compare_columns`, `exclude_columns`, `numeric_tolerance`, `decimal_precision`, `compare_aggregates`, `use_row_hash`.
- **`schema_policy`**: `expected_columns`, `check_order`, and `FAIL`/`WARN`/`IGNORE` actions per drift type.
- **`anomaly_detection`**: `z_score_threshold`, `iqr_multiplier`, `pct_deviation_threshold`, `moving_average_window`, `min_history_points`.
- **`scoring.weights`**: Custom weights across `completeness`, `uniqueness`, `validity`, `consistency`, `accuracy`, `timeliness`.
- **`quality_gate`**: `minimum_score`, `fail_on_critical`, `fail_on_reconciliation_mismatch`, `fail_on_schema_drift`.
- **`storage.url`**: SQLAlchemy URL (`sqlite:///./.dataguard/dataguard.db` or `postgresql+psycopg://...`).
