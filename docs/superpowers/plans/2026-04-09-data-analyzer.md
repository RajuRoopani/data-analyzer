# Natural Language Dashboard Builder — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a standalone web app where a business analyst connects their PostgreSQL database, makes natural language requests, and gets interactive charts — with no SQL knowledge required.

**Architecture:** Single FastAPI backend handles schema introspection, NL-to-SQL via Claude, SQL safety validation, chart classification, and agentic chart spec generation. React frontend renders a two-panel layout (chat + dashboard canvas) using Recharts. Read-only access is enforced at three independent layers: LLM prompt, SQL validator, and read-only DB user enforced at startup.

**Tech Stack:** Python 3.11+, FastAPI, asyncpg, anthropic SDK, sqlparse, APScheduler, React 18, TypeScript, Recharts, Vite

---

## File Map

```
data-analyzer/
├── backend/
│   ├── config.py              # Settings: DATABASE_URL, ANTHROPIC_API_KEY, etc.
│   ├── models.py              # Pydantic request/response models + ChartSpec shape
│   ├── sql_validator.py       # Layer 2 safety: blocks all non-SELECT SQL
│   ├── schema_service.py      # Reads information_schema, builds prompt context
│   ├── nl_to_sql.py           # Claude: NL + schema → {sql, explanation}
│   ├── chart_classifier.py    # Deterministic: data shape → chart type
│   ├── chart_agent.py         # Agentic loop: classify → generate spec → validate → retry
│   ├── main.py                # FastAPI app: POST /query, GET /schema, SSE stream
│   ├── requirements.txt
│   └── tests/
│       ├── test_sql_validator.py
│       ├── test_schema_service.py
│       ├── test_chart_classifier.py
│       └── test_chart_agent.py
├── frontend/
│   ├── src/
│   │   ├── types.ts                        # ChartSpec, DashboardState, Turn, SSEEvent
│   │   ├── App.tsx                         # Root: two-panel layout + wires useDashboard
│   │   ├── hooks/
│   │   │   └── useDashboard.ts             # Session state + SSE client
│   │   └── components/
│   │       ├── ChatPanel.tsx               # Chat input + message history
│   │       ├── DashboardCanvas.tsx         # Grid of ChartTile + export/import buttons
│   │       ├── ChartTile.tsx               # Tile wrapper: Show SQL, Refine, Remove
│   │       ├── ChartRenderer.tsx           # Switches on spec.type → correct Recharts component
│   │       ├── MetricCard.tsx              # Single scalar value display
│   │       ├── LoadingCard.tsx             # Placeholder while request is in-flight
│   │       └── ErrorCard.tsx              # Renders when agent fails
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts
├── .env.example
└── docker-compose.yml
```

---

## Phase 1: Foundation

### Task 1: Backend project setup

**Files:**
- Create: `backend/requirements.txt`
- Create: `backend/config.py`

- [ ] **Step 1: Create requirements.txt**

```
fastapi==0.111.0
uvicorn[standard]==0.29.0
asyncpg==0.29.0
anthropic==0.26.0
sqlparse==0.5.0
apscheduler==3.10.4
python-dotenv==1.0.1
pydantic-settings==2.2.1
httpx==0.27.0
pytest==8.2.0
pytest-asyncio==0.23.6
```

- [ ] **Step 2: Create config.py**

```python
# backend/config.py
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    database_url: str
    anthropic_api_key: str
    max_rows: int = 1000
    log_level: str = "INFO"
    port: int = 8000
    agent_service_url: str = "http://localhost:8001"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

- [ ] **Step 3: Create .env.example**

```env
DATABASE_URL=postgresql://readonly_user:password@localhost:5432/mydb
ANTHROPIC_API_KEY=sk-ant-...
MAX_ROWS=1000
LOG_LEVEL=INFO
PORT=8000
```

- [ ] **Step 4: Verify imports work**

```bash
cd backend
pip install -r requirements.txt
python -c "from config import get_settings; print('OK')"
```

Expected: `OK`

- [ ] **Step 5: Commit**

```bash
git add backend/requirements.txt backend/config.py .env.example
git commit -m "feat: backend project setup with config"
```

---

### Task 2: Pydantic models

**Files:**
- Create: `backend/models.py`

- [ ] **Step 1: Write models.py**

```python
# backend/models.py
from pydantic import BaseModel
from typing import Any, Literal


class Turn(BaseModel):
    """One round of conversation: the user's NL query and the SQL it produced."""
    nl_query: str
    sql: str


class QueryRequest(BaseModel):
    nl_query: str
    conversation_history: list[Turn] = []


class ColumnMeta(BaseModel):
    name: str
    type: str  # postgres data_type string e.g. "integer", "text", "timestamp without time zone"


class QueryResult(BaseModel):
    sql: str
    explanation: str
    rows: list[dict[str, Any]]
    column_metadata: list[ColumnMeta]
    row_count: int
    truncated: bool  # True if rows were capped at MAX_ROWS


class ChartSpec(BaseModel):
    type: Literal[
        "BarChart",
        "HorizontalBarChart",
        "LineChart",
        "PieChart",
        "GroupedBarChart",
        "ScatterPlot",
        "MetricCard",
        "DataTable",
    ]
    title: str
    summary: str  # One-sentence insight from Claude
    data: list[dict[str, Any]]
    # Key mappings (not all chart types use all fields)
    x_key: str | None = None
    y_key: str | None = None
    group_key: str | None = None  # For GroupedBarChart
    value_key: str | None = None  # For MetricCard
    x_label: str | None = None
    y_label: str | None = None
    color: str = "#6c63ff"
    # Debugging context stored on the spec
    sql: str = ""
    row_count: int = 0
    truncated: bool = False


class SSEEvent(BaseModel):
    type: Literal["status", "chart", "clarification", "error"]
    msg: str | None = None       # For status events
    spec: ChartSpec | None = None  # For chart events
    text: str | None = None      # For clarification / error events


class RenderRequest(BaseModel):
    nl_query: str
    sql: str
    rows: list[dict[str, Any]]
    column_metadata: list[ColumnMeta]
    row_count: int
    truncated: bool
```

- [ ] **Step 2: Verify**

```bash
cd backend
python -c "from models import QueryRequest, ChartSpec, SSEEvent; print('OK')"
```

Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add backend/models.py
git commit -m "feat: pydantic models for request/response and chart spec"
```

---

### Task 3: SQL validator — Layer 2 read-only enforcement

**Files:**
- Create: `backend/sql_validator.py`
- Create: `backend/tests/test_sql_validator.py`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_sql_validator.py
import pytest
from sql_validator import validate_sql, ValidationError

# --- SHOULD PASS ---

def test_simple_select_passes():
    validate_sql("SELECT id, name FROM users")

def test_select_with_where_passes():
    validate_sql("SELECT * FROM orders WHERE region = 'North'")

def test_select_with_join_passes():
    validate_sql(
        "SELECT o.id, c.name FROM orders o JOIN customers c ON o.customer_id = c.id"
    )

def test_select_with_group_by_passes():
    validate_sql("SELECT region, SUM(total) FROM orders GROUP BY region")

def test_cte_select_passes():
    validate_sql(
        "WITH ranked AS (SELECT *, ROW_NUMBER() OVER (ORDER BY total DESC) AS rn FROM orders) "
        "SELECT * FROM ranked WHERE rn <= 10"
    )

# --- SHOULD FAIL ---

def test_insert_blocked():
    with pytest.raises(ValidationError, match="INSERT"):
        validate_sql("INSERT INTO orders (total) VALUES (100)")

def test_update_blocked():
    with pytest.raises(ValidationError, match="UPDATE"):
        validate_sql("UPDATE orders SET total = 0 WHERE id = 1")

def test_delete_blocked():
    with pytest.raises(ValidationError, match="DELETE"):
        validate_sql("DELETE FROM orders WHERE id = 1")

def test_drop_blocked():
    with pytest.raises(ValidationError, match="DROP"):
        validate_sql("DROP TABLE orders")

def test_truncate_blocked():
    with pytest.raises(ValidationError, match="TRUNCATE"):
        validate_sql("TRUNCATE TABLE orders")

def test_create_blocked():
    with pytest.raises(ValidationError, match="CREATE"):
        validate_sql("CREATE TABLE foo (x int)")

def test_alter_blocked():
    with pytest.raises(ValidationError, match="ALTER"):
        validate_sql("ALTER TABLE orders ADD COLUMN foo text")

def test_stacked_statements_blocked():
    with pytest.raises(ValidationError, match="multiple"):
        validate_sql("SELECT * FROM orders; DROP TABLE orders")

def test_pg_system_tables_blocked():
    with pytest.raises(ValidationError, match="system"):
        validate_sql("SELECT * FROM pg_user")

def test_copy_blocked():
    with pytest.raises(ValidationError, match="COPY"):
        validate_sql("COPY orders TO '/tmp/out.csv'")

def test_cte_with_insert_blocked():
    with pytest.raises(ValidationError, match="INSERT"):
        validate_sql(
            "WITH ins AS (INSERT INTO orders (total) VALUES (1) RETURNING id) "
            "SELECT * FROM ins"
        )

def test_limit_appended_when_missing():
    sql = validate_sql("SELECT * FROM orders", max_rows=1000)
    assert "LIMIT 1000" in sql.upper()

def test_limit_not_doubled_when_present():
    sql = validate_sql("SELECT * FROM orders LIMIT 50", max_rows=1000)
    assert sql.upper().count("LIMIT") == 1
```

- [ ] **Step 2: Run — verify all fail**

```bash
cd backend
pytest tests/test_sql_validator.py -v 2>&1 | head -20
```

Expected: `ModuleNotFoundError: No module named 'sql_validator'`

- [ ] **Step 3: Implement sql_validator.py**

```python
# backend/sql_validator.py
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
    """Return the first meaningful keyword token (uppercased)."""
    for token in parsed.tokens:
        if token.ttype in (DDL, DML, Keyword):
            return token.normalized.upper()
    return ""


def _contains_pg_system_tables(sql: str) -> bool:
    upper = sql.upper()
    # Match pg_ prefix as a standalone table reference
    import re
    return bool(re.search(r'\bPG_\w+', upper))


