"""Execute validated SQL queries against PostgreSQL in a read-only transaction."""

from __future__ import annotations

import logging
from typing import Any

import asyncpg

from dataclasses import dataclass, field

from config import get_settings
from models import ColumnMeta


@dataclass
class ExecutionResult:
    rows: list[dict[str, Any]] = field(default_factory=list)
    columns: list[ColumnMeta] = field(default_factory=list)

logger = logging.getLogger(__name__)


def _infer_column_type(value: Any) -> str:
    """Infer a ColumnMeta type string from a Python value."""
    if value is None:
        return "text"
    if isinstance(value, bool):
        return "text"  # bool is subclass of int, check first
    if isinstance(value, (int, float)):
        return "numeric"
    # asyncpg returns date/datetime as Python date/datetime objects
    type_name = type(value).__name__
    if type_name in ("date", "datetime", "time"):
        return "date"
    return "text"


async def execute_query(sql: str) -> ExecutionResult:
    """
    Execute a validated SQL SELECT in a read-only transaction.

    The connection is made with the credentials from settings (which should
    point to a read-only PostgreSQL user). An explicit BEGIN READ ONLY ensures
    no writes slip through even if credentials allow them.

    Args:
        sql: A validated SELECT statement (already checked by sql_validator).

    Returns:
        QueryResult with rows (list of dicts) and columns (list of ColumnMeta).

    Raises:
        RuntimeError: On connection or query failure.
    """
    settings = get_settings()

    try:
        conn: asyncpg.Connection = await asyncpg.connect(settings.database_url)
    except Exception as exc:
        logger.error("Database connection failed: %s", exc)
        raise RuntimeError(f"Could not connect to the database: {exc}") from exc

    try:
        # Enforce read-only at the transaction level (third safety layer)
        await conn.execute("BEGIN TRANSACTION READ ONLY")

        try:
            records = await conn.fetch(sql)
        except asyncpg.PostgresError as exc:
            await conn.execute("ROLLBACK")
            logger.error("Query execution failed: %s | SQL: %s", exc, sql)
            raise RuntimeError(f"Query failed: {exc}") from exc

        await conn.execute("ROLLBACK")  # Always roll back — we never write

        if not records:
            return ExecutionResult(rows=[], columns=[])

        # Build column metadata from the first record
        first = records[0]
        column_names: list[str] = list(first.keys())

        # Infer types from the first non-None value in each column
        column_types: dict[str, str] = {}
        for col in column_names:
            for record in records:
                val = record[col]
                if val is not None:
                    column_types[col] = _infer_column_type(val)
                    break
            else:
                column_types[col] = "text"

        columns = [
            ColumnMeta(name=col, type=column_types[col])
            for col in column_names
        ]

        # Serialize rows — convert non-JSON-serializable types to strings
        rows: list[dict[str, Any]] = []
        for record in records:
            row: dict[str, Any] = {}
            for col in column_names:
                val = record[col]
                if val is None:
                    row[col] = None
                elif isinstance(val, (int, float, str, bool)):
                    row[col] = val
                else:
                    # date, datetime, Decimal, UUID → str
                    row[col] = str(val)
            rows.append(row)

        logger.info(
            "Query returned %d rows, %d columns", len(rows), len(columns)
        )
        return ExecutionResult(rows=rows, columns=columns)

    finally:
        await conn.close()
