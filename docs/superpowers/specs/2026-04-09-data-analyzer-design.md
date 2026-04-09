# Natural Language Dashboard Builder — Design Spec
**Date:** 2026-04-09  
**Project:** `data-analyzer`  
**Status:** Approved

---

## Overview

A standalone web application that lets a business analyst connect their PostgreSQL database, make natural language requests, and iteratively build an interactive dashboard — with no SQL knowledge required.

**User:** Business analyst who knows the data domain but does not write SQL.  
**Database:** PostgreSQL (external Docker or remote service).  
**Delivery:** Standalone local web app (no cloud hosting, no auth).  
**Persistence:** Session-only. Export to JSON snapshot for reload. No server-side dashboard storage.  
**Hard constraint:** The system is read-only at every layer. Users can visualize data but cannot insert, update, delete, or alter the database in any way — by design, not just by policy.

---

## 1. Minimum Useful System (MVP)

The smallest thing that delivers real value: user pastes a `DATABASE_URL`, types "show me total orders by day", sees a bar chart.

**MVP scope:**
- Single FastAPI backend: schema reading + NL-to-SQL + chart spec generation in one service
- Schema loaded on startup (no daily refresh yet)
- Claude generates SQL and chart spec in a single prompt
- Python validator checks SQL safety and spec shape
- React frontend: chat input + chart renderer (Recharts)
- Plain JSON response (no SSE streaming yet)

**Explicitly out of MVP:**
- Separate Dashboard Agent service (merged into one backend)
- Daily schema refresh (manual restart suffices)
- Export / import
- Multi-chart canvas
- SSE streaming
- Iterative refinement

**MVP test:** User pastes `DATABASE_URL`, types a natural language request, gets a rendered chart. Done.

---

## 2. Full System Architecture

Four components communicating via REST and SSE:

```
React Frontend
      │
      │  POST /query (NL request)
      │  ← SSE stream (status events + chart spec)
      ▼
NL-to-SQL Service (FastAPI)
  • Schema cache (refreshed daily via APScheduler)
  • Claude: NL + schema → SQL
  • Python SQL validator
  • asyncpg: execute query → rows + column metadata
      │
      │  POST /render (rows + metadata + NL query)
      │  ← chart spec JSON
      ▼
Dashboard Agent Service (FastAPI + Claude agentic loop)
  • Classify chart type (deterministic)
  • Generate Recharts-compatible spec (Claude)
  • Validate spec (deterministic Python)
  • Self-correct on failure (max 3 retries)
  • Stream validated spec + status events via SSE
      │
      ▼
PostgreSQL (external Docker)
  • Connected via DATABASE_URL
  • Accessed by read-only DB user
  • Schema introspected via information_schema
```

**Communication:**
- Frontend → NL-to-SQL: `POST /query` with `{ nl_query, conversation_history }`
- NL-to-SQL → Dashboard Agent: `POST /render` with `{ rows, column_metadata, nl_query, sql }`
- Dashboard Agent → Frontend: SSE stream of `status` and `chart` events
- NL-to-SQL → PostgreSQL: `asyncpg` connection pool (Dashboard Agent never connects to the DB directly — it works only on pre-fetched rows)

---

## 3. Schema Understanding

### What is read on startup (and daily refresh)

The NL-to-SQL service connects to PostgreSQL and reads `information_schema`:

```sql
SELECT
  t.table_name,
  c.column_name,
  c.data_type,
  c.is_nullable,
  c.column_default,
  tc.constraint_type   -- PRIMARY KEY / FOREIGN KEY
FROM information_schema.tables t
JOIN information_schema.columns c USING (table_name)
LEFT JOIN information_schema.key_column_usage kcu USING (table_name, column_name)
LEFT JOIN information_schema.table_constraints tc USING (constraint_name)
WHERE t.table_schema = 'public'
```

### Schema map (in-memory cache)

```json
{
  "orders": {
    "columns": [
      { "name": "id", "type": "integer", "pk": true },
      { "name": "customer_id", "type": "integer", "fk": "customers.id" },
      { "name": "region", "type": "text" },
      { "name": "total", "type": "numeric" },
      { "name": "created_at", "type": "timestamp" }
    ],
    "sample_values": {
      "region": ["North", "South", "East", "West"]
    },
    "row_count_estimate": 142000
  }
}
```

