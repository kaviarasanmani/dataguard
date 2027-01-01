"""Typed exception hierarchy and CLI exit-code mapping for DataGuard."""

from __future__ import annotations


class ExitCode:
    """Standardized CLI exit codes."""

    SUCCESS = 0
    QUALITY_GATE_FAILED = 1
    INVALID_INPUT = 2
    EXECUTION_ERROR = 3


class DataGuardError(Exception):
    """Base exception for all DataGuard errors."""

    exit_code: int = ExitCode.EXECUTION_ERROR

    def __init__(self, message: str, *, details: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ConfigurationError(DataGuardError):
    """Raised when YAML configuration or CLI/API arguments are invalid."""

    exit_code: int = ExitCode.INVALID_INPUT


class IngestionError(DataGuardError):
    """Raised when a data source cannot be located, parsed, or loaded."""

    exit_code: int = ExitCode.EXECUTION_ERROR


class ValidationError(DataGuardError):
    """Raised when validation rule definition or execution encounters an error."""

    exit_code: int = ExitCode.EXECUTION_ERROR


class RuleRegistrationError(ConfigurationError):
    """Raised when a rule cannot be found or registered safely."""

    exit_code: int = ExitCode.INVALID_INPUT


class ReconciliationError(DataGuardError):
    """Raised when source-to-target reconciliation cannot be executed."""

    exit_code: int = ExitCode.EXECUTION_ERROR


class EngineError(DataGuardError):
    """Raised when an execution engine (Pandas, PySpark, ValidateX) fails or is unavailable."""

    exit_code: int = ExitCode.EXECUTION_ERROR


class SchemaDriftError(DataGuardError):
    """Raised when schema drift violates a FAIL policy."""

    exit_code: int = ExitCode.QUALITY_GATE_FAILED


class StorageError(DataGuardError):
    """Raised when metadata persistence or database migration fails."""

    exit_code: int = ExitCode.EXECUTION_ERROR


class SecurityError(DataGuardError):
    """Raised when a security constraint (path traversal, auth, untrusted code) is violated."""

    exit_code: int = ExitCode.INVALID_INPUT
