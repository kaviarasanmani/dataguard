# DataGuard

**Open-source Data Quality Observability and Validation Platform**

DataGuard is a modular Python platform designed to validate, reconcile, profile, monitor, and report data quality across modern ETL and ELT pipelines before silent data defects reach downstream analytics, ML models, or operational systems.

---

## Problem Statement

Row-count checks alone fail to catch real production ETL bugs. A target table with the exact same row count as its source can still hide duplicate primary keys, dropped transactions, null foreign keys, or corrupted negative balances. DataGuard brings **deterministic validation**, **primary-key & field-level reconciliation**, **schema drift detection**, **statistical anomaly warnings**, **transparent quality scoring**, and **historical observability** into one clean, extensible platform.

---

## Architecture

```mermaid
flowchart TD
    CLI["CLI (Typer + Rich)"] --> EM["ExecutionManager"]
    API["REST API (FastAPI v1)"] --> EM
    SDK["Python SDK"] --> EM

    EM --> VAL["ValidationEngine (12 Built-in Rules)"]
    EM --> REC["Reconciliation Engine"]
    EM --> PRO["Data Profiler"]
    EM --> SCH["Schema Drift Detector"]
    EM --> ANO["Statistical Anomaly Detector"]
    EM --> SCO["Quality Scoring Engine"]

    VAL --> REG["RuleRegistry"]
    VAL --> PD["PandasEngine"]
    VAL --> SP["SparkEngine"]
    PD -. optional .-> VX["ValidateXAdapter"]
    SP -. optional .-> VX

    PD --> SRC["CSV / Parquet / SQL / DataFrames"]
    SP --> SRC

    EM --> REP["JSON / HTML / CSV Reports"]
    EM --> DB["SQLite / PostgreSQL Metadata Store"]
```

---

## Key Features

