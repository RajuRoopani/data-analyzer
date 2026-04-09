"""FastAPI MVP — natural language to chart, plain JSON responses."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from chart_classifier import classify_chart
from config import get_settings
from models import Turn
from nl_to_sql import nl_to_sql
from query_executor import execute_query, ExecutionResult
from schema_service import build_prompt_context, get_cached_schema, load_schema, verify_readonly

logging.basicConfig(level=get_settings().log_level)
logger = logging.getLogger(__name__)


# ── Request / Response models (MVP-simple) ────────────────────────────────────

class QueryRequest(BaseModel):
    query: str
    history: list[Turn] = []


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info("Starting data-analyzer backend...")

    try:
        await verify_readonly(settings.database_url)
        logger.info("Read-only access verified.")
    except Exception as exc:
        logger.error("Read-only check failed: %s", exc)
        raise

    try:
        await load_schema(settings.database_url)
        logger.info("Schema loaded.")
    except Exception as exc:
        logger.error("Schema load failed: %s", exc)
        raise

    yield
    logger.info("Shutting down.")


# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(title="Data Analyzer API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/schema")
async def get_schema():
    schema = get_cached_schema()
    if not schema:
        raise HTTPException(status_code=503, detail="Schema not loaded yet.")
    result = {}
    for table_name, info in schema.items():
        cols = info.get("columns", []) if isinstance(info, dict) else info
        result[table_name] = [c.__dict__ for c in cols]
    return {"tables": result}


@app.post("/query")
async def query(request: QueryRequest):
    """
    POST { "query": "...", "history": [...] }
    Returns { sql, chart_type, columns, rows, error }
    """
    schema = get_cached_schema()
    if not schema:
        raise HTTPException(status_code=503, detail="Schema not loaded. Try again shortly.")

    schema_context = build_prompt_context(schema)

    # Build conversation history for multi-turn context
    history: list[dict] = []
    for turn in request.history:
        if turn.sql:
            history.append({"role": "assistant", "content": turn.sql})
        history.append({"role": "user", "content": turn.query})

    # 1. NL → SQL
    try:
        sql = await nl_to_sql(request.query, schema_context, history or None)
    except ValueError as exc:
        return {"sql": None, "chart_type": None, "columns": [], "rows": [], "error": str(exc)}

    # 2. Execute SQL (returns our QueryResult dataclass from query_executor)
    try:
        result = await execute_query(sql)
    except RuntimeError as exc:
        return {"sql": sql, "chart_type": None, "columns": [], "rows": [], "error": str(exc)}

    # 3. Classify chart
    chart_type = classify_chart(result.rows, result.columns, request.query)

    return {
        "sql": sql,
        "chart_type": chart_type,
        "columns": [c.model_dump() for c in result.columns],
        "rows": result.rows,
        "error": None,
    }
