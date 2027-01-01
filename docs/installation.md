# Installation

DataGuard supports **Python 3.11+**. Heavyweight integrations are exposed as optional extras so users only install what they need.

## Core Installation (Pandas + CLI + SQLite)

```bash
pip install dataguard
```

Or from source in editable mode:

```bash
pip install -e .
```

## Optional Extras

| Extra | Command | Includes |
| --- | --- | --- |
| REST API | `pip install "dataguard[api]"` | FastAPI, Uvicorn, HTTPX |
| Parquet | `pip install "dataguard[parquet]"` | PyArrow |
| PostgreSQL | `pip install "dataguard[postgres]"` | psycopg v3 binary driver |
| PySpark | `pip install "dataguard[spark]"` | PySpark (requires Java 11 or 17 runtime) |
| ValidateX | `pip install "dataguard[validatex]"` | ValidateX >= 1.4.0 adapter support |
| Developer | `pip install "dataguard[dev]"` | pytest, pytest-cov, hypothesis, ruff, mypy |
| All | `pip install "dataguard[all]"` | All runtime integrations |

## Verify Installation

```bash
dataguard version
```
