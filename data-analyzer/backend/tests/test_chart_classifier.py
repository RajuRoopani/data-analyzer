# backend/tests/test_chart_classifier.py
import pytest
from models import ColumnMeta
from chart_classifier import classify_chart

def cols(*specs) -> list[ColumnMeta]:
    """Helper: specs are (name, type) tuples."""
    return [ColumnMeta(name=n, type=t) for n, t in specs]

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
