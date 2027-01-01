"""Database connection manager and versioned schema migration runner."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from dataguard.exceptions import StorageError
from dataguard.logging import get_logger
from dataguard.storage.models import Base, MigrationVersionORM

logger = get_logger("storage.database")


def _ensure_sqlite_parent_dir(url: str) -> None:
    """Create parent directory for local file-based SQLite URLs if missing."""
    if url.startswith("sqlite:///") and not url.startswith("sqlite:///:memory:"):
        raw_path = url.removeprefix("sqlite:///")
        if raw_path and raw_path != ":memory:":
            Path(raw_path).expanduser().parent.mkdir(parents=True, exist_ok=True)


def _migration_v1(engine: Engine) -> None:
    """Initial schema creation: executions, rule_results, schema_snapshots, migrations."""
    Base.metadata.create_all(bind=engine)


MIGRATIONS: list[tuple[int, str, Callable[[Engine], None]]] = [
    (1, "Create initial DataGuard metadata tables and indexes", _migration_v1),
]


class DatabaseManager:
    """Manages SQLAlchemy Engine lifecycle, sessions, and ordered migrations."""

    def __init__(self, url: str = "sqlite:///./.dataguard/dataguard.db", *, echo: bool = False) -> None:
        self.url = url
        _ensure_sqlite_parent_dir(url)
        try:
            self.engine: Engine = create_engine(url, echo=echo, future=True)
            self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        except Exception as exc:
            raise StorageError(f"Failed to initialize database engine: {exc}") from exc

    def session(self) -> Session:
        return self._session_factory()

    def run_migrations(self) -> list[int]:
        """Apply all pending versioned migrations idempotently and return newly applied versions."""
        applied_now: list[int] = []
        try:
            # Ensure migration tracking table exists first
            MigrationVersionORM.__table__.create(bind=self.engine, checkfirst=True)
            with self.session() as sess:
                existing = set(sess.scalars(select(MigrationVersionORM.version)).all())

            for version, description, fn in MIGRATIONS:
                if version in existing:
                    continue
                logger.info("Applying database migration v%d: %s", version, description)
                fn(self.engine)
                with self.session() as sess:
                    sess.add(MigrationVersionORM(version=version, description=description))
                    sess.commit()
                applied_now.append(version)
            return applied_now
        except SQLAlchemyError as exc:
            raise StorageError(f"Database migration failed: {exc}") from exc

    def dispose(self) -> None:
        self.engine.dispose()