def _contains_forbidden_dml_in_cte(sql: str) -> bool:
    """Catch INSERT/UPDATE/DELETE inside WITH ... AS (...) clauses."""
    upper = sql.upper()
    for word in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "DROP", "CREATE", "ALTER"):
        if word in upper:
            return True
    return False


def validate_sql(sql: str, max_rows: int = 1000) -> str:
    """
    Validate that `sql` is a safe, read-only SELECT statement.
    Returns the (possibly LIMIT-appended) SQL on success.
    Raises ValidationError describing the problem on failure.
    """
    sql = sql.strip().rstrip(";")

    # Block stacked statements
    statements = [s for s in sqlparse.parse(sql) if s.get_type() is not None or str(s).strip()]
    real_statements = [s for s in sqlparse.parse(sql) if str(s).strip()]
    if len(real_statements) > 1:
        raise ValidationError(
            "multiple statements are not allowed. Only a single SELECT is permitted."
        )

    parsed = sqlparse.parse(sql)[0]
    stmt_type = _get_statement_type(parsed)

    # Block forbidden statement types
    if stmt_type in _FORBIDDEN_TYPES:
        raise ValidationError(
            f"{stmt_type} statements are not allowed. "
            "This application is read-only."
        )

    # Must be SELECT (or WITH for CTEs that select)
    if stmt_type not in ("SELECT", "WITH", ""):
        raise ValidationError(
            f"{stmt_type} is not allowed. Only SELECT statements are permitted."
        )

    # Block COPY specifically (sometimes not caught by type)
    if "COPY" in sql.upper().split():
        raise ValidationError(
            "COPY statements are not allowed."
        )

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
    upper = sql.upper()
    if "LIMIT" not in upper:
        sql = f"{sql} LIMIT {max_rows}"

    return sql
```

- [ ] **Step 4: Run tests — verify all pass**

```bash
cd backend
pytest tests/test_sql_validator.py -v
```

Expected: all 15 tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/sql_validator.py backend/tests/test_sql_validator.py
git commit -m "feat: sql validator — layer 2 read-only enforcement"
```

---

### Task 4: Schema service — introspection + prompt builder

**Files:**
- Create: `backend/schema_service.py`
- Create: `backend/tests/test_schema_service.py`

- [ ] **Step 1: Write failing tests**

```python
# backend/tests/test_schema_service.py
import pytest
from schema_service import build_prompt_context, SchemaMap, ColumnInfo

def _make_schema() -> SchemaMap:
    return {
        "orders": {
            "columns": [
                ColumnInfo(name="id", type="integer", pk=True, fk=None, nullable=False),
                ColumnInfo(name="customer_id", type="integer", pk=False, fk="customers.id", nullable=False),
                ColumnInfo(name="region", type="text", pk=False, fk=None, nullable=True),
                ColumnInfo(name="total", type="numeric", pk=False, fk=None, nullable=True),
                ColumnInfo(name="created_at", type="timestamp without time zone", pk=False, fk=None, nullable=True),
            ],
            "sample_values": {"region": ["North", "South", "East", "West"]},
            "row_count_estimate": 142000,
        },
        "customers": {
            "columns": [
                ColumnInfo(name="id", type="integer", pk=True, fk=None, nullable=False),
                ColumnInfo(name="name", type="text", pk=False, fk=None, nullable=False),
            ],
            "sample_values": {},
            "row_count_estimate": 5000,
        },
    }

def test_prompt_context_includes_table_names():
    ctx = build_prompt_context(_make_schema())
    assert "orders" in ctx
    assert "customers" in ctx

def test_prompt_context_includes_column_names():
    ctx = build_prompt_context(_make_schema())
    assert "region" in ctx
    assert "total" in ctx
    assert "created_at" in ctx

def test_prompt_context_includes_sample_values():
    ctx = build_prompt_context(_make_schema())
    assert "North" in ctx

def test_prompt_context_includes_pk_marker():
    ctx = build_prompt_context(_make_schema())
    assert "PK" in ctx

def test_prompt_context_includes_fk_reference():
    ctx = build_prompt_context(_make_schema())
    assert "customers.id" in ctx

def test_prompt_context_includes_row_count():
    ctx = build_prompt_context(_make_schema())
    assert "142000" in ctx or "142,000" in ctx
```

- [ ] **Step 2: Run — verify fail**

```bash
cd backend
pytest tests/test_schema_service.py -v 2>&1 | head -5
```

Expected: `ModuleNotFoundError: No module named 'schema_service'`

- [ ] **Step 3: Implement schema_service.py**

```python
# backend/schema_service.py
import asyncpg
import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

_INTROSPECT_SQL = """
SELECT
    t.table_name,
    c.column_name,
    c.data_type,
    c.is_nullable,
    MAX(CASE WHEN tc.constraint_type = 'PRIMARY KEY' THEN 'YES' END) AS is_pk,
    MAX(CASE WHEN tc.constraint_type = 'FOREIGN KEY' THEN kcu2.table_name || '.' || kcu2.column_name END) AS fk_target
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

_SAMPLE_VALUES_SQL = """
SELECT DISTINCT {col}::text AS val
FROM {table}
WHERE {col} IS NOT NULL
ORDER BY val
LIMIT 50
"""

_ROW_COUNT_SQL = "SELECT reltuples::bigint AS row_count FROM pg_class WHERE relname = $1"

_HIGH_CARDINALITY_TYPES = {"uuid", "text", "character varying", "varchar"}
_SKIP_SAMPLE_FOR = {"id", "uuid", "email", "password", "hash", "token", "key"}


@dataclass
class ColumnInfo:
    name: str
    type: str
    pk: bool
    fk: str | None  # e.g. "customers.id" or None
    nullable: bool


TableSchema = dict[str, Any]  # {"columns": [...], "sample_values": {...}, "row_count_estimate": int}
SchemaMap = dict[str, TableSchema]

# Module-level cache — refreshed daily by APScheduler
_schema_cache: SchemaMap = {}


async def load_schema(pool: asyncpg.Pool) -> SchemaMap:
    """Read information_schema and build the schema map. Stores result in module cache."""
    schema: SchemaMap = {}

    rows = await pool.fetch(_INTROSPECT_SQL)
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

    # Fetch sample values for low-cardinality text columns
    for table, info in schema.items():
        for col in info["columns"]:
            if col.type not in ("text", "character varying", "varchar", "USER-DEFINED"):
                continue
            if any(skip in col.name.lower() for skip in _SKIP_SAMPLE_FOR):
                continue
            try:
                safe_table = table.replace('"', '')
                safe_col = col.name.replace('"', '')
                sample_rows = await pool.fetch(
                    f'SELECT DISTINCT "{safe_col}"::text AS val FROM "{safe_table}" '
                    f'WHERE "{safe_col}" IS NOT NULL ORDER BY val LIMIT 50'
                )
                vals = [r["val"] for r in sample_rows if r["val"]]
                if len(vals) < 50:  # Low cardinality — include
                    info["sample_values"][col.name] = vals
            except Exception as e:
                logger.debug("Could not fetch sample values for %s.%s: %s", table, col.name, e)

        # Row count estimate
        try:
            count_row = await pool.fetchrow(_ROW_COUNT_SQL, table)
            info["row_count_estimate"] = count_row["row_count"] if count_row else 0
        except Exception:
            info["row_count_estimate"] = 0

    global _schema_cache
    _schema_cache = schema
    logger.info("Schema loaded: %d tables", len(schema))
    return schema


def get_cached_schema() -> SchemaMap:
    return _schema_cache


def build_prompt_context(schema: SchemaMap) -> str:
    """
    Produce a compact text block describing the schema for injection into Claude prompts.
    Format is readable prose + table, not raw SQL.
    """
    lines = ["## Database Schema\n"]
    for table, info in schema.items():
        row_count = info.get("row_count_estimate", 0)
        lines.append(f"### Table: {table} (~{row_count:,} rows)")
        for col in info["columns"]:
            col_info = ColumnInfo(**col.__dict__) if not isinstance(col, ColumnInfo) else col
            markers = []
            if col_info.pk:
                markers.append("PK")
            if col_info.fk:
                markers.append(f"FK→{col_info.fk}")
            if col_info.nullable:
                markers.append("nullable")
            marker_str = f" [{', '.join(markers)}]" if markers else ""
            lines.append(f"  - {col_info.name}: {col_info.type}{marker_str}")

        sample = info.get("sample_values", {})
        if sample:
            for col_name, vals in sample.items():
                lines.append(f"    (known values for {col_name}: {', '.join(repr(v) for v in vals[:10])})")
        lines.append("")

    return "\n".join(lines)
```

- [ ] **Step 4: Run tests**

```bash
cd backend
pytest tests/test_schema_service.py -v
```

Expected: all 6 tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/schema_service.py backend/tests/test_schema_service.py
git commit -m "feat: schema service — introspection and prompt builder"
```

---

### Task 5: Read-only startup check — Layer 3 enforcement

**Files:**
- Modify: `backend/schema_service.py` — add `verify_readonly()`
- Create: `backend/tests/test_readonly_check.py`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_readonly_check.py
import pytest
import asyncpg
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from schema_service import verify_readonly


@pytest.mark.asyncio
async def test_verify_readonly_passes_when_user_cannot_write():
    """verify_readonly should not raise when the DB user has no write access."""
    mock_conn = AsyncMock()
    mock_tr = AsyncMock()
    mock_conn.transaction.return_value.__aenter__ = AsyncMock(return_value=mock_tr)
    mock_conn.transaction.return_value.__aexit__ = AsyncMock(return_value=None)
    # Simulate InsufficientPrivilegeError on CREATE TEMP TABLE
    mock_conn.execute = AsyncMock(
        side_effect=asyncpg.InsufficientPrivilegeError("permission denied")
    )

    mock_pool = AsyncMock()
    mock_pool.acquire.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
    mock_pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)

    # Should not raise
    await verify_readonly(mock_pool)


@pytest.mark.asyncio
async def test_verify_readonly_raises_when_user_can_write():
    """verify_readonly should raise RuntimeError when the DB user has write access."""
    mock_conn = AsyncMock()
    mock_conn.transaction.return_value.__aenter__ = AsyncMock(return_value=AsyncMock())
    mock_conn.transaction.return_value.__aexit__ = AsyncMock(return_value=None)
    # Simulate successful write (no exception)
    mock_conn.execute = AsyncMock(return_value=None)

    mock_pool = AsyncMock()
    mock_pool.acquire.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
    mock_pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)

    with pytest.raises(RuntimeError, match="read-only"):
        await verify_readonly(mock_pool)
```

