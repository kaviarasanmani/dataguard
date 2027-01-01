"""Structured logging configuration with sensitive-field redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

SENSITIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(password|passwd|secret|api[_-]?key|token|authorization)\s*[=:]\s*([^\s,;]+)"),
    re.compile(r"(?i)(postgresql|postgres|mysql)://([^:\s]+):([^@\s]+)@"),
)


def redact_sensitive_text(text: str) -> str:
    """Mask common credential and secret patterns before writing to logs."""
    masked = SENSITIVE_PATTERNS[0].sub(r"\1=***REDACTED***", text)
    masked = SENSITIVE_PATTERNS[1].sub(r"\1://\2:***REDACTED***@", masked)
    return masked


class SensitiveDataFilter(logging.Filter):
    """Log filter that redacts credentials and secrets from log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            record.msg = redact_sensitive_text(rendered)
            record.args = None
        except Exception:
            if isinstance(record.msg, str):
                record.msg = redact_sensitive_text(record.msg)
        return True


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON for observability pipelines."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
        for attr in ("execution_id", "dataset", "engine", "rule_id"):
            val = getattr(record, attr, None)
            if val is not None:
                payload[attr] = val
        return json.dumps(payload, default=str)


def configure_logging(
    level: str = "INFO",
    *,
    json_format: bool = False,
) -> logging.Logger:
    """Configure the root ``dataguard`` logger cleanly and idempotently."""
    logger = logging.getLogger("dataguard")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()

    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(SensitiveDataFilter())
    if json_format:
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S",
            )
        )
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the ``dataguard`` namespace."""
    if not name.startswith("dataguard"):
        name = f"dataguard.{name}"
    return logging.getLogger(name)
