"""Checks for the in-project Alpha AI assistant layer."""

from ai_agent import AlphaAgent
from bombifind_agent import DEFAULT_DB


def main():
    agent = AlphaAgent(db_path=DEFAULT_DB)
    out = agent.run("How many records in table orders?")
    assert out["agent"] == "Alpha", out
    assert out["question"] == "How many records in table orders?"
    assert out["explanation"].startswith("In plain words:"), out
    assert "120" in out["answer"], out
    assert "COUNT" in out["sql"], out
    assert out["mode"] == "deterministic", out
    # Local model optional: when running, it phrases verified answers.
    assert isinstance(out["llm_enabled"], bool), out
    assert out["error"] is None, out
    assert len(out["thinking"]) >= 3 and "Understood:" in out["thinking"][0], out

    # Personality: greetings and identity get warm, grounded replies.
    hi = agent.run("hi")
    assert "alpha" in hi["answer"].lower() and any(w in hi["answer"].lower() for w in ("database", "bombifind", "customers", "orders")), hi
    assert hi["sql"] == "" and hi["rows"] == [] and hi["mode"] == "guard", hi
    assert hi["thinking"], hi

    who = agent.run("who are you?")
    assert "Alpha" in who["answer"] and "Bombifind" in who["answer"], who
    assert "read-only" in who["answer"], who
    assert "Question about Alpha" in who["thinking"][0], who

    # Follow-up uses remembered context without asking the user to repeat it.
    first = agent.run("How many orders do we have?")
    assert "120" in first["answer"], first
    follow = agent.run("and how many of those are completed?")
    assert "completed" in follow["resolved_question"].lower(), follow
    assert "48" in follow["answer"], follow
    assert any("Resolved the follow-up" in s for s in follow["thinking"]), follow

    # Strict scope: off-topic questions never reach SQL or general chat.
    for q in ["What is the weather in Warsaw?", "Tell me a joke"]:
        off = agent.run(q)
        assert "only answer" in off["answer"].lower() or "database" in off["answer"].lower(), (q, off)
        assert off["sql"] == "" and off["rows"] == [] and off["mode"] == "guard", (q, off)

    # Small talk gets a friendly in-character response, still no data leakage.
    how = agent.run("How are you?")
    assert "alpha" in how["answer"].lower() or "database" in how["answer"].lower(), how
    assert how["sql"] == "" and how["rows"] == []

    # Ambiguous input without a database signal is refused, not guessed.
    vague = agent.run("Tell me something interesting")
    assert "only" in vague["answer"].lower() or "database" in vague["answer"].lower(), vague

    blocked = agent.run("DROP TABLE customers")
    assert "Blocked" in blocked["answer"], blocked
    assert blocked["sql"] == "", blocked

    # Compatibility alias used by the AG-UI server.
    alias = agent.ask("How many customers do we have?")
    assert "explanation" in alias and "10" in alias["answer"], alias
    assert alias["thinking"], alias

    # Reviewer regression: local LLM phrasing must never add PII or extra numbers.
    from local_llm import _verified_reply

    assert _verified_reply("Email ada.nowak@example.com", "10 customers") == ""
    assert _verified_reply("There are 99 orders", "120 orders") == ""
    assert _verified_reply("Sure thing! Here's how those facts sound: 10 customers", "10 customers") == ""
    assert "10" in _verified_reply("The tally is ten customers.", "10 customers")

    agent.close()
    print("ALPHA AI AGENT CHECKS PASSED")


if __name__ == "__main__":
    main()