- [ ] **Step 2: Run — verify fail**

```bash
cd backend
pytest tests/test_readonly_check.py -v 2>&1 | head -5
```

Expected: `ImportError: cannot import name 'verify_readonly'`

- [ ] **Step 3: Add verify_readonly to schema_service.py**

Add this function at the bottom of `backend/schema_service.py`:

```python
async def verify_readonly(pool: asyncpg.Pool) -> None:
    """
    Startup check: verify the connected DB user cannot write.
    Raises RuntimeError if the user has write access — server must not start.
    """
    can_write = False
    async with pool.acquire() as conn:
        async with conn.transaction():
            try:
                await conn.execute(
                    "CREATE TEMP TABLE _da_readonly_probe_ (x int) ON COMMIT DROP"
                )
                await conn.execute("INSERT INTO _da_readonly_probe_ VALUES (1)")
                # If we reach here, the user can write
                can_write = True
            except asyncpg.InsufficientPrivilegeError:
                pass  # Expected — user is correctly read-only

    if can_write:
        raise RuntimeError(
            "FATAL: DATABASE_URL must connect as a read-only PostgreSQL user. "
            "The current user has write access, which is not permitted. "
            "See .env.example for read-only user setup instructions."
        )
```

- [ ] **Step 4: Run tests**

```bash
cd backend
pytest tests/test_readonly_check.py -v
```

Expected: 2 tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/schema_service.py backend/tests/test_readonly_check.py
git commit -m "feat: startup verify_readonly check — layer 3 enforcement"
```

---

### Task 6: NL-to-SQL service

**Files:**
- Create: `backend/nl_to_sql.py`

- [ ] **Step 1: Implement nl_to_sql.py**

```python
# backend/nl_to_sql.py
import json
import logging
from anthropic import AsyncAnthropic
from models import Turn, ColumnMeta
from schema_service import SchemaMap, build_prompt_context
from sql_validator import validate_sql, ValidationError
from config import get_settings

logger = logging.getLogger(__name__)

_WRITE_INTENT_WORDS = {
    "delete", "remove", "drop", "truncate", "update", "modify", "change",
    "insert", "add a row", "create a table", "alter", "clear all",
}

_SYSTEM_PROMPT_TEMPLATE = """\
You are a PostgreSQL SQL expert helping a business analyst visualize their data.

RULES — READ ALL BEFORE GENERATING:
1. You may ONLY generate SELECT statements. NEVER generate INSERT, UPDATE, DELETE,
   DROP, CREATE, ALTER, TRUNCATE, GRANT, REVOKE, COPY, or any other write operation.
2. If the user's request would require modifying data, respond with:
   {{"clarification": "This app is read-only — it can only visualize your data, not change it."}}
3. If the request is ambiguous (e.g., a column name exists in multiple tables), respond with:
   {{"clarification": "Did you mean X or Y? Please clarify."}}
4. Never hallucinate column names or table names. Only use what is in the schema below.
5. Always qualify column names with the table name or alias when joining.

OUTPUT FORMAT — respond with ONLY valid JSON, no prose, no markdown:
For a successful query:
  {{"sql": "SELECT ...", "explanation": "One sentence describing what this query returns."}}
For ambiguity or write intent:
  {{"clarification": "Your clarifying question or refusal message."}}

{schema_context}
"""


def _is_write_intent(nl_query: str) -> bool:
    lower = nl_query.lower()
    return any(word in lower for word in _WRITE_INTENT_WORDS)


def _build_messages(
    nl_query: str,
    conversation_history: list[Turn],
) -> list[dict]:
    messages = []
    # Include last 5 turns for follow-up context
    for turn in conversation_history[-5:]:
        messages.append({"role": "user", "content": turn.nl_query})
        messages.append({"role": "assistant", "content": json.dumps({"sql": turn.sql, "explanation": ""})})
    messages.append({"role": "user", "content": nl_query})
    return messages


async def generate_sql(
    nl_query: str,
    conversation_history: list[Turn],
    schema: SchemaMap,
    max_rows: int = 1000,
    max_retries: int = 2,
) -> dict:
    """
    Convert nl_query to validated SQL.
    Returns {"sql": str, "explanation": str} or {"clarification": str}.
    """
    settings = get_settings()
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)

    # Fast-path: detect write intent before calling LLM
    if _is_write_intent(nl_query):
        return {"clarification": "This app is read-only — it can only visualize your data, not change it."}

    system = _SYSTEM_PROMPT_TEMPLATE.format(
        schema_context=build_prompt_context(schema)
    )
    messages = _build_messages(nl_query, conversation_history)

    last_error: str | None = None
    for attempt in range(max_retries + 1):
        if last_error:
            # Inject validation error for retry
            messages = messages[:-1]  # Remove last user message
            messages.append({
                "role": "user",
                "content": (
                    f"{nl_query}\n\n"
                    f"[Previous attempt failed validation: {last_error}. "
                    f"Please generate a corrected SELECT-only query.]"
                ),
            })

        response = await client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1024,
            system=system,
            messages=messages,
        )

        raw = response.content[0].text.strip()
        logger.debug("NL-to-SQL raw response (attempt %d): %s", attempt + 1, raw)

        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            last_error = f"Response was not valid JSON: {raw[:100]}"
            continue

        if "clarification" in parsed:
            return parsed

        if "sql" not in parsed:
            last_error = "Response missing 'sql' field"
            continue

        try:
            safe_sql = validate_sql(parsed["sql"], max_rows=max_rows)
            return {"sql": safe_sql, "explanation": parsed.get("explanation", "")}
        except ValidationError as e:
            last_error = str(e)
            logger.warning("SQL validation failed (attempt %d): %s", attempt + 1, e)

    return {
        "clarification": (
            f"I couldn't generate a safe query for this request after {max_retries + 1} attempts. "
            f"Last error: {last_error}"
        )
    }
```

- [ ] **Step 2: Verify import**

```bash
cd backend
python -c "from nl_to_sql import generate_sql; print('OK')"
```

Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add backend/nl_to_sql.py
git commit -m "feat: nl-to-sql service with claude and retry on validation failure"
```

---

### Task 7: Query executor

**Files:**
- Create: `backend/query_executor.py`

- [ ] **Step 1: Implement query_executor.py**

```python
# backend/query_executor.py
import asyncpg
import logging
from models import ColumnMeta, QueryResult

logger = logging.getLogger(__name__)

# Map postgres data_type to simplified type for classifier
_PG_TYPE_MAP = {
    "integer": "integer",
    "bigint": "integer",
    "smallint": "integer",
    "numeric": "numeric",
    "real": "numeric",
    "double precision": "numeric",
    "decimal": "numeric",
    "text": "text",
    "character varying": "text",
    "varchar": "text",
    "char": "text",
    "boolean": "boolean",
    "date": "date",
    "timestamp without time zone": "timestamp",
    "timestamp with time zone": "timestamp",
    "time without time zone": "time",
    "uuid": "text",
    "json": "text",
    "jsonb": "text",
}


async def execute_query(
    pool: asyncpg.Pool,
    sql: str,
    max_rows: int = 1000,
) -> QueryResult:
    """
    Execute a pre-validated SELECT query and return structured results.
    sql must already be validated by validate_sql().
    """
    async with pool.acquire() as conn:
        # Extra safety: set session to read-only at the transaction level
        await conn.execute("SET TRANSACTION READ ONLY")
        records = await conn.fetch(sql)

    if not records:
        return QueryResult(
            sql=sql,
            explanation="",
            rows=[],
            column_metadata=[],
            row_count=0,
            truncated=False,
        )

    # Infer column types from actual values (reliable across asyncpg versions)
    def _infer_type(value) -> str:
        import decimal, datetime
        if isinstance(value, bool):
            return "boolean"
        if isinstance(value, int):
            return "integer"
        if isinstance(value, (float, decimal.Decimal)):
            return "numeric"
        if isinstance(value, datetime.datetime):
            return "timestamp"
        if isinstance(value, datetime.date):
            return "date"
        if isinstance(value, datetime.time):
            return "time"
        return "text"

    first = dict(records[0])
    col_metadata = [
        ColumnMeta(name=key, type=_infer_type(first.get(key)))
        for key in records[0].keys()
    ]

    # Convert to plain dicts (asyncpg Record → dict)
    rows = [dict(r) for r in records]
    truncated = len(rows) >= max_rows

    # Coerce non-serializable types (Decimal, date, datetime) to strings/floats
    import decimal
    import datetime
    def coerce(v):
        if isinstance(v, decimal.Decimal):
            return float(v)
        if isinstance(v, (datetime.date, datetime.datetime, datetime.time)):
            return v.isoformat()
        return v

    rows = [{k: coerce(v) for k, v in row.items()} for row in rows]

    logger.info("Query returned %d rows (truncated=%s)", len(rows), truncated)

    return QueryResult(
        sql=sql,
        explanation="",
        rows=rows,
        column_metadata=col_metadata,
        row_count=len(rows),
        truncated=truncated,
    )
```

- [ ] **Step 2: Verify import**

```bash
cd backend
python -c "from query_executor import execute_query; print('OK')"
```

Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add backend/query_executor.py
git commit -m "feat: query executor with read-only transaction and type coercion"
```

---

### Task 8: Chart classifier — deterministic type selection

**Files:**
- Create: `backend/chart_classifier.py`
- Create: `backend/tests/test_chart_classifier.py`

- [ ] **Step 1: Write failing tests**

```python
# backend/tests/test_chart_classifier.py
import pytest
from models import ColumnMeta
from chart_classifier import classify_chart

def cols(*specs) -> list[ColumnMeta]:
    """Helper: specs are (name, type) tuples."""
    return [ColumnMeta(name=n, type=t) for n, t in specs]

def rows_with(col_name: str, values: list) -> list[dict]:
    return [{col_name: v} for v in values]