- **12 Native Validation Rules**: `NOT_NULL`, `UNIQUE`, `NOT_EMPTY`, `MIN_VALUE`, `MAX_VALUE`, `VALUE_RANGE`, `REGEX`, `ACCEPTED_VALUES`, `DATA_TYPE`, `REFERENTIAL_INTEGRITY`, `ROW_COUNT`, and trusted programmatic `CUSTOM_PYTHON_RULE`.
- **Source-to-Target Reconciliation**: Detects missing/extra keys, duplicate and null keys, column-level mismatches with numeric tolerance and `Decimal` precision, aggregate comparisons, and optional order-invariant row-hash fast paths.
- **Schema Validation & Drift Detection**: Tracks historical schema snapshots and enforces configurable `FAIL`, `WARN`, or `IGNORE` policies for new/removed columns, type changes, nullability shifts, and column ordering.
- **Data Profiling**: Computes completeness, cardinality, duplicates, numeric distribution metrics, and date ranges with sensitive-column masking.
- **Rule-Based Anomaly Detection**: Transparent Z-score, IQR, percentage deviation, and moving-average warnings strictly separated from deterministic validation failures.
- **Transparent Quality Scoring**: Configurable weighted score across Completeness, Uniqueness, Validity, Consistency, Accuracy, and Timeliness with missing-dimension renormalization.
- **Optional ValidateX Integration**: Loosely coupled `ValidateXAdapter` integrating with [ValidateX](https://github.com/kaviarasanmani/ValidateX) (`>=1.4.0`) without introducing a hard runtime dependency.
- **CLI, REST API & Self-Contained Reports**: Typer + Rich CLI with deterministic exit codes (`0/1/2/3`), FastAPI v1 REST API with API-key auth and path sandboxing, plus JSON, responsive HTML (with inline SVG quality trends), and CSV reports.

---

## Supported Engines & Connectors

| Capability | Status | Notes |
| --- | --- | --- |
| Pandas Engine | Supported | Vectorized operations + chunked CSV ingestion |
| PySpark Engine | Supported (`dataguard[spark]`) | Distributed validation, joins, aggregations; requires Java 11/17 |
| ValidateX Adapter | Optional (`dataguard[validatex]`) | Lazy integration with ValidateX `ExpectationSuite` & `validate()` |
| CSV / Parquet / DataFrames | Supported | Parquet requires `dataguard[parquet]` |
| SQLite / PostgreSQL | Supported | SQLAlchemy 2.0 + versioned migrations; Postgres requires `dataguard[postgres]` |

---

## Installation

Requires **Python 3.11+**.

```bash
# Core (Pandas + CLI + SQLite)
pip install -e .

# With REST API and developer tools
pip install -e ".[api,dev]"

# Optional extras
pip install -e ".[parquet,postgres,spark,validatex]"
```

---

## Quick Start (5 Minutes)

### 1. Run Validation + Reconciliation on the Banking Demo Dataset

```bash
dataguard validate \
  --dataset bank_transactions \
  --config configs/bank_transactions.yaml \
  --engine pandas \
  --report-dir reports
```

Both `datasets/source_transactions.csv` and `datasets/target_transactions.csv` have 5 rows, yet DataGuard catches all 4 embedded defects:
1. Duplicate primary key `TX002` in target (`RULE001` CRITICAL failure)
2. Missing `customer_id` on `TX003` (`RULE002` HIGH failure)
3. Invalid negative amount `-2000` on `TX004` (`RULE003` HIGH failure)
4. Missing transaction `TX005` in target (source-to-target reconciliation mismatch)

### 2. Reconcile Any Two Files Directly

```bash
dataguard reconcile \
  --source datasets/source_transactions.csv \
  --target datasets/target_transactions.csv \
  --key transaction_id
```

### 3. Profile, Inspect History, and Render HTML Reports

```bash
dataguard profile --input datasets/source_transactions.csv --mask customer_id
dataguard history --dataset bank_transactions
dataguard report --execution-id <execution_id> --format html --output report.html
```

### 4. CLI Exit-Code Contract

| Exit Code | Meaning |
| --- | --- |
| `0` | Execution completed and quality gates passed |
| `1` | Quality gate failed (or reconciliation detected mismatches) |
| `2` | Invalid configuration or user input |
| `3` | Execution or infrastructure error |

---

## Configuration Example

```yaml
dataset:
  name: bank_transactions
  primary_key:
    - transaction_id
  source:
    path: datasets/source_transactions.csv
  target:
    path: datasets/target_transactions.csv

engine:
  type: pandas

validation:
  rules:
    - id: RULE001
      name: transaction_id_unique
      type: UNIQUE
      column: transaction_id
      severity: CRITICAL
      enabled: true
    - id: RULE002
      name: customer_id_not_null
      type: NOT_NULL
      column: customer_id
      severity: HIGH
      enabled: true
    - id: RULE003
      name: amount_positive
      type: MIN_VALUE
      column: amount
      parameters:
        min: 0
      severity: HIGH
      enabled: true
    - id: RULE004
      name: status_valid
      type: ACCEPTED_VALUES
      column: status
      parameters:
        values: [SUCCESS, PENDING, FAILED]
      severity: MEDIUM
      enabled: true

quality_gate:
  minimum_score: 90
  fail_on_critical: true
```

---

## REST API & Docker

```bash
# Local development server (OpenAPI docs at http://127.0.0.1:8000/docs)
dataguard serve --host 127.0.0.1 --port 8000

# Docker Compose with PostgreSQL
docker compose up --build -d
```

See [`docs/api_reference.md`](docs/api_reference.md) for all endpoints and security settings (`DATAGUARD_API_KEY`, `allowed_data_dirs`).

---

## Testing & Verification

```bash
ruff check src tests examples benchmarks
mypy src/dataguard
pytest --cov=dataguard --cov-report=term-missing
python benchmarks/benchmark_dataguard.py
```

---

## Documentation

- [Architecture & Quality Scoring](docs/architecture.md)
- [Installation Guide](docs/installation.md)
- [Configuration Guide](docs/configuration.md)
- [Validation Rules Reference](docs/validation_rules.md)
- [Reconciliation Guide](docs/reconciliation.md)
- [REST API Reference](docs/api_reference.md)
- [Contributing](CONTRIBUTING.md) & [Security Policy](SECURITY.md)

---

## Known Limitations

- **PySpark runtime**: `SparkEngine` requires `dataguard[spark]` and a local/cluster Java 11 or 17 runtime; JDBC SQL ingestion via Spark expects pre-loaded Spark DataFrames.
- **Pandas memory**: Pandas validation and reconciliation operate in memory (CSV ingestion supports chunked reading, while full cross-row uniqueness and key joins materialize the dataset). Use `SparkEngine` for datasets exceeding single-node RAM.
- **Column rename inference**: Schema drift detection flags `POSSIBLE_RENAME` strictly as `inferred=True` when a single removed/added pair shares position and normalized type; complex multi-column restructures are reported as separate removals/additions.

## Roadmap

- Native JDBC/Snowflake/BigQuery push-down SQL validation engine
- Alert webhook dispatchers (Slack, Microsoft Teams, PagerDuty)
- Alembic migration templates for enterprise PostgreSQL upgrades
- Streaming micro-batch observability connector

## License

MIT License — see [LICENSE](LICENSE).
