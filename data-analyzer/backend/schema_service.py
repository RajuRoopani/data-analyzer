# backend/schema_service.py
from __future__ import annotations
import asyncpg
import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

_INTROSPECT_SQL = """
SELECT
    t.table_name,
    c.column_name,
    c.data_type,
    c.is_nullable,
    MAX(CASE WHEN tc.constraint_type = 'PRIMARY KEY' THEN 'YES' END) AS is_pk,
    MAX(CASE WHEN tc.constraint_type = 'FOREIGN KEY'
        THEN kcu2.table_name || '.' || kcu2.column_name END) AS fk_target
FROM information_schema.tables t
JOIN information_schema.columns c
    ON t.table_name = c.table_name AND t.table_schema = c.table_schema
LEFT JOIN information_schema.key_column_usage kcu
    ON kcu.table_name = c.table_name
    AND kcu.column_name = c.column_name
    AND kcu.table_schema = c.table_schema
LEFT JOIN information_schema.table_constraints tc
    ON tc.constraint_name = kcu.constraint_name
    AND tc.table_schema = kcu.table_schema
LEFT JOIN information_schema.referential_constraints rc
    ON rc.constraint_name = tc.constraint_name
LEFT JOIN information_schema.key_column_usage kcu2
    ON kcu2.constraint_name = rc.unique_constraint_name
WHERE t.table_schema = 'public'
  AND t.table_type = 'BASE TABLE'
GROUP BY t.table_name, c.column_name, c.data_type, c.is_nullable, c.ordinal_position
ORDER BY t.table_name, c.ordinal_position
"""

_SKIP_SAMPLE_FOR = {"id", "uuid", "email", "password", "hash", "token", "key"}
_ROW_COUNT_SQL = "SELECT reltuples::bigint AS row_count FROM pg_class WHERE relname = $1"


@dataclass
class ColumnInfo:
    name: str
    type: str
    pk: bool
    fk: Optional[str]
    nullable: bool


SchemaMap = dict


_schema_cache: SchemaMap = {}


async def load_schema(database_url: str) -> SchemaMap:
    schema: SchemaMap = {}

    conn: asyncpg.Connection = await asyncpg.connect(database_url)
    try:
        rows = await conn.fetch(_INTROSPECT_SQL)
        for row in rows:
            table = row["table_name"]
            if table not in schema:
                schema[table] = {"columns": [], "sample_values": {}, "row_count_estimate": 0}

            schema[table]["columns"].append(
                ColumnInfo(
                    name=row["column_name"],
                    type=row["data_type"],
                    pk=row["is_pk"] == "YES",
                    fk=row["fk_target"],
                    nullable=row["is_nullable"] == "YES",
                )
            )

        for table, info in schema.items():
            for col in info["columns"]:
                if col.type not in ("text", "character varying", "varchar", "USER-DEFINED"):
                    continue
                if any(skip in col.name.lower() for skip in _SKIP_SAMPLE_FOR):
                    continue
                try:
                    safe_table = table.replace('"', '')
                    safe_col = col.name.replace('"', '')
                    sample_rows = await conn.fetch(
                        f'SELECT DISTINCT "{safe_col}"::text AS val FROM "{safe_table}" '
                        f'WHERE "{safe_col}" IS NOT NULL ORDER BY val LIMIT 50'
                    )
                    vals = [r["val"] for r in sample_rows if r["val"]]
                    if len(vals) < 50:
                        info["sample_values"][col.name] = vals
                except Exception as e:
                    logger.debug("Could not fetch sample values for %s.%s: %s", table, col.name, e)

            try:
                count_row = await conn.fetchrow(_ROW_COUNT_SQL, table)
                info["row_count_estimate"] = count_row["row_count"] if count_row else 0
            except Exception:
                info["row_count_estimate"] = 0
    finally:
        await conn.close()

    global _schema_cache
    _schema_cache = schema
    logger.info("Schema loaded: %d tables", len(schema))
    return schema


def get_cached_schema() -> SchemaMap:
    return _schema_cache


def build_prompt_context(schema: SchemaMap) -> str:
    lines = ["## Database Schema\n"]
    for table, info in schema.items():
        row_count = info.get("row_count_estimate", 0)
        lines.append(f"### Table: {table} (~{row_count:,} rows)")
        for col in info["columns"]:
            if not isinstance(col, ColumnInfo):
                col = ColumnInfo(**col) if isinstance(col, dict) else col
            markers = []
            if col.pk:
                markers.append("PK")
            if col.fk:
                markers.append(f"FK\u2192{col.fk}")
            if col.nullable:
                markers.append("nullable")
            marker_str = f" [{', '.join(markers)}]" if markers else ""
            lines.append(f"  - {col.name}: {col.type}{marker_str}")

        sample = info.get("sample_values", {})
        if sample:
            for col_name, vals in sample.items():
                lines.append(f"    (known values for {col_name}: {', '.join(repr(v) for v in vals[:10])})")
        lines.append("")

    return "\n".join(lines)


async def verify_readonly(database_url: str) -> None:
    """
    Startup check: warns if the DB user has write access.

    We only warn (not raise) since demo databases like job_prep_dashboard
    may use a superuser. In production, use a dedicated read-only user.
    """
    conn: asyncpg.Connection = await asyncpg.connect(database_url)
    can_write = False
    try:
        async with conn.transaction():
            try:
                await conn.execute(
                    "CREATE TEMP TABLE _da_readonly_probe_ (x int) ON COMMIT DROP"
                )
                await conn.execute("INSERT INTO _da_readonly_probe_ VALUES (1)")
                can_write = True
            except asyncpg.InsufficientPrivilegeError:
                pass
    finally:
        await conn.close()

    if can_write:
        logger.warning(
            "WARNING: Database user has write access. "
            "For production, use a dedicated read-only PostgreSQL user. "
            "The app still enforces read-only via SQL validation and READ ONLY transactions."
        )
