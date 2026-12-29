"""Checks for the in-project Flint AI agent layer."""

from ai_agent import FlintAgent
from bombiget_agent import DEFAULT_DB


def main():
    agent = FlintAgent(db_path=DEFAULT_DB)
    out = agent.run("How many records in table orders?")
    assert out["agent"] == "Flint", out
    assert out["question"] == "How many records in table orders?"
    assert out["explanation"].startswith("In plain words:"), out
    assert "120" in out["answer"], out
    assert "COUNT" in out["sql"], out
    assert out["mode"] == "deterministic", out
    assert out["llm_enabled"] is False, out
    assert out["error"] is None, out

    blocked = agent.run("DROP TABLE customers")
    assert "Blocked" in blocked["answer"], blocked
    assert blocked["sql"] == "", blocked

    # Compatibility alias used by the AG-UI server.
    alias = agent.ask("How many customers do we have?")
    assert "explanation" in alias and "10" in alias["answer"], alias

    agent.close()
    print("FLINT AI AGENT CHECKS PASSED")


if __name__ == "__main__":
    main()
