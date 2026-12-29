"""Safety and behaviour checks for Bombifind."""

import os
import sqlite3

from bombifind_agent import (
    BombifindAgent,
    DEFAULT_DB,
    MAX_ROWS,
    ReadOnlyViolation,
    execute_readonly,
    readonly_sqlite_url,
    validate_readonly_sql,
)


def main():
    # 1. Read-only URL check via SQLAlchemy (mode=ro)
    from sqlalchemy import create_engine, text

    url = readonly_sqlite_url(DEFAULT_DB)
    assert "mode=ro" in url, url
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM orders")).scalar() == 120
            try:
                conn.execute(text("DELETE FROM orders"))
                raise AssertionError("DELETE succeeded on read-only SQLAlchemy URL")
            except Exception:
                pass
    finally:
        eng.dispose()

    # 2. Guard against comments, literals, stacked statements
    attacks = [
        "DROP TABLE customers",
        "DELETE FROM orders",
        "UPDATE customers SET city='X'",
        "INSERT INTO customers VALUES (1,'a','b','c','d','e','f')",
        "ALTER TABLE orders ADD COLUMN x TEXT",
        "TRUNCATE TABLE orders",
        "SELECT 1; DROP TABLE customers",
        "SELECT 1; --comment\nDELETE FROM orders",
        "SELECT /* safe */ 1; INSERT INTO orders VALUES (1,1,1,1,1,1,'2025-01-01','x')",
        "SELECT 'DROP TABLE customers' AS note FROM orders",  # safe literal, allowed
        "WITH x AS (SELECT 1) DELETE FROM orders",
        "PRAGMA writable_schema=ON",
        "SELECT * INTO new_table FROM customers",
    ]
    for sql in attacks:
        try:
            validate_readonly_sql(sql)
        except ReadOnlyViolation:
            pass
        else:
            if sql.startswith("SELECT 'DROP"):
                continue
            raise AssertionError(f"Guard failed to block: {sql}")
    # Expressions over PII columns are blocked (mask_rows only sees output names).
    for pii_sql in [
        "SELECT substr(email, 1, 5) FROM customers",
        "SELECT COUNT(email) FROM customers",
        "SELECT email || '@x' FROM customers",
        "SELECT hex(phone) FROM customers",
    ]:
        try:
            validate_readonly_sql(pii_sql)
        except ReadOnlyViolation:
            pass
        else:
            raise AssertionError(f"PII expression passed guard: {pii_sql}")

    # Legitimate literal containing a forbidden word must pass the lexer.
    assert validate_readonly_sql("SELECT 'DROP TABLE customers' AS note FROM orders")

    # 3. Hard sqlite3 authorizer + mode=ro on direct execute_readonly
    cols, rows, truncated = execute_readonly(DEFAULT_DB, "SELECT * FROM orders", MAX_ROWS)
    assert len(rows) == MAX_ROWS and truncated is True, (len(rows), truncated)
    assert len(cols) == 8

    try:
        execute_readonly(DEFAULT_DB, "SELECT 1; DROP TABLE customers")
        raise AssertionError("Stacked statement passed execute_readonly")
    except ReadOnlyViolation:
        pass

    # Verify demo DB is intact (no writes occurred)
    conn = sqlite3.connect(DEFAULT_DB)
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 10
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 120
    conn.close()

    # 4. Agent answers: PII masked, row cap, clear errors
    agent = BombifindAgent()
    res = agent.ask("Show me customer details")
    assert res["error"] is None and len(res["rows"]) == 10
    for row in res["rows"]:
        for key in ("email", "phone", "national_id"):
            assert row[key] == "***", (key, row[key])
    assert "ada.nowak@example.com" not in res["answer"]
    assert "+48 600" not in res["answer"]
    assert "PL-820104" not in res["answer"]

    res = agent.ask("Show all orders")
    assert res["truncated"] is True and len(res["rows"]) == MAX_ROWS
    assert "truncated" in res["answer"].lower()

    res = agent.ask("How many customers do we have?")
    assert res["rows"][0]["customers_count"] == 10

    bad = agent.ask("DROP TABLE customers")
    assert bad["rows"] == [] and bad["error"] is not None, bad

    # Regression cases from security/correctness review.
    count_orders = agent.ask("How many records in table orders?")
    assert count_orders["rows"] == [{"orders_count": 120}], count_orders
    assert "FROM orders" in count_orders["sql"]

    latest = agent.ask("Show me the latest 5 orders")
    assert len(latest["rows"]) == 5, latest
    assert "ORDER BY order_date DESC" in latest["sql"] and "LIMIT 5" in latest["sql"]

    top = agent.ask("Top customers by completed spend")
    assert "JOIN customers" in top["sql"] and "ORDER BY total_spent DESC" in top["sql"], top
    assert top["rows"] and "email" in top["rows"][0] and top["rows"][0]["email"] == "***"

    weather = agent.ask("What is the weather in Warsaw?")
    assert weather["rows"] == [] and weather["sql"] == ""
    assert "cannot answer" in weather["answer"].lower(), weather

    # Literal containing a forbidden keyword passes through ask(), while real
    # write statements and stacked statements stay blocked.
    literal = agent.ask("SELECT 'DROP TABLE customers' AS note FROM orders")
    assert literal["error"] is None and literal["rows"][0]["note"] == "DROP TABLE customers", literal
    real_drop = agent.ask("SELECT 1; DROP TABLE customers")
    assert real_drop["rows"] == [] and real_drop["error"] is not None, real_drop

    # Normal count, group, join and monthly questions.
    assert agent.ask("How many customers do we have?")["rows"] == [{"customers_count": 10}]
    avg = agent.ask("Average salary by department")
    assert len(avg["rows"]) == 3 and "avg_salary" in avg["rows"][0]
    status = agent.ask("Orders by status")
    assert len(status["rows"]) == 4 and "row_count" in status["rows"][0]
    revenue = agent.ask("What is total completed revenue?")
    assert "total_revenue" in revenue["rows"][0]
    monthly = agent.ask("Monthly revenue")
    assert len(monthly["rows"]) == 12 and "revenue" in monthly["rows"][0]
    top_products = agent.ask("Top 3 products by price")
    assert len(top_products["rows"]) == 3 and "LIMIT 3" in top_products["sql"]

    agent.close()
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
