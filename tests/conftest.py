"""Shared pytest fixtures for DataGuard tests."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from dataguard.storage.repository import SqlMetadataRepository

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASETS_DIR = PROJECT_ROOT / "datasets"
CONFIGS_DIR = PROJECT_ROOT / "configs"


@pytest.fixture()
def source_transactions_df() -> pd.DataFrame:
    return pd.read_csv(DATASETS_DIR / "source_transactions.csv")


@pytest.fixture()
def target_transactions_df() -> pd.DataFrame:
    return pd.read_csv(DATASETS_DIR / "target_transactions.csv")


@pytest.fixture()
def memory_store(tmp_path: Path) -> SqlMetadataRepository:
    db_path = tmp_path / "test_dataguard.db"
    store = SqlMetadataRepository.from_url(f"sqlite:///{db_path}")
    yield store
    store.close()
