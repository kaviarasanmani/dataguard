# DataGuard Architecture

## System Overview

DataGuard uses a layered, dependency-injected architecture that keeps domain logic completely decoupled from the CLI and REST API entry points.

```mermaid
flowchart TD
    CLI["CLI (Typer + Rich)"] --> EM["ExecutionManager"]
    API["REST API (FastAPI v1)"] --> EM
    PY["Python SDK"] --> EM

    EM --> VE["ValidationEngine"]
    EM --> RE["Reconciliation Engine"]
    EM --> PR["Profiler"]
    EM --> SD["Schema Drift Detector"]
    EM --> AD["Anomaly Detector"]
    EM --> QS["Quality Scoring"]

    VE --> REG["RuleRegistry"]
    VE --> PE["PandasEngine"]
    VE --> SE["SparkEngine"]
    PE -. optional .-> VX["ValidateXAdapter"]
    SE -. optional .-> VX

    PE --> ING["Ingestion (CSV / Parquet / SQL / DataFrames)"]
    SE --> ING

    EM --> REP["ReportGenerator (JSON / HTML / CSV)"]
    EM --> DB["SqlMetadataRepository (SQLite / PostgreSQL)"]
```

## Module Responsibilities

| Package | Responsibility |
| --- | --- |
| `dataguard.config` | Pydantic v2 configuration schema and safe YAML loader (`yaml.safe_load`) |
| `dataguard.exceptions` | Typed exception hierarchy mapped to CLI exit codes (`0`, `1`, `2`, `3`) |
| `dataguard.logging` | Structured JSON/text logging with credential redaction |
| `dataguard.core` | Domain models, `DataEngine`/`MetadataStore`/`ReportWriter` interfaces, `RuleRegistry`, `ExecutionManager` |
| `dataguard.ingestion` | CSV (including chunked streaming), Parquet, DataFrame, SQLAlchemy connectors, unified schema extractor |
| `dataguard.validation` | 12 native validation rules + failed-row reference extraction with sensitive-column masking |
| `dataguard.reconciliation` | Primary-key diff, duplicate/null key detection, column comparison with tolerance/Decimal precision, aggregates, row hash |
| `dataguard.profiling` | Column and dataset statistics tailored to numeric, date, and categorical types |
| `dataguard.schema` | Schema validation and historical drift detection (`FAIL`, `WARN`, `IGNORE`) |
| `dataguard.anomaly` | Transparent statistical anomaly warnings (Z-score, IQR, percentage deviation, moving average) |
| `dataguard.monitoring` | Weighted quality scoring across 6 dimensions + historical trend queries |
| `dataguard.storage` | SQLAlchemy 2.0 ORM tables (`dg_executions`, `dg_rule_results`, `dg_schema_snapshots`, `dg_schema_migrations`) |
| `dataguard.reporting` | Machine-readable JSON, auto-escaped responsive HTML with SVG trend charts, and CSV exports |
| `dataguard.engines` | `PandasEngine`, distributed `SparkEngine`, and loosely coupled `ValidateXAdapter` |
| `dataguard.api` | Versioned FastAPI REST API with API key auth and directory-sandboxed file access |

## ValidateX Integration Design

DataGuard integrates cleanly with [ValidateX](https://github.com/kaviarasanmani/ValidateX) (`>=1.4.0`) through `ValidateXAdapter`:

- ValidateX is imported **lazily** only when `engine.use_validatex: true`.
- Supported rules (`NOT_NULL`, `UNIQUE`, `MIN_VALUE`, `MAX_VALUE`, `VALUE_RANGE`, `REGEX`, `ACCEPTED_VALUES`, `DATA_TYPE`, `ROW_COUNT`) are translated into `validatex.ExpectationSuite` checks and executed via `validatex.validate(...)`.
- Rules requiring native DataGuard capabilities (`NOT_EMPTY`, `REFERENTIAL_INTEGRITY`, `CUSTOM_PYTHON_RULE`, or case-insensitive accepted values) fall back automatically to DataGuard's native evaluators.
- DataGuard runs completely standalone when ValidateX is not installed.

## Quality Scoring Methodology (v1.0)

1. Each evaluated rule produces a rule score in `[0.0, 100.0]`:
   - `ERROR` -> `0.0`
   - Otherwise `100.0 * (passed_records / total_records)` (empty datasets with 0 failures score `100.0`).
2. Rules are grouped into six dimensions (`completeness`, `uniqueness`, `validity`, `consistency`, `accuracy`, `timeliness`). To avoid double-counting rows when multiple rules evaluate the same dimension, the dimension score is the arithmetic mean of its rule scores.
3. If reconciliation runs, its consistency ratio contributes to the `consistency` dimension.
4. Overall score is the weighted average over **measured** dimensions only, with configured weights renormalized to sum to `1.0`. Unmeasured dimensions are explicitly listed in `QualityScore.missing_dimensions`.
5. **Known limitations**: Dimension averaging treats all rules within a dimension equally regardless of severity; critical rule failures are enforced separately via `quality_gate.fail_on_critical`.
