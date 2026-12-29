"""Checks for the new AI-powered features and endpoints."""
from fastapi.testclient import TestClient
from bombifind_agent import DEFAULT_DB
from features import ai_summary, dataset_pulse, schema_tour, suggest_questions
from bombifind_server import app


def main():
    tour = schema_tour(DEFAULT_DB)
    names = [t["name"] for t in tour["tables"]]
    assert set(names) == {"customers", "products", "employees", "orders"}, names
    assert all(t["rows"] > 0 and t["columns"] for t in tour["tables"])

    pulse = dataset_pulse(DEFAULT_DB)
    assert pulse["metrics"]["orders"] == 120
    assert pulse["metrics"]["customers"] == 10
    assert "120 orders" in pulse["headline"]

    qs = suggest_questions(DEFAULT_DB)
    assert len(qs) == 5 and all(isinstance(q, str) for q in qs)
    assert "120" in ai_summary(DEFAULT_DB)

    client = TestClient(app)
    assert client.get("/api/schema").json()["tables"]
    assert len(client.get("/api/suggestions").json()["questions"]) == 5
    assert client.get("/api/pulse").json()["metrics"]["orders"] == 120
    assert client.get("/health").json()["local_llm"] == "Qwen/Qwen2.5-1.5B-Instruct"

    print("AI EXTRA FEATURES CHECKS PASSED")


if __name__ == "__main__":
    main()
