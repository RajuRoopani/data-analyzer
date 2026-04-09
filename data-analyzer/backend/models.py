# backend/models.py
from __future__ import annotations
from pydantic import BaseModel
from typing import Any, Literal, Optional


class Turn(BaseModel):
    """One round of conversation: the user's NL query and the SQL it produced."""
    query: str
    sql: str = ""


class QueryRequest(BaseModel):
    nl_query: str
    conversation_history: list[Turn] = []


class ColumnMeta(BaseModel):
    name: str
    type: str  # e.g. "integer", "text", "timestamp"


class QueryResult(BaseModel):
    sql: str
    explanation: str
    rows: list[dict[str, Any]]
    column_metadata: list[ColumnMeta]
    row_count: int
    truncated: bool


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
    summary: str
    data: list[dict[str, Any]]
    x_key: Optional[str] = None
    y_key: Optional[str] = None
    group_key: Optional[str] = None
    value_key: Optional[str] = None
    x_label: Optional[str] = None
    y_label: Optional[str] = None
    color: str = "#6c63ff"
    sql: str = ""
    row_count: int = 0
    truncated: bool = False


class SSEEvent(BaseModel):
    type: Literal["status", "chart", "clarification", "error"]
    msg: Optional[str] = None
    spec: Optional[ChartSpec] = None
    text: Optional[str] = None


class RenderRequest(BaseModel):
    nl_query: str
    sql: str
    rows: list[dict[str, Any]]
    column_metadata: list[ColumnMeta]
    row_count: int
    truncated: bool
