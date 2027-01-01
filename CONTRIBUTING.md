# Contributing to DataGuard

Thank you for considering contributing to **DataGuard**!

## Development Setup

```bash
git clone https://github.com/kaviarasanmani/dataguard.git
cd dataguard
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev,api]"
```

## Quality Checks Before Opening a PR

```bash
ruff check src tests examples benchmarks
mypy src/dataguard
pytest --cov=dataguard --cov-report=term-missing
```

## Contribution Guidelines

- Follow PEP 8, modern Python 3.11+ typing, and clean modular boundaries.
- Keep business logic inside core/domain modules — never inside CLI commands or FastAPI route handlers.
- Add unit and integration tests for every new rule, engine feature, or bug fix.
- Never hardcode credentials, tokens, or absolute machine paths.
- Update documentation in `docs/` when adding configuration options or CLI/API endpoints.