def test_single_numeric_single_row_is_metric_card():
    result = classify_chart(
        rows=[{"total": 24891}],
        columns=cols(("total", "numeric")),
        nl_query="what is total revenue",
    )
    assert result == "MetricCard"

def test_timestamp_plus_numeric_is_line_chart():
    result = classify_chart(
        rows=[{"day": "2024-01-01", "revenue": 100}] * 5,
        columns=cols(("day", "timestamp"), ("revenue", "numeric")),
        nl_query="show revenue over time",
    )
    assert result == "LineChart"

def test_date_plus_numeric_is_line_chart():
    result = classify_chart(
        rows=[{"day": "2024-01-01", "revenue": 100}] * 5,
        columns=cols(("day", "date"), ("revenue", "numeric")),
        nl_query="daily revenue",
    )
    assert result == "LineChart"

def test_low_cardinality_categorical_plus_numeric_is_bar():
    result = classify_chart(
        rows=[{"region": r, "total": i * 10} for i, r in enumerate(["North", "South", "East", "West"])],
        columns=cols(("region", "text"), ("total", "numeric")),
        nl_query="revenue by region",
    )
    assert result == "BarChart"

def test_high_cardinality_categorical_plus_numeric_is_horizontal_bar():
    result = classify_chart(
        rows=[{"customer": f"Customer {i}", "total": i * 10} for i in range(25)],
        columns=cols(("customer", "text"), ("total", "numeric")),
        nl_query="top customers by revenue",
    )
    assert result == "HorizontalBarChart"

def test_proportion_keywords_with_few_categories_is_pie():
    result = classify_chart(
        rows=[{"category": c, "pct": v} for c, v in [("A", 40), ("B", 35), ("C", 25)]],
        columns=cols(("category", "text"), ("pct", "numeric")),
        nl_query="show breakdown of revenue by category",
    )
    assert result == "PieChart"

def test_two_categoricals_plus_numeric_is_grouped_bar():
    result = classify_chart(
        rows=[{"region": "North", "category": "Electronics", "total": 100}] * 4,
        columns=cols(("region", "text"), ("category", "text"), ("total", "numeric")),
        nl_query="revenue by region and category",
    )
    assert result == "GroupedBarChart"

def test_two_numerics_is_scatter():
    result = classify_chart(
        rows=[{"price": 10, "quantity": 5}] * 5,
        columns=cols(("price", "numeric"), ("quantity", "numeric")),
        nl_query="price vs quantity",
    )
    assert result == "ScatterPlot"

def test_fallback_is_datatable():
    result = classify_chart(
        rows=[{"a": 1, "b": 2, "c": 3, "d": 4}] * 3,
        columns=cols(("a", "text"), ("b", "text"), ("c", "numeric"), ("d", "numeric")),
        nl_query="show everything",
    )
    assert result == "DataTable"
```

- [ ] **Step 2: Run — verify fail**

```bash
cd backend
pytest tests/test_chart_classifier.py -v 2>&1 | head -5
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement chart_classifier.py**

```python
# backend/chart_classifier.py
from models import ColumnMeta

_PIE_KEYWORDS = {"proportion", "share", "breakdown", "percentage", "percent", "distribution"}
_DATE_TYPES = {"date", "timestamp", "time"}
_NUMERIC_TYPES = {"integer", "numeric", "float", "double"}


def _is_numeric(col: ColumnMeta) -> bool:
    return col.type in _NUMERIC_TYPES

def _is_date(col: ColumnMeta) -> bool:
    return col.type in _DATE_TYPES

def _is_text(col: ColumnMeta) -> bool:
    return col.type in ("text", "varchar", "char", "boolean")

def _cardinality(col: ColumnMeta, rows: list[dict]) -> int:
    return len({row.get(col.name) for row in rows if row.get(col.name) is not None})

def _has_pie_keywords(nl_query: str) -> bool:
    lower = nl_query.lower()
    return any(kw in lower for kw in _PIE_KEYWORDS)


def classify_chart(
    rows: list[dict],
    columns: list[ColumnMeta],
    nl_query: str,
) -> str:
    """
    Deterministically choose the best chart type for the given result shape.
    No LLM call — purely based on column types, row count, and cardinality.
    """
    if not rows or not columns:
        return "DataTable"

    numeric_cols = [c for c in columns if _is_numeric(c)]
    date_cols = [c for c in columns if _is_date(c)]
    text_cols = [c for c in columns if _is_text(c)]

    # MetricCard: single row, single numeric
    if len(rows) == 1 and len(numeric_cols) == 1 and len(columns) <= 2:
        return "MetricCard"

    # LineChart: one date/timestamp + one numeric
    if len(date_cols) == 1 and len(numeric_cols) == 1 and len(text_cols) == 0:
        return "LineChart"

    # Two numerics → ScatterPlot
    if len(numeric_cols) == 2 and len(text_cols) == 0 and len(date_cols) == 0:
        return "ScatterPlot"

    # One text + one numeric
    if len(text_cols) == 1 and len(numeric_cols) == 1 and len(date_cols) == 0:
        cat_col = text_cols[0]
        cardinality = _cardinality(cat_col, rows)

        # PieChart: few categories + user asked for proportion/breakdown
        if cardinality <= 6 and _has_pie_keywords(nl_query):
            return "PieChart"

        # HorizontalBarChart: many categories
        if cardinality > 20:
            return "HorizontalBarChart"

        # BarChart: few categories
        return "BarChart"

    # Two text cols + one numeric → GroupedBarChart
    if len(text_cols) == 2 and len(numeric_cols) == 1:
        return "GroupedBarChart"

    # One date + one text + one numeric → LineChart (grouped by text)
    if len(date_cols) == 1 and len(text_cols) == 1 and len(numeric_cols) == 1:
        return "LineChart"

    return "DataTable"
```

- [ ] **Step 4: Run tests**

```bash
cd backend
pytest tests/test_chart_classifier.py -v
```

Expected: all 9 tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/chart_classifier.py backend/tests/test_chart_classifier.py
git commit -m "feat: deterministic chart classifier — no llm"
```

---

### Task 9: Chart agent — agentic loop

**Files:**
- Create: `backend/chart_agent.py`
- Create: `backend/tests/test_chart_agent.py`

- [ ] **Step 1: Write failing tests**

```python
# backend/tests/test_chart_agent.py
import pytest
import json
from unittest.mock import AsyncMock, MagicMock, patch
from models import ColumnMeta, ChartSpec, RenderRequest
from chart_agent import validate_spec, generate_spec


def _make_request(chart_type="BarChart") -> RenderRequest:
    return RenderRequest(
        nl_query="show revenue by region",
        sql="SELECT region, SUM(total) as revenue FROM orders GROUP BY region",
        rows=[
            {"region": "North", "revenue": 100},
            {"region": "South", "revenue": 200},
        ],
        column_metadata=[
            ColumnMeta(name="region", type="text"),
            ColumnMeta(name="revenue", type="numeric"),
        ],
        row_count=2,
        truncated=False,
    )


# --- validate_spec tests ---

def test_valid_bar_chart_spec_passes():
    spec = ChartSpec(
        type="BarChart",
        title="Revenue by Region",
        summary="North leads",
        data=[{"region": "North", "revenue": 100}],
        x_key="region",
        y_key="revenue",
    )
    errors = validate_spec(spec)
    assert errors == []

def test_missing_x_key_fails():
    spec = ChartSpec(
        type="BarChart",
        title="Revenue by Region",
        summary="North leads",
        data=[{"region": "North", "revenue": 100}],
        x_key=None,
        y_key="revenue",
    )
    errors = validate_spec(spec)
    assert any("x_key" in e for e in errors)

def test_x_key_not_in_data_fails():
    spec = ChartSpec(
        type="BarChart",
        title="Revenue by Region",
        summary="North leads",
        data=[{"region": "North", "revenue": 100}],
        x_key="nonexistent_col",
        y_key="revenue",
    )
    errors = validate_spec(spec)
    assert any("nonexistent_col" in e for e in errors)

def test_empty_data_fails():
    spec = ChartSpec(
        type="BarChart",
        title="Revenue by Region",
        summary="No data",
        data=[],
        x_key="region",
        y_key="revenue",
    )
    errors = validate_spec(spec)
    assert any("empty" in e.lower() for e in errors)

def test_metric_card_needs_value_key():
    spec = ChartSpec(
        type="MetricCard",
        title="Total Revenue",
        summary="$500",
        data=[{"total": 500}],
        value_key=None,
    )
    errors = validate_spec(spec)
    assert any("value_key" in e for e in errors)

def test_data_table_always_valid():
    spec = ChartSpec(
        type="DataTable",
        title="All Orders",
        summary="Raw data",
        data=[{"id": 1, "region": "North"}],
    )
    errors = validate_spec(spec)
    assert errors == []
```

- [ ] **Step 2: Run — verify fail**

```bash
cd backend
pytest tests/test_chart_agent.py::test_valid_bar_chart_spec_passes -v 2>&1 | head -5
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement chart_agent.py**