### Sample values

For each `text` or `enum` column: if `COUNT(DISTINCT value) < 50`, fetch distinct values and include in schema context. This allows Claude to generate correct `WHERE region = 'North'` filters without hallucinating values.

High-cardinality columns (names, emails, IDs) are listed but sample values are omitted.

### Daily refresh

APScheduler runs a background job every 24 hours to re-read `information_schema` and update the in-memory schema map. No restart required.

### Schema injected into every LLM prompt

A compact text block — not raw SQL — summarising table names, column names + types, FK relationships, and sample values for categorical columns.

### Schema inspector endpoint

`GET /schema` returns the full cached schema map as JSON, so the operator can verify what the system "sees" at any time.

---

## 4. NL → Safe, Executable SQL

### Pipeline

1. **Prompt construction:** System prompt = schema context + safety rules + few-shot examples. User message = NL query + last 5 conversation turns (for follow-up context like "break this down" or "filter by last month").

2. **Claude generates SQL:** Output constrained to JSON: `{ "sql": "SELECT ...", "explanation": "..." }`. Structured output prevents prose wrapping.

3. **Safety validation (before execution):**
   - Parse SQL with `sqlparse`
   - Must be `SELECT` only — no `INSERT`, `UPDATE`, `DELETE`, `DROP`, `TRUNCATE`, `CREATE`, `ALTER`
   - No stacked statements (no `;` mid-query)
   - No system catalog access (`pg_*` tables blocked)
   - Row limit: auto-append `LIMIT 1000` if not present
   - On validation failure: inject error + retry (max 2 retries), then return friendly error

4. **Execute via read-only connection:** `asyncpg` connection pool using a read-only PostgreSQL user. Returns rows + column names + inferred types.

### Read-only guarantee — three independent layers

The system enforces read-only access at three separate layers. All three must be defeated simultaneously for a write to reach the database — this is treated as an impossibility in normal operation.

| Layer | Mechanism | What it blocks |
|---|---|---|
| **1. LLM system prompt** | Claude instructed: "You may only generate SELECT statements. Any request that would require INSERT, UPDATE, DELETE, DROP, CREATE, ALTER, TRUNCATE, or GRANT must be refused with an explanation." | Prevents the model from generating write SQL in the first place |
| **2. SQL validator (sqlparse)** | Parses every generated SQL before execution. Rejects: non-SELECT statements, DDL, DML, stacked statements (`;` mid-query), CTEs containing writes, system catalog access (`pg_*`), `COPY` commands | Catches any write SQL that the LLM produces regardless of prompt |
| **3. Read-only database user** | The `DATABASE_URL` must use a PostgreSQL user granted only `SELECT` on the `public` schema. The DB itself rejects any write attempt at the connection level. | Last line of defence — write attempts fail at the DB even if both layers above are bypassed |

**Startup check:** On startup, the backend verifies that the connected DB user cannot write by attempting `INSERT INTO _readonly_check_ VALUES (1)` in a transaction that is immediately rolled back. If the attempt succeeds (meaning the user has write access), the server refuses to start and logs: `FATAL: DATABASE_URL must connect as a read-only user. Writes are not permitted.`

**User-facing:** If a user makes a request that would require writing ("delete all orders from last year", "update the price of item X"), the system responds: "This app is read-only — it can only visualize your data, not change it." No SQL is generated.

### Conversation context

The last 5 NL turns and their generated SQL are included in the next prompt. This resolves follow-up references like "break this down by category" (refers to the previous query) or "filter to the top 10" (refers to the current result shape).

---

## 5. Chart & Metric Selection

### Classification (deterministic — no LLM)

| Data shape | Chart type |
|---|---|
| 1 row, 1 numeric column | MetricCard |
| 1 date/timestamp col + 1 numeric | LineChart |
| 1 categorical (≤20 distinct values) + 1 numeric | BarChart |
| 1 categorical (>20 distinct values) + 1 numeric | HorizontalBarChart (top 10) |
| 1 categorical (≤6 distinct values) + 1 numeric, and NL query contains "proportion", "share", "breakdown", or "percentage" | PieChart |
| 2 categorical cols + 1 numeric | GroupedBarChart |
| 2 numeric cols | ScatterPlot |
| Anything else / mixed / wide | DataTable (fallback) |

