# backend/tests/test_schema_service.py
import pytest
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from schema_service import build_prompt_context, ColumnInfo

def _make_schema():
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
