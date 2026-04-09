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
    return col.type not in _NUMERIC_TYPES | _DATE_TYPES

def _cardinality(col: ColumnMeta, rows: list[dict]) -> int:
    return len({row.get(col.name) for row in rows if row.get(col.name) is not None})

def _has_pie_keywords(nl_query: str) -> bool:
    lower = nl_query.lower()
    return any(kw in lower for kw in _PIE_KEYWORDS)


def classify_chart(rows: list[dict], columns: list[ColumnMeta], nl_query: str) -> str:
    if not rows or not columns:
        return "DataTable"

    numeric_cols = [c for c in columns if _is_numeric(c)]
    date_cols = [c for c in columns if _is_date(c)]
    text_cols = [c for c in columns if _is_text(c)]

    # MetricCard: single row, single numeric
    if len(rows) == 1 and len(numeric_cols) == 1 and len(columns) <= 2:
        return "MetricCard"

    # LineChart: one date + one numeric
    if len(date_cols) == 1 and len(numeric_cols) == 1 and len(text_cols) == 0:
        return "LineChart"

    # ScatterPlot: two numerics only
    if len(numeric_cols) == 2 and len(text_cols) == 0 and len(date_cols) == 0:
        return "ScatterPlot"

    # One text + one numeric
    if len(text_cols) == 1 and len(numeric_cols) == 1 and len(date_cols) == 0:
        cat_col = text_cols[0]
        cardinality = _cardinality(cat_col, rows)
        if cardinality <= 6 and _has_pie_keywords(nl_query):
            return "PieChart"
        if cardinality > 20:
            return "HorizontalBarChart"
        return "BarChart"

    # Two text + one numeric → GroupedBarChart
    if len(text_cols) == 2 and len(numeric_cols) == 1:
        return "GroupedBarChart"

    # One date + one text + one numeric → LineChart
    if len(date_cols) == 1 and len(text_cols) == 1 and len(numeric_cols) == 1:
        return "LineChart"

    return "DataTable"
