.PHONY: install lint typecheck test coverage benchmark build docker-up docker-down clean

PYTHON ?= python

install:
	$(PYTHON) -m pip install -e ".[dev,api]"

lint:
	ruff check src tests examples benchmarks

typecheck:
	mypy --follow-imports=skip src/dataguard

test:
	pytest -v

coverage:
	pytest --cov=dataguard --cov-report=term-missing --cov-report=html

benchmark:
	$(PYTHON) benchmarks/benchmark_dataguard.py

build:
	$(PYTHON) -m build

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down

clean:
	rm -rf dist build htmlcov .pytest_cache .mypy_cache .ruff_cache .coverage