The classifier analyses column types, row count, and cardinality. This decision is made in Python before any LLM call.

### Spec generation (Claude)

After classification, Claude generates the Recharts-compatible spec:

```json
{
  "type": "BarChart",
  "title": "Weekly Revenue by Region",
  "xKey": "week",
  "yKey": "revenue",
  "data": [...rows...],
  "xLabel": "Week",
  "yLabel": "Revenue ($)",
  "color": "#6c63ff",
  "summary": "Revenue peaked in week 3 at $142K"
}
```

The NL query is included so Claude writes a meaningful title and summary, not generic placeholder text.

---

## 6. Dashboard Agent — Agentic Loop

```
① Receive payload: { nl_query, sql, rows, column_metadata, row_count }
   → SSE: { "type": "status", "msg": "Analyzing data shape…" }

② Classify chart type (deterministic Python)
   → SSE: { "type": "status", "msg": "Building bar chart…" }

③ Generate chart spec (Claude)
   → structured JSON output

④ Validate spec (deterministic Python)
   • Required fields present
   • xKey/yKey exist in data columns
   • Numeric yKey, string/date xKey
   • Data array is non-empty
   • No null in critical fields

   ✓ Valid → proceed to ⑤
   ✗ Invalid → inject validation error into prompt, loop back to ③ (max 3 retries)

⑤ Stream validated output
   → SSE: { "type": "chart", "spec": {...}, "summary": "..." }
```

**Failure path:** If the agent fails to produce a valid spec after 3 retries, it streams an error event with a human-readable explanation. The frontend renders an error card — never a blank space.

**Fallback guarantee:** If all chart types fail validation, fall back to `DataTable` which is always renderable from any row/column structure.

---

## 7. Ambiguity, Invalid Requests & Failures

### Response hierarchy (every request gets a response)

1. Valid chart or metric card
2. DataTable fallback
3. Clarification question (streamed as a chat reply, not a chart)
4. Friendly error card with explanation

### Failure modes and responses

| Scenario | Response |
|---|---|
| Ambiguous query (column exists in multiple tables) | Claude returns a clarification question, not SQL. Frontend renders as chat reply. |
| Table/column name doesn't exist | Validator catches it; fuzzy match suggests closest: "Did you mean `order_items`?" |
| Generated SQL fails safety check | Retry with error in prompt (max 2 retries). Then: "I couldn't generate a safe query for this." |
| Query returns 0 rows | Empty-state card: "No data found. The query ran but returned no results." |
| Query returns >1000 rows | Truncated to 1000, with a warning badge on the chart. |
| DB connection error | Error card with sanitised Postgres error message. |
| Chart spec invalid after 3 retries | Fall back to DataTable. |

### Ambiguity instruction to Claude

The system prompt explicitly says: **"If you cannot generate unambiguous SQL with confidence, output a clarification question instead of guessing. Never hallucinate column names or table names."**

---

## 8. Frontend

### Layout

Two-panel layout:
- **Left:** Conversation panel (chat input + message history)
- **Right:** Dashboard canvas (grid of chart tiles)

### Chart tile anatomy

Each tile contains:
- Chart or MetricCard (Recharts)
- Title + one-sentence summary (from agent)
- Row count badge ("142 rows")
- **Show SQL** toggle — reveals the exact query that produced this chart
- **Refine** button — pre-fills chat with the original NL query for follow-up
- **Remove** button

### Chart renderer

A single `<ChartRenderer spec={spec} />` component that switches on `spec.type` to render the correct Recharts component. Accepts the validated JSON spec directly.

### Loading and error states

- A loading card occupies the tile slot immediately when a request is sent — no blank gaps
- Error card replaces loading card if the agent fails — shows explanation, never crashes

### Session state

`DashboardState = { charts: ChartSpec[], conversationHistory: Turn[] }` held in React `useState`.

### Iterative refinement

- Every NL request **adds** a new chart tile — the original is never replaced
- "Refine" pre-fills chat with the previous query; user edits and submits
- "Break this down by X" generates a new GroupedBarChart alongside the original BarChart
- The last 5 conversation turns (NL + SQL) are sent with every request