```python
# backend/chart_agent.py
import json
import logging
from typing import AsyncIterator
from anthropic import AsyncAnthropic
from models import ChartSpec, RenderRequest, SSEEvent, ColumnMeta
from chart_classifier import classify_chart
from config import get_settings

logger = logging.getLogger(__name__)


def validate_spec(spec: ChartSpec) -> list[str]:
    """
    Deterministic validation of a chart spec.
    Returns a list of error strings (empty = valid).
    """
    errors = []
    data_keys = set(spec.data[0].keys()) if spec.data else set()

    if not spec.data:
        errors.append("data array is empty")
        return errors  # No point checking keys

    if not spec.title or not spec.title.strip():
        errors.append("title is missing or empty")

    if not spec.summary or not spec.summary.strip():
        errors.append("summary is missing or empty")

    # DataTable has no key requirements
    if spec.type == "DataTable":
        return errors

    # MetricCard needs value_key
    if spec.type == "MetricCard":
        if not spec.value_key:
            errors.append("value_key is required for MetricCard")
        elif spec.value_key not in data_keys:
            errors.append(f"value_key '{spec.value_key}' not found in data columns: {list(data_keys)}")
        return errors

    # ScatterPlot needs x_key and y_key (both numeric)
    if spec.type == "ScatterPlot":
        for key_field, key_name in [("x_key", spec.x_key), ("y_key", spec.y_key)]:
            if not key_name:
                errors.append(f"{key_field} is required for ScatterPlot")
            elif key_name not in data_keys:
                errors.append(f"{key_field} '{key_name}' not found in data columns: {list(data_keys)}")
        return errors

    # All other chart types need x_key and y_key
    if not spec.x_key:
        errors.append("x_key is required")
    elif spec.x_key not in data_keys:
        errors.append(f"x_key '{spec.x_key}' not found in data columns: {list(data_keys)}")

    if not spec.y_key:
        errors.append("y_key is required")
    elif spec.y_key not in data_keys:
        errors.append(f"y_key '{spec.y_key}' not found in data columns: {list(data_keys)}")

    # GroupedBarChart also needs group_key
    if spec.type == "GroupedBarChart":
        if not spec.group_key:
            errors.append("group_key is required for GroupedBarChart")
        elif spec.group_key not in data_keys:
            errors.append(f"group_key '{spec.group_key}' not found in data columns: {list(data_keys)}")

    return errors


_SPEC_SYSTEM = """\
You are a data visualization expert. Given query results and the chart type,
generate a Recharts-compatible chart specification as JSON.

OUTPUT FORMAT — respond with ONLY valid JSON matching this schema exactly:
{{
  "type": "<chart type>",
  "title": "<descriptive title based on the query>",
  "summary": "<one sentence insight about the data>",
  "x_key": "<column name for x-axis, or null if not applicable>",
  "y_key": "<column name for y-axis, or null if not applicable>",
  "group_key": "<column name for grouping in GroupedBarChart, or null>",
  "value_key": "<column name for MetricCard value, or null>",
  "x_label": "<human-readable x-axis label>",
  "y_label": "<human-readable y-axis label>",
  "color": "#6c63ff"
}}

Rules:
- x_key, y_key, group_key, value_key MUST be exact column names from the data provided.
- title must describe what the data shows, using the original query as context.
- summary must be one sentence describing the most interesting insight in the data.
- Do not add fields not listed above.
"""


async def generate_spec(request: RenderRequest) -> AsyncIterator[SSEEvent]:
    """
    Agentic loop: classify → generate spec → validate → retry up to 3 times.
    Yields SSEEvent objects for streaming.
    """
    settings = get_settings()
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)

    # Step 1: classify
    yield SSEEvent(type="status", msg="Analyzing data shape…")
    chart_type = classify_chart(
        rows=request.rows,
        columns=request.column_metadata,
        nl_query=request.nl_query,
    )
    yield SSEEvent(type="status", msg=f"Building {chart_type}…")

    col_names = [c.name for c in request.column_metadata]
    data_preview = request.rows[:5]  # Don't send all rows to LLM

    user_content = (
        f"Original query: {request.nl_query}\n"
        f"Chart type to generate: {chart_type}\n"
        f"Column names: {col_names}\n"
        f"Sample data (first 5 rows): {json.dumps(data_preview)}\n"
        f"Total rows: {request.row_count}"
    )

    last_errors: list[str] = []
    for attempt in range(3):
        if last_errors:
            yield SSEEvent(type="status", msg=f"Correcting spec (attempt {attempt + 1})…")
            correction = (
                f"{user_content}\n\n"
                f"Previous attempt had these validation errors: {last_errors}\n"
                f"Please fix them and regenerate the spec."
            )
            messages = [{"role": "user", "content": correction}]
        else:
            messages = [{"role": "user", "content": user_content}]

        response = await client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1024,
            system=_SPEC_SYSTEM,
            messages=messages,
        )

        raw = response.content[0].text.strip()
        logger.debug("Chart agent raw response (attempt %d): %s", attempt + 1, raw)

        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            last_errors = [f"Response was not valid JSON: {raw[:100]}"]
            continue

        # Force the chart type to the one we classified (don't let LLM override)
        parsed["type"] = chart_type
        parsed["data"] = request.rows
        parsed["sql"] = request.sql
        parsed["row_count"] = request.row_count
        parsed["truncated"] = request.truncated

        try:
            spec = ChartSpec(**parsed)
        except Exception as e:
            last_errors = [f"Could not parse spec: {e}"]
            continue

        yield SSEEvent(type="status", msg="Validating…")
        errors = validate_spec(spec)
        if not errors:
            yield SSEEvent(type="chart", spec=spec)
            return

        last_errors = errors
        logger.warning("Spec validation failed (attempt %d): %s", attempt + 1, errors)

    # All retries exhausted — fall back to DataTable
    logger.error("Chart agent failed after 3 retries, falling back to DataTable")
    fallback = ChartSpec(
        type="DataTable",
        title=f"Results: {request.nl_query}",
        summary="Could not generate a chart — showing raw data instead.",
        data=request.rows,
        sql=request.sql,
        row_count=request.row_count,
        truncated=request.truncated,
    )
    yield SSEEvent(type="chart", spec=fallback)
```

- [ ] **Step 4: Run tests**

```bash
cd backend
pytest tests/test_chart_agent.py -v
```

Expected: all 6 tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/chart_agent.py backend/tests/test_chart_agent.py
git commit -m "feat: chart agent agentic loop with spec validation and retry"
```

---

### Task 10: FastAPI main app

**Files:**
- Create: `backend/main.py`

- [ ] **Step 1: Implement main.py**

```python
# backend/main.py
import asyncio
import asyncpg
import json
import logging
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from config import get_settings
from models import QueryRequest, RenderRequest, SSEEvent
from schema_service import load_schema, get_cached_schema, verify_readonly
from nl_to_sql import generate_sql
from query_executor import execute_query
from chart_agent import generate_spec

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_pool: asyncpg.Pool | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    global _pool

    logger.info("Connecting to PostgreSQL…")
    _pool = await asyncpg.create_pool(settings.database_url, min_size=2, max_size=10)

    logger.info("Verifying read-only access…")
    await verify_readonly(_pool)  # Raises RuntimeError if user can write

    logger.info("Loading schema…")
    await load_schema(_pool)

    logger.info("Backend ready")
    yield

    await _pool.close()


app = FastAPI(title="Data Analyzer", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


async def _event_stream(request: QueryRequest, trace_id: str) -> AsyncIterator[str]:
    settings = get_settings()
    schema = get_cached_schema()

    def emit(event: SSEEvent) -> str:
        return f"data: {event.model_dump_json()}\n\n"

    yield emit(SSEEvent(type="status", msg="Analyzing request…"))

    # NL → SQL
    result = await generate_sql(
        nl_query=request.nl_query,
        conversation_history=request.conversation_history,
        schema=schema,
        max_rows=settings.max_rows,
    )

    if "clarification" in result:
        yield emit(SSEEvent(type="clarification", text=result["clarification"]))
        return

    yield emit(SSEEvent(type="status", msg="Running query…"))

    # Execute
    query_result = await execute_query(_pool, result["sql"], max_rows=settings.max_rows)
    query_result.sql = result["sql"]
    query_result.explanation = result.get("explanation", "")

    if not query_result.rows:
        yield emit(SSEEvent(
            type="clarification",
            text="No data found. The query ran successfully but returned no results.",
        ))
        return

    # Build render request and stream through agent
    render_req = RenderRequest(
        nl_query=request.nl_query,
        sql=result["sql"],
        rows=query_result.rows,
        column_metadata=query_result.column_metadata,
        row_count=query_result.row_count,
        truncated=query_result.truncated,
    )

    async for event in generate_spec(render_req):
        yield emit(event)


@app.post("/query")
async def query(request: QueryRequest):
    trace_id = str(uuid.uuid4())[:8]
    logger.info("[%s] NL query: %s", trace_id, request.nl_query)

    return StreamingResponse(
        _event_stream(request, trace_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Trace-Id": trace_id,
        },
    )


@app.get("/schema")
async def get_schema():
    """Return the cached schema map for inspection."""
    schema = get_cached_schema()
    if not schema:
        raise HTTPException(status_code=503, detail="Schema not loaded yet")
    # Serialize ColumnInfo dataclasses to dicts
    import dataclasses
    return {
        table: {
            **{k: v for k, v in info.items() if k != "columns"},
            "columns": [
                dataclasses.asdict(c) if dataclasses.is_dataclass(c) else c
                for c in info["columns"]
            ],
        }
        for table, info in schema.items()
    }


@app.get("/health")
async def health():
    return {"status": "ok", "tables": len(get_cached_schema())}
```

- [ ] **Step 2: Verify app starts (without real DB)**

```bash
cd backend
python -c "from main import app; print('App created OK')"
```

Expected: `App created OK`

- [ ] **Step 3: Commit**

```bash
git add backend/main.py
git commit -m "feat: fastapi app with sse streaming query endpoint and schema inspector"
```

---

## Phase 2: Frontend

### Task 11: Frontend project setup + TypeScript types

**Files:**
- Create: `frontend/package.json`
- Create: `frontend/tsconfig.json`
- Create: `frontend/vite.config.ts`
- Create: `frontend/index.html`
- Create: `frontend/src/types.ts`

- [ ] **Step 1: Scaffold with Vite**

```bash
cd data-analyzer
npm create vite@latest frontend -- --template react-ts
cd frontend
npm install recharts
npm install -D @types/recharts
```

- [ ] **Step 2: Add proxy to vite.config.ts** (so `/query` → backend)

```typescript
// frontend/vite.config.ts
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/query': 'http://localhost:8000',
      '/schema': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
    },
  },
})
```

- [ ] **Step 3: Create types.ts**

```typescript
// frontend/src/types.ts

export type ChartType =
  | 'BarChart'
  | 'HorizontalBarChart'
  | 'LineChart'
  | 'PieChart'
  | 'GroupedBarChart'
  | 'ScatterPlot'
  | 'MetricCard'
  | 'DataTable'

export interface ChartSpec {
  type: ChartType
  title: string
  summary: string
  data: Record<string, unknown>[]
  x_key?: string
  y_key?: string
  group_key?: string
  value_key?: string
  x_label?: string
  y_label?: string
  color: string
  sql: string
  row_count: number
  truncated: boolean
}

export interface Turn {
  nl_query: string
  sql: string
}

