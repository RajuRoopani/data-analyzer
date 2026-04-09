# backend/sql_validator.py
import re
import sqlparse
from sqlparse.sql import Statement
from sqlparse.tokens import Keyword, DDL, DML


class ValidationError(Exception):
    pass


_FORBIDDEN_TYPES = {
    "INSERT", "UPDATE", "DELETE", "TRUNCATE",
    "CREATE", "DROP", "ALTER", "GRANT", "REVOKE",
    "COPY", "VACUUM", "ANALYZE", "REINDEX",
}


def _get_statement_type(parsed: Statement) -> str:
    for token in parsed.tokens:
        if token.ttype in (DDL, DML, Keyword):
            return token.normalized.upper()
    return ""


def _contains_pg_system_tables(sql: str) -> bool:
    return bool(re.search(r'\bPG_\w+', sql.upper()))


def _contains_forbidden_dml_in_cte(sql: str) -> bool:
    upper = sql.upper()
    for word in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "DROP", "CREATE", "ALTER"):
        if word in upper:
            return True
    return False


def validate_sql(sql: str, max_rows: int = 1000) -> str:
    """
    Validate that sql is a safe, read-only SELECT statement.
    Returns the (possibly LIMIT-appended) SQL on success.
    Raises ValidationError on failure.
    """
    sql = sql.strip().rstrip(";")

    real_statements = [s for s in sqlparse.parse(sql) if str(s).strip()]
    if len(real_statements) > 1:
        raise ValidationError(
            "multiple statements are not allowed. Only a single SELECT is permitted."
        )

    parsed = sqlparse.parse(sql)[0]
    stmt_type = _get_statement_type(parsed)

    if stmt_type in _FORBIDDEN_TYPES:
        raise ValidationError(
            f"{stmt_type} statements are not allowed. "
            "This application is read-only."
        )

    if stmt_type not in ("SELECT", "WITH", ""):
        raise ValidationError(
            f"{stmt_type} is not allowed. Only SELECT statements are permitted."
        )

    # Block COPY specifically
    if "COPY" in sql.upper().split():
        raise ValidationError("COPY statements are not allowed.")

    # Block pg_ system tables
    if _contains_pg_system_tables(sql):
        raise ValidationError(
            "Access to PostgreSQL system tables (pg_*) is not allowed."
        )

    # Block writes inside CTEs
    if stmt_type == "WITH" and _contains_forbidden_dml_in_cte(sql):
        for word in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "DROP", "CREATE", "ALTER"):
            if word in sql.upper():
                raise ValidationError(
                    f"{word} inside a CTE is not allowed. "
                    "This application is read-only."
                )

    # Append LIMIT if not present
    if "LIMIT" not in sql.upper():
        sql = f"{sql} LIMIT {max_rows}"

    return sql
