# Changelog

All notable changes to DataGuard are documented in this file.

## [0.1.0] - 2027-01-01

### Added
- Modular `src/dataguard` architecture with Pydantic v2 models, centralized YAML configuration, structured logging with secret redaction, and typed exceptions.
- Data ingestion supporting CSV (including chunked streaming), Parquet, Pandas DataFrames, PySpark DataFrames, and SQLAlchemy tables/queries.
- Native validation engine supporting all 12 core rule types (`NOT_NULL`, `UNIQUE`, `NOT_EMPTY`, `MIN_VALUE`, `MAX_VALUE`, `VALUE_RANGE`, `REGEX`, `ACCEPTED_VALUES`, `DATA_TYPE`, `REFERENTIAL_INTEGRITY`, `CUSTOM_PYTHON_RULE`, `ROW_COUNT`) with severity levels and masked row references.
- Loosely coupled `ValidateXAdapter` integrating with ValidateX v1.4.0+.
- Source-to-target reconciliation engine (primary-key diff, missing/extra keys, duplicate/null keys, field comparison with numeric tolerance & Decimal precision, aggregate comparison, optional row-hash check).
- Data profiling, schema drift detection (`FAIL`/`WARN`/`IGNORE`), rule-based statistical anomaly detection (Z-score, IQR, percentage deviation, moving average), and transparent weighted quality scoring.
- SQLAlchemy metadata store with versioned migrations supporting SQLite and PostgreSQL.
- JSON, responsive self-contained HTML (with SVG historical trend chart), and CSV report writers.
- Typer + Rich CLI with strict exit codes (`0`, `1`, `2`, `3`) and FastAPI versioned REST API with API key auth and path traversal protection.
- Distributed PySpark engine implementation without full-dataset driver collection.
- Docker, Docker Compose (with PostgreSQL), GitHub Actions CI/CD, reproducible benchmarks, and documentation.
