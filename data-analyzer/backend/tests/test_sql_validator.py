# backend/tests/test_sql_validator.py
import pytest
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sql_validator import validate_sql, ValidationError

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

def test_limit_appended_when_missing():
    sql = validate_sql("SELECT * FROM orders", max_rows=1000)
    assert "LIMIT 1000" in sql.upper()

def test_limit_not_doubled_when_present():
    sql = validate_sql("SELECT * FROM orders LIMIT 50", max_rows=1000)
    assert sql.upper().count("LIMIT") == 1
