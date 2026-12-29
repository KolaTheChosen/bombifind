"""AI-powered extras for Bombifind's Alpha assistant.

All insights come from real read-only queries. The local LLM (if running)
only phrases verified facts, never invents numbers or tables.
"""

import re

from bombifind_agent import execute_readonly, mask_rows
from local_llm import llm_available, chat as llm_chat

HERO_QUESTION = "What can you tell me about this database?"


def schema_tour(db_path: str) -> dict:
    """Describe the tables and give a one-line human meaning for each."""
    _, rows, _ = execute_readonly(
        db_path,
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name",
        50,
    )
    meanings = {
        "customers": "people who signed up, with contact details masked",
        "products": "items for sale with categories and prices",
        "employees": "staff, their departments and salaries",
        "orders": "sales transactions linking customers, products and staff",
    }
    tables = []
    for (name,) in rows:
        cols, _, _ = execute_readonly(db_path, f"SELECT * FROM {name} LIMIT 1", 1)
        _, count_rows, _ = execute_readonly(db_path, f"SELECT COUNT(*) FROM {name}", 1)
        tables.append(
            {
                "name": name,
                "rows": count_rows[0][0] if count_rows else 0,
                "columns": cols,
                "meaning": meanings.get(name, "stored records"),
            }
        )
    return {"tables": tables}


def dataset_pulse(db_path: str) -> dict:
    """Compute a few headline numbers directly from the database."""
    checks = [
        ("customers", "SELECT COUNT(*) FROM customers", "customers"),
        ("products", "SELECT COUNT(*) FROM products", "products"),
        ("employees", "SELECT COUNT(*) FROM employees", "employees"),
        ("orders", "SELECT COUNT(*) FROM orders", "orders"),
        ("completed_orders", "SELECT COUNT(*) FROM orders WHERE status='completed'", "completed orders"),
        ("completed_revenue", "SELECT ROUND(SUM(total_amount), 2) FROM orders WHERE status='completed'", "completed revenue"),
    ]
    metrics = {}
    for key, sql, label in checks:
        _, rows, _ = execute_readonly(db_path, sql, 1)
        metrics[key] = rows[0][0] if rows else 0
    return {"metrics": metrics, "headline": (
        f"{metrics['orders']} orders, {metrics['completed_orders']} completed, "
        f"{metrics['completed_revenue']} in completed revenue, "
        f"{metrics['customers']} customers, {metrics['products']} products, "
        f"{metrics['employees']} employees."
    )}


def suggest_questions(db_path: str, limit: int = 5) -> list[str]:
    """Context-aware question suggestions based on real tables."""
    _, rows, _ = execute_readonly(
        db_path,
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name",
        50,
    )
    names = {r[0] for r in rows}
    pool = []
    if "orders" in names:
        pool += [
            "How many orders do we have?",
            "Orders by status",
            "Monthly revenue",
            "What is total completed revenue?",
            "Show me the latest 5 orders",
        ]
    if "customers" in names:
        pool += [
            "How many customers do we have?",
            "Show me customer details",
            "Top customers by completed spend",
        ]
    if "products" in names:
        pool += ["Top 3 products by price", "Products by category"]
    if "employees" in names:
        pool += ["Average salary by department", "Show me employee details"]
    return pool[:limit]


def ai_summary(db_path: str) -> str:
    """Short headline about the dataset, optionally phrased by the local model."""
    pulse = dataset_pulse(db_path)
    facts = pulse["headline"]
    if llm_available():
        reply = llm_chat(
            [
                {"role": "system", "content": (
                    "You are Alpha, a concise, warm, lightly witty data assistant. "
                    "Only use the numbers given. Add no new facts. One sentence."
                )},
                {"role": "user", "content": f"Phrase this dataset summary in your voice: {facts}"},
            ],
            max_tokens=90,
        )
        nums = set(re.findall(r"\d+(?:[.,]\d+)?", facts))
        if reply and len(reply) < 300 and not (set(re.findall(r"\d+(?:[.,]\d+)?", reply)) - nums):
            return reply
    return "Alpha's dataset pulse: " + facts