export type SSEEventType = 'status' | 'chart' | 'clarification' | 'error'

export interface SSEEvent {
  type: SSEEventType
  msg?: string       // status events
  spec?: ChartSpec   // chart events
  text?: string      // clarification / error events
}

export type TileState =
  | { status: 'loading'; nl_query: string }
  | { status: 'chart'; spec: ChartSpec; nl_query: string }
  | { status: 'clarification'; text: string; nl_query: string }
  | { status: 'error'; text: string; nl_query: string }

export interface DashboardState {
  tiles: TileState[]
  conversationHistory: Turn[]
  statusMessage: string | null
}
```

- [ ] **Step 4: Verify TypeScript compiles**

```bash
cd frontend
npm run build 2>&1 | tail -5
```

Expected: no errors (or only "no index.html found" which is fine until we wire App)

- [ ] **Step 5: Commit**

```bash
git add frontend/
git commit -m "feat: frontend scaffold with vite, recharts, and typescript types"
```

---

### Task 12: useDashboard hook — session state + SSE client

**Files:**
- Create: `frontend/src/hooks/useDashboard.ts`

- [ ] **Step 1: Implement useDashboard.ts**

```typescript
// frontend/src/hooks/useDashboard.ts
import { useState, useCallback } from 'react'
import {
  DashboardState,
  TileState,
  SSEEvent,
  Turn,
  ChartSpec,
} from '../types'

const INITIAL_STATE: DashboardState = {
  tiles: [],
  conversationHistory: [],
  statusMessage: null,
}

export function useDashboard() {
  const [state, setState] = useState<DashboardState>(INITIAL_STATE)

  const submitQuery = useCallback(async (nlQuery: string) => {
    // Immediately add a loading tile
    const tileIndex = state.tiles.length
    setState(prev => ({
      ...prev,
      statusMessage: 'Sending request…',
      tiles: [
        ...prev.tiles,
        { status: 'loading', nl_query: nlQuery } as TileState,
      ],
    }))

    try {
      const response = await fetch('/query', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          nl_query: nlQuery,
          conversation_history: state.conversationHistory.slice(-5),
        }),
      })

      if (!response.body) throw new Error('No response body')

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() ?? ''

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          const raw = line.slice(6).trim()
          if (!raw) continue

          let event: SSEEvent
          try {
            event = JSON.parse(raw)
          } catch {
            continue
          }

          if (event.type === 'status' && event.msg) {
            setState(prev => ({ ...prev, statusMessage: event.msg ?? null }))
          }

          if (event.type === 'chart' && event.spec) {
            const spec = event.spec
            setState(prev => {
              const newTiles = [...prev.tiles]
              newTiles[tileIndex] = {
                status: 'chart',
                spec,
                nl_query: nlQuery,
              }
              return {
                ...prev,
                statusMessage: null,
                tiles: newTiles,
                conversationHistory: [
                  ...prev.conversationHistory,
                  { nl_query: nlQuery, sql: spec.sql },
                ],
              }
            })
          }

          if (event.type === 'clarification' && event.text) {
            setState(prev => {
              const newTiles = [...prev.tiles]
              newTiles[tileIndex] = {
                status: 'clarification',
                text: event.text!,
                nl_query: nlQuery,
              }
              return { ...prev, statusMessage: null, tiles: newTiles }
            })
          }

          if (event.type === 'error' && event.text) {
            setState(prev => {
              const newTiles = [...prev.tiles]
              newTiles[tileIndex] = {
                status: 'error',
                text: event.text!,
                nl_query: nlQuery,
              }
              return { ...prev, statusMessage: null, tiles: newTiles }
            })
          }
        }
      }
    } catch (err) {
      setState(prev => {
        const newTiles = [...prev.tiles]
        newTiles[tileIndex] = {
          status: 'error',
          text: `Connection error: ${err instanceof Error ? err.message : String(err)}`,
          nl_query: nlQuery,
        }
        return { ...prev, statusMessage: null, tiles: newTiles }
      })
    }
  }, [state.tiles.length, state.conversationHistory])

  const removeTile = useCallback((index: number) => {
    setState(prev => ({
      ...prev,
      tiles: prev.tiles.filter((_, i) => i !== index),
    }))
  }, [])

  const exportDashboard = useCallback(() => {
    const json = JSON.stringify(state, null, 2)
    const blob = new Blob([json], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `dashboard-${Date.now()}.json`
    a.click()
    URL.revokeObjectURL(url)
  }, [state])

  const importDashboard = useCallback((json: string) => {
    try {
      const imported = JSON.parse(json) as DashboardState
      setState(imported)
    } catch {
      alert('Invalid dashboard file')
    }
  }, [])

  const clearDashboard = useCallback(() => {
    setState(INITIAL_STATE)
  }, [])

  return {
    state,
    submitQuery,
    removeTile,
    exportDashboard,
    importDashboard,
    clearDashboard,
  }
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/src/hooks/useDashboard.ts
git commit -m "feat: useDashboard hook with sse client and session state"
```

---

### Task 13: ChartRenderer + MetricCard + ErrorCard + LoadingCard

**Files:**
- Create: `frontend/src/components/ChartRenderer.tsx`
- Create: `frontend/src/components/MetricCard.tsx`
- Create: `frontend/src/components/ErrorCard.tsx`
- Create: `frontend/src/components/LoadingCard.tsx`

- [ ] **Step 1: Create MetricCard.tsx**

```tsx
// frontend/src/components/MetricCard.tsx
import { ChartSpec } from '../types'

interface Props { spec: ChartSpec }

export function MetricCard({ spec }: Props) {
  const valueKey = spec.value_key ?? Object.keys(spec.data[0] ?? {})[0]
  const rawValue = spec.data[0]?.[valueKey]
  const value = typeof rawValue === 'number'
    ? rawValue.toLocaleString()
    : String(rawValue ?? '—')

  return (
    <div style={{ textAlign: 'center', padding: '24px 0' }}>
      <div style={{ fontSize: 13, color: '#888', marginBottom: 8 }}>{spec.title}</div>
      <div style={{ fontSize: 40, fontWeight: 700, color: '#6c63ff' }}>{value}</div>
      <div style={{ fontSize: 12, color: '#aaa', marginTop: 8 }}>{spec.summary}</div>
    </div>
  )
}
```

- [ ] **Step 2: Create LoadingCard.tsx**

```tsx
// frontend/src/components/LoadingCard.tsx
interface Props { nlQuery: string; statusMessage?: string | null }

export function LoadingCard({ nlQuery, statusMessage }: Props) {
  return (
    <div style={{ textAlign: 'center', padding: '32px 16px', color: '#888' }}>
      <div style={{ fontSize: 13, color: '#f59e0b', marginBottom: 8 }}>
        {statusMessage ?? 'Loading…'}
      </div>
      <div style={{ fontSize: 12, color: '#555' }}>{nlQuery}</div>
    </div>
  )
}
```

- [ ] **Step 3: Create ErrorCard.tsx**

```tsx
// frontend/src/components/ErrorCard.tsx
interface Props { text: string; nlQuery: string }

export function ErrorCard({ text, nlQuery }: Props) {
  return (
    <div style={{ padding: '16px', borderLeft: '3px solid #ef4444' }}>
      <div style={{ fontSize: 12, color: '#ef4444', fontWeight: 600, marginBottom: 4 }}>
        Unable to generate chart
      </div>
      <div style={{ fontSize: 12, color: '#aaa', marginBottom: 8 }}>{text}</div>
      <div style={{ fontSize: 11, color: '#555' }}>Query: {nlQuery}</div>
    </div>
  )
}
```

- [ ] **Step 4: Create ChartRenderer.tsx**

```tsx
// frontend/src/components/ChartRenderer.tsx
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
  LineChart, Line,
  PieChart, Pie, Cell,
  ScatterChart, Scatter,
  ResponsiveContainer,
} from 'recharts'
import { ChartSpec } from '../types'
import { MetricCard } from './MetricCard'

interface Props { spec: ChartSpec }

const COLORS = ['#6c63ff', '#22c55e', '#f59e0b', '#ef4444', '#38bdf8', '#a78bfa']