### Export / Import

- **Export:** Serialize `DashboardState` to JSON, trigger download
- **Import:** Load JSON file, hydrate state — charts re-render from spec, no backend call needed

---

## 9. Debuggability

### In the UI (always visible)

- **Show SQL toggle** on every chart — the exact query that produced it
- **Row count badge** — raw count from the DB
- **Live status stream** — "Analyzing schema… Generating SQL… Validating…" during generation
- **Agent summary** — one sentence explaining what Claude understood

### In the backend (structured logs)

- **Trace ID** on every request — ties NL input → SQL → spec → response
- **Full prompt** logged at `DEBUG` level (off by default)
- **Validation errors** logged with the failing spec
- **Retry count** logged per request — easy to spot problematic query patterns

### `GET /schema`

Returns the full in-memory schema map. Lets the operator verify what the system "sees" about the database at any time.

### Query replay

The exported JSON snapshot includes the SQL for every chart. Paste it into `psql` or any SQL client to verify results independently of the app.

---

## 10. Technology Stack

| Layer | Technology | Reason |
|---|---|---|
| Frontend | React + TypeScript | Component model, ecosystem |
| Chart rendering | Recharts | Declarative, Recharts-compatible spec maps directly to props |
| Backend | FastAPI (Python) | Async, fast to prototype, asyncpg compatible |
| LLM | Claude (claude-sonnet-4-6) | Best coding/SQL model, structured output |
| SQL parsing | sqlparse | Lightweight, sufficient for validation |
| DB driver | asyncpg | Async PostgreSQL, connection pooling |
| Schema refresh | APScheduler | Simple in-process scheduler, no extra infra |
| SSE | FastAPI `StreamingResponse` | Built-in, no extra dependencies |

---

## 11. Project Structure

```
data-analyzer/
├── backend/
│   ├── main.py                  # FastAPI app entrypoint
│   ├── schema_service.py        # Schema reading + caching + daily refresh
│   ├── nl_to_sql.py             # NL → SQL via Claude
│   ├── sql_validator.py         # Safety validation (sqlparse)
│   ├── chart_classifier.py      # Deterministic chart type selection
│   ├── chart_agent.py           # Agentic loop: spec generation + validation
│   ├── models.py                # Pydantic request/response models
│   └── config.py                # DATABASE_URL + env vars
├── frontend/
│   ├── src/
│   │   ├── App.tsx
│   │   ├── components/
│   │   │   ├── ChatPanel.tsx
│   │   │   ├── DashboardCanvas.tsx
│   │   │   ├── ChartRenderer.tsx  # Switches on spec.type
│   │   │   ├── ChartTile.tsx      # Tile wrapper (Show SQL, Refine, Remove)
│   │   │   ├── MetricCard.tsx
│   │   │   └── ErrorCard.tsx
│   │   ├── hooks/
│   │   │   └── useDashboard.ts    # Session state + SSE client
│   │   └── types.ts               # ChartSpec, DashboardState, Turn
│   └── package.json
├── .env.example
└── docker-compose.yml             # Backend + optional local Postgres for dev
```

---

## 12. Configuration

```env
# .env
DATABASE_URL=postgresql://readonly_user:password@localhost:5432/mydb
ANTHROPIC_API_KEY=sk-ant-...
SCHEMA_REFRESH_CRON=0 2 * * *   # 2am daily
MAX_ROWS=1000
LOG_LEVEL=INFO                   # DEBUG to see full prompts
PORT=8000
```

**Required: read-only database user setup**

The `DATABASE_URL` must use a user with `SELECT`-only privileges. The app will refuse to start if the connected user has write access.

```sql
-- Run as a superuser on your PostgreSQL instance
CREATE USER readonly_user WITH PASSWORD 'your-password';
GRANT CONNECT ON DATABASE mydb TO readonly_user;
GRANT USAGE ON SCHEMA public TO readonly_user;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO readonly_user;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO readonly_user;
-- Ensure future tables are also covered:
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO readonly_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON SEQUENCES TO readonly_user;
-- Explicitly deny writes (belt-and-suspenders):
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA public FROM readonly_user;
```

Do **not** use a superuser, an admin user, or the database owner as the `DATABASE_URL` user. The app enforces this at startup.
