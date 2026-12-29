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

    # Personality: greetings get a warm hello and a nudge back to the data.
    hi = agent.run("hi")
    assert "Flint" in hi["answer"] and "database" in hi["answer"].lower(), hi
    assert hi["sql"] == "" and hi["rows"] == [] and hi["mode"] == "guard", hi

    # Strict scope: off-topic questions never reach the database or general chat.
    for q in ["What is the weather in Warsaw?", "Tell me a joke", "How are you?"]:
        off = agent.run(q)
        assert "only answer" in off["answer"].lower(), (q, off)
        assert off["sql"] == "" and off["rows"] == [] and off["mode"] == "guard", (q, off)

    # Ambiguous input without a database signal is refused, not guessed.
    vague = agent.run("Tell me something interesting")
    assert "only answer" in vague["answer"].lower(), vague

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