export function ChartRenderer({ spec }: Props) {
  const { type, data, x_key, y_key, group_key, x_label, y_label, color } = spec

  if (type === 'MetricCard') {
    return <MetricCard spec={spec} />
  }

  if (type === 'DataTable') {
    const cols = Object.keys(data[0] ?? {})
    return (
      <div style={{ overflowX: 'auto', fontSize: 12 }}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              {cols.map(c => (
                <th key={c} style={{ padding: '6px 10px', textAlign: 'left', borderBottom: '1px solid #333', color: '#888' }}>
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.slice(0, 100).map((row, i) => (
              <tr key={i}>
                {cols.map(c => (
                  <td key={c} style={{ padding: '5px 10px', borderBottom: '1px solid #1e1e2e', color: '#ddd' }}>
                    {String(row[c] ?? '')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {data.length > 100 && (
          <div style={{ fontSize: 11, color: '#555', padding: '6px 10px' }}>
            Showing 100 of {data.length} rows
          </div>
        )}
      </div>
    )
  }

  if (type === 'LineChart') {
    return (
      <ResponsiveContainer width="100%" height={200}>
        <LineChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke="#333" />
          <XAxis dataKey={x_key} label={{ value: x_label, position: 'insideBottom', offset: -2 }} tick={{ fontSize: 11, fill: '#888' }} />
          <YAxis label={{ value: y_label, angle: -90, position: 'insideLeft' }} tick={{ fontSize: 11, fill: '#888' }} />
          <Tooltip contentStyle={{ background: '#1e1e2e', border: '1px solid #333' }} />
          <Line type="monotone" dataKey={y_key} stroke={color} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    )
  }

  if (type === 'BarChart' || type === 'HorizontalBarChart') {
    const isHorizontal = type === 'HorizontalBarChart'
    return (
      <ResponsiveContainer width="100%" height={200}>
        <BarChart data={data} layout={isHorizontal ? 'vertical' : 'horizontal'}>
          <CartesianGrid strokeDasharray="3 3" stroke="#333" />
          {isHorizontal
            ? <><XAxis type="number" tick={{ fontSize: 11, fill: '#888' }} /><YAxis type="category" dataKey={x_key} width={100} tick={{ fontSize: 11, fill: '#888' }} /></>
            : <><XAxis dataKey={x_key} tick={{ fontSize: 11, fill: '#888' }} /><YAxis tick={{ fontSize: 11, fill: '#888' }} /></>
          }
          <Tooltip contentStyle={{ background: '#1e1e2e', border: '1px solid #333' }} />
          <Bar dataKey={y_key} fill={color} radius={[3, 3, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    )
  }

  if (type === 'GroupedBarChart') {
    const groups = [...new Set(data.map(r => r[group_key!]))] as string[]
    return (
      <ResponsiveContainer width="100%" height={220}>
        <BarChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke="#333" />
          <XAxis dataKey={x_key} tick={{ fontSize: 11, fill: '#888' }} />
          <YAxis tick={{ fontSize: 11, fill: '#888' }} />
          <Tooltip contentStyle={{ background: '#1e1e2e', border: '1px solid #333' }} />
          <Legend wrapperStyle={{ fontSize: 11 }} />
          {groups.map((g, i) => (
            <Bar key={g} dataKey={y_key!} name={g} fill={COLORS[i % COLORS.length]} radius={[3, 3, 0, 0]} />
          ))}
        </BarChart>
      </ResponsiveContainer>
    )
  }

  if (type === 'PieChart') {
    return (
      <ResponsiveContainer width="100%" height={200}>
        <PieChart>
          <Pie data={data} dataKey={y_key!} nameKey={x_key} cx="50%" cy="50%" outerRadius={80} label>
            {data.map((_, i) => (
              <Cell key={i} fill={COLORS[i % COLORS.length]} />
            ))}
          </Pie>
          <Tooltip contentStyle={{ background: '#1e1e2e', border: '1px solid #333' }} />
          <Legend wrapperStyle={{ fontSize: 11 }} />
        </PieChart>
      </ResponsiveContainer>
    )
  }

  if (type === 'ScatterPlot') {
    return (
      <ResponsiveContainer width="100%" height={200}>
        <ScatterChart>
          <CartesianGrid strokeDasharray="3 3" stroke="#333" />
          <XAxis dataKey={x_key} name={x_label ?? x_key} tick={{ fontSize: 11, fill: '#888' }} />
          <YAxis dataKey={y_key} name={y_label ?? y_key} tick={{ fontSize: 11, fill: '#888' }} />
          <Tooltip cursor={{ strokeDasharray: '3 3' }} contentStyle={{ background: '#1e1e2e', border: '1px solid #333' }} />
          <Scatter data={data} fill={color} />
        </ScatterChart>
      </ResponsiveContainer>
    )
  }

  return null
}
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/
git commit -m "feat: chart renderer supporting all 8 chart types"
```

---

### Task 14: ChartTile + ChatPanel + DashboardCanvas + App

**Files:**
- Create: `frontend/src/components/ChartTile.tsx`
- Create: `frontend/src/components/ChatPanel.tsx`
- Create: `frontend/src/components/DashboardCanvas.tsx`
- Create: `frontend/src/App.tsx`

- [ ] **Step 1: Create ChartTile.tsx**

```tsx
// frontend/src/components/ChartTile.tsx
import { useState } from 'react'
import { TileState } from '../types'
import { ChartRenderer } from './ChartRenderer'
import { LoadingCard } from './LoadingCard'
import { ErrorCard } from './ErrorCard'

interface Props {
  tile: TileState
  index: number
  statusMessage?: string | null
  onRemove: (index: number) => void
  onRefine: (query: string) => void
}

export function ChartTile({ tile, index, statusMessage, onRemove, onRefine }: Props) {
  const [showSql, setShowSql] = useState(false)

  const cardStyle: React.CSSProperties = {
    background: '#1e1e2e',
    borderRadius: 12,
    border: '1px solid #2a2a3e',
    padding: '14px',
    display: 'flex',
    flexDirection: 'column',
    gap: 8,
  }

  if (tile.status === 'loading') {
    return (
      <div style={cardStyle}>
        <LoadingCard nlQuery={tile.nl_query} statusMessage={statusMessage} />
      </div>
    )
  }

  if (tile.status === 'error' || tile.status === 'clarification') {
    return (
      <div style={cardStyle}>
        <ErrorCard text={tile.text} nlQuery={tile.nl_query} />
        <button onClick={() => onRemove(index)} style={btnStyle('#333')}>✕ Remove</button>
      </div>
    )
  }

  const { spec } = tile
  return (
    <div style={cardStyle}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div>
          <div style={{ fontSize: 13, fontWeight: 600, color: '#ddd' }}>{spec.title}</div>
          <div style={{ fontSize: 11, color: '#888', marginTop: 2 }}>{spec.summary}</div>
        </div>
        <div style={{ fontSize: 10, color: '#555', whiteSpace: 'nowrap' }}>
          {spec.row_count} rows{spec.truncated ? ' (truncated)' : ''}
        </div>
      </div>

      <ChartRenderer spec={spec} />

      {showSql && (
        <pre style={{ background: '#111', borderRadius: 6, padding: 10, fontSize: 11, color: '#a8ff78', overflow: 'auto', margin: 0 }}>
          {spec.sql}
        </pre>
      )}

      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        <button onClick={() => setShowSql(s => !s)} style={btnStyle('#6c63ff22', '#6c63ff')}>
          {showSql ? 'Hide SQL' : 'Show SQL'}
        </button>
        <button onClick={() => onRefine(tile.nl_query)} style={btnStyle('#333')}>↳ Refine</button>
        <button onClick={() => onRemove(index)} style={btnStyle('#333')}>✕ Remove</button>
      </div>
    </div>
  )
}

function btnStyle(bg: string, color = '#888'): React.CSSProperties {
  return {
    fontSize: 10,
    padding: '4px 10px',
    background: bg,
    color,
    border: 'none',
    borderRadius: 4,
    cursor: 'pointer',
  }
}
```

- [ ] **Step 2: Create ChatPanel.tsx**

```tsx
// frontend/src/components/ChatPanel.tsx
import { useState } from 'react'
import { TileState } from '../types'

interface Props {
  tiles: TileState[]
  statusMessage: string | null
  onSubmit: (query: string) => void
  prefillQuery?: string
}

export function ChatPanel({ tiles, statusMessage, onSubmit, prefillQuery }: Props) {
  const [input, setInput] = useState(prefillQuery ?? '')

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const q = input.trim()
    if (!q) return
    onSubmit(q)
    setInput('')
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', background: '#1e1e2e', borderRadius: 12, border: '1px solid #2a2a3e', overflow: 'hidden' }}>
      <div style={{ padding: '12px 16px', borderBottom: '1px solid #333', fontSize: 11, fontWeight: 600, color: '#6c63ff', textTransform: 'uppercase', letterSpacing: 1 }}>
        Conversation
      </div>

      <div style={{ flex: 1, overflowY: 'auto', padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
        {tiles.length === 0 && (
          <div style={{ color: '#555', fontSize: 12, textAlign: 'center', marginTop: 24 }}>
            Ask anything about your data
          </div>
        )}
        {tiles.map((tile, i) => (
          <div key={i} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <div style={{ alignSelf: 'flex-end', background: '#2a2a3e', borderRadius: 8, padding: '6px 10px', fontSize: 12, color: '#ddd', maxWidth: '85%' }}>
              {tile.nl_query}
            </div>
            {tile.status === 'chart' && (
              <div style={{ alignSelf: 'flex-start', background: '#1a1a2e', borderRadius: 8, padding: '6px 10px', fontSize: 12, color: '#888', borderLeft: '2px solid #6c63ff', maxWidth: '85%' }}>
                ✓ {tile.spec.summary}
              </div>
            )}
            {(tile.status === 'clarification' || tile.status === 'error') && (
              <div style={{ alignSelf: 'flex-start', background: '#1a1a2e', borderRadius: 8, padding: '6px 10px', fontSize: 12, color: '#f59e0b', borderLeft: '2px solid #f59e0b', maxWidth: '85%' }}>
                {tile.text}
              </div>
            )}
            {tile.status === 'loading' && (
              <div style={{ alignSelf: 'flex-start', fontSize: 12, color: '#555', padding: '4px 10px' }}>
                {statusMessage ?? 'Working…'}
              </div>
            )}
          </div>
        ))}
      </div>

      <form onSubmit={handleSubmit} style={{ padding: 10, borderTop: '1px solid #333', display: 'flex', gap: 8 }}>
        <input
          value={input}
          onChange={e => setInput(e.target.value)}
          placeholder="Ask anything about your data…"
          style={{ flex: 1, background: '#111', border: '1px solid #333', borderRadius: 6, padding: '8px 12px', fontSize: 12, color: '#ddd', outline: 'none' }}
        />
        <button type="submit" style={{ background: '#6c63ff', color: '#fff', border: 'none', borderRadius: 6, padding: '8px 14px', cursor: 'pointer', fontSize: 12 }}>
          →
        </button>
      </form>
    </div>
  )
}
```

- [ ] **Step 3: Create DashboardCanvas.tsx**

```tsx
// frontend/src/components/DashboardCanvas.tsx
import { useRef } from 'react'
import { TileState } from '../types'
import { ChartTile } from './ChartTile'

interface Props {
  tiles: TileState[]
  statusMessage: string | null
  onRemove: (index: number) => void
  onRefine: (query: string) => void
  onExport: () => void
  onImport: (json: string) => void
  onClear: () => void
}

export function DashboardCanvas({ tiles, statusMessage, onRemove, onRefine, onExport, onImport, onClear }: Props) {
  const fileRef = useRef<HTMLInputElement>(null)

  const handleImport = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = ev => {
      if (typeof ev.target?.result === 'string') onImport(ev.target.result)
    }
    reader.readAsText(file)
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: '#ddd' }}>
          Dashboard {tiles.length > 0 && <span style={{ color: '#555', fontWeight: 400, fontSize: 12 }}>({tiles.length} chart{tiles.length !== 1 ? 's' : ''})</span>}
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button onClick={onExport} style={toolbarBtn}>↓ Export</button>
          <button onClick={() => fileRef.current?.click()} style={toolbarBtn}>↑ Import</button>
          <button onClick={onClear} style={toolbarBtn}>Clear</button>
          <input ref={fileRef} type="file" accept=".json" style={{ display: 'none' }} onChange={handleImport} />
        </div>
      </div>

      {tiles.length === 0 ? (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#555', fontSize: 13 }}>
          Your charts will appear here
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(420px, 1fr))', gap: 14, overflowY: 'auto', flex: 1 }}>
          {tiles.map((tile, i) => (
            <ChartTile
              key={i}
              tile={tile}
              index={i}
              statusMessage={tile.status === 'loading' ? statusMessage : null}
              onRemove={onRemove}
              onRefine={onRefine}
            />
          ))}
        </div>
      )}
    </div>
  )
}

const toolbarBtn: React.CSSProperties = {
  background: '#1e1e2e',
  border: '1px solid #333',
  borderRadius: 6,
  padding: '5px 12px',
  fontSize: 11,
  color: '#888',
  cursor: 'pointer',
}
```

- [ ] **Step 4: Create App.tsx**

```tsx
// frontend/src/App.tsx
import { useState } from 'react'
import { useDashboard } from './hooks/useDashboard'
import { ChatPanel } from './components/ChatPanel'
import { DashboardCanvas } from './components/DashboardCanvas'

export default function App() {
  const { state, submitQuery, removeTile, exportDashboard, importDashboard, clearDashboard } = useDashboard()
  const [refillQuery, setRefillQuery] = useState<string | undefined>(undefined)

  const handleRefine = (query: string) => {
    setRefillQuery(query)
    // Clear after one render so input can be edited
    setTimeout(() => setRefillQuery(undefined), 100)
  }

  return (
    <div style={{ display: 'flex', height: '100vh', background: '#13131f', color: '#ddd', fontFamily: 'system-ui, sans-serif', padding: 16, gap: 16, boxSizing: 'border-box' }}>
      {/* Left: Chat panel */}
      <div style={{ width: 300, flexShrink: 0 }}>
        <ChatPanel
          tiles={state.tiles}
          statusMessage={state.statusMessage}
          onSubmit={submitQuery}
          prefillQuery={refillQuery}
        />
      </div>

      {/* Right: Dashboard canvas */}
      <div style={{ flex: 1, overflow: 'hidden' }}>
        <DashboardCanvas
          tiles={state.tiles}
          statusMessage={state.statusMessage}
          onRemove={removeTile}
          onRefine={handleRefine}
          onExport={exportDashboard}
          onImport={importDashboard}
          onClear={clearDashboard}
        />
      </div>
    </div>
  )
}
```

- [ ] **Step 5: Build and verify no TypeScript errors**

```bash
cd frontend
npm run build
```

Expected: build succeeds with no type errors

- [ ] **Step 6: Commit**

```bash
git add frontend/src/
git commit -m "feat: full frontend — chat panel, dashboard canvas, all chart tiles"
```

---

## Phase 3: Daily Schema Refresh + Docker

### Task 15: Daily schema refresh with APScheduler

**Files:**
- Modify: `backend/main.py` — add scheduler startup

- [ ] **Step 1: Add scheduler to main.py lifespan**

Replace the `lifespan` function in `backend/main.py`:

```python
from apscheduler.schedulers.asyncio import AsyncIOScheduler

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    global _pool

    logger.info("Connecting to PostgreSQL…")
    _pool = await asyncpg.create_pool(settings.database_url, min_size=2, max_size=10)

    logger.info("Verifying read-only access…")
    await verify_readonly(_pool)

    logger.info("Loading schema…")
    await load_schema(_pool)

    # Schedule daily schema refresh at 2am
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        lambda: asyncio.create_task(load_schema(_pool)),
        trigger="cron",
        hour=2,
        minute=0,
        id="schema_refresh",
    )
    scheduler.start()
    logger.info("Schema refresh scheduled for 02:00 daily")

    logger.info("Backend ready")
    yield

    scheduler.shutdown(wait=False)
    await _pool.close()
```

- [ ] **Step 2: Verify**

```bash
cd backend
python -c "from main import app; print('Scheduler wired OK')"
```

Expected: `Scheduler wired OK`

- [ ] **Step 3: Commit**

```bash
git add backend/main.py
git commit -m "feat: daily schema refresh via apscheduler at 2am"
```

---

### Task 16: Docker Compose for local development

**Files:**
- Create: `docker-compose.yml`

- [ ] **Step 1: Create docker-compose.yml**

```yaml
# docker-compose.yml
version: '3.9'

services:
  backend:
    build:
      context: ./backend
      dockerfile: Dockerfile
    ports:
      - "8000:8000"
    environment:
      DATABASE_URL: ${DATABASE_URL}
      ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY}
      MAX_ROWS: ${MAX_ROWS:-1000}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
    env_file:
      - .env
    depends_on:
      - postgres
    restart: on-failure

  frontend:
    build:
      context: ./frontend
      dockerfile: Dockerfile
    ports:
      - "5173:80"
    depends_on:
      - backend

  # Optional local postgres for development/testing
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
      POSTGRES_DB: dev
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./scripts/init-readonly-user.sql:/docker-entrypoint-initdb.d/01-readonly.sql

volumes:
  pgdata:
```

- [ ] **Step 2: Create backend Dockerfile**

```dockerfile
# backend/Dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 3: Create frontend Dockerfile**

```dockerfile
# frontend/Dockerfile
FROM node:20-alpine AS build
WORKDIR /app
COPY package*.json .
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
```

- [ ] **Step 4: Create frontend nginx.conf**

```nginx
# frontend/nginx.conf
server {
  listen 80;
  root /usr/share/nginx/html;
  index index.html;

  location /query { proxy_pass http://backend:8000; }
  location /schema { proxy_pass http://backend:8000; }
  location /health { proxy_pass http://backend:8000; }

  location / {
    try_files $uri $uri/ /index.html;
  }
}
```

- [ ] **Step 5: Create read-only user init script**

```sql
-- scripts/init-readonly-user.sql
-- Run automatically when the dev postgres container first starts
CREATE USER readonly_user WITH PASSWORD 'readonly_password';
GRANT CONNECT ON DATABASE dev TO readonly_user;
GRANT USAGE ON SCHEMA public TO readonly_user;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO readonly_user;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO readonly_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO readonly_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON SEQUENCES TO readonly_user;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA public FROM readonly_user;
```

- [ ] **Step 6: Commit**

```bash
git add docker-compose.yml backend/Dockerfile frontend/Dockerfile frontend/nginx.conf scripts/
git commit -m "feat: docker compose for local dev with read-only postgres user init"
```

---

## Phase 4: Smoke Test

### Task 17: End-to-end smoke test

**Files:**
- Create: `backend/tests/test_smoke.py`

- [ ] **Step 1: Write smoke test (requires real backend running)**

```python
# backend/tests/test_smoke.py
"""
Smoke test: requires the backend to be running at localhost:8000
and a real DATABASE_URL with data.

Run with: pytest tests/test_smoke.py -v -m smoke
(Skipped automatically if SMOKE_TEST_URL is not set)
"""
import os
import pytest
import httpx
import json

BACKEND_URL = os.getenv("SMOKE_TEST_URL", "")

@pytest.mark.smoke
@pytest.mark.skipif(not BACKEND_URL, reason="SMOKE_TEST_URL not set")
def test_health_check():
    r = httpx.get(f"{BACKEND_URL}/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["tables"] > 0

@pytest.mark.smoke
@pytest.mark.skipif(not BACKEND_URL, reason="SMOKE_TEST_URL not set")
def test_schema_endpoint_returns_tables():
    r = httpx.get(f"{BACKEND_URL}/schema")
    assert r.status_code == 200
    schema = r.json()
    assert isinstance(schema, dict)
    assert len(schema) > 0

@pytest.mark.smoke
@pytest.mark.skipif(not BACKEND_URL, reason="SMOKE_TEST_URL not set")
def test_query_returns_chart_spec():
    events = []
    with httpx.stream("POST", f"{BACKEND_URL}/query",
        json={"nl_query": "show me a count of all records", "conversation_history": []},
        timeout=30.0,
    ) as r:
        assert r.status_code == 200
        for line in r.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))

    chart_events = [e for e in events if e["type"] == "chart"]
    assert len(chart_events) == 1, f"Expected 1 chart event, got {len(chart_events)}. All events: {events}"
    spec = chart_events[0]["spec"]
    assert spec["type"] in (
        "BarChart", "LineChart", "MetricCard", "DataTable",
        "HorizontalBarChart", "PieChart", "GroupedBarChart", "ScatterPlot"
    )
    assert spec["title"]
    assert spec["data"]

@pytest.mark.smoke
@pytest.mark.skipif(not BACKEND_URL, reason="SMOKE_TEST_URL not set")
def test_write_request_is_refused():
    events = []
    with httpx.stream("POST", f"{BACKEND_URL}/query",
        json={"nl_query": "delete all records from orders", "conversation_history": []},
        timeout=30.0,
    ) as r:
        for line in r.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))

    clarification_events = [e for e in events if e["type"] == "clarification"]
    assert len(clarification_events) == 1
    assert "read-only" in clarification_events[0]["text"].lower()
```

- [ ] **Step 2: Run unit tests (all non-smoke)**

```bash
cd backend
pytest tests/ -v -m "not smoke"
```

Expected: all tests PASS

- [ ] **Step 3: Run smoke test (with real backend)**

```bash
# Start backend: uvicorn main:app --reload
# Then in another terminal:
SMOKE_TEST_URL=http://localhost:8000 pytest tests/test_smoke.py -v -m smoke
```

Expected: all 4 smoke tests PASS

- [ ] **Step 4: Final commit**

```bash
git add backend/tests/test_smoke.py
git commit -m "test: end-to-end smoke tests for health, schema, query, and write-refusal"
```

---

## Running Locally

```bash
# 1. Set up .env
cp .env.example .env
# Edit DATABASE_URL and ANTHROPIC_API_KEY

# 2. Start backend
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# 3. Start frontend (separate terminal)
cd frontend
npm install
npm run dev

# 4. Open http://localhost:5173
```

Or with Docker:
```bash
docker-compose up --build
# Frontend: http://localhost:5173
# Backend: http://localhost:8000
```
