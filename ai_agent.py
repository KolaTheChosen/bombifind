"""In-project AI assistant layer for BombiGet (the 'Flint' style agent).

This module wraps BombiGetAgent with a small, inspectable agent loop:
  1. Take a plain question.
  2. Ask the underlying SQL agent for a guarded read-only answer.
  3. Return a compact, structured response with a plain-language explanation,
     the raw answer, the SQL, the masked rows, and the safety mode.

When BOMBIGET_LLM_MODEL and a provider key are set, the underlying agent uses
askmedb + LiteLLM to generate SQL with up to 3 self-correction attempts. Every
generated statement still passes through BombiGet's read-only guard, 50-row cap
and PII masking. Without a key, the same loop runs on the deterministic mapper,
so the project works offline out of the box.

No secrets are stored in this file; keys are read from environment variables.
"""

import os

from bombiget_agent import BombiGetAgent, DEFAULT_DB, MAX_ROWS


class FlintAgent:
    """A lightweight, read-only data analyst agent living inside BombiGet."""

    def __init__(self, db_path: str = DEFAULT_DB, llm_model: str | None = None):
        self.name = "Flint"
        self.core = BombiGetAgent(db_path=db_path, llm_model=llm_model)
        self.max_rows = MAX_ROWS

    @property
    def llm_enabled(self) -> bool:
        return bool(self.core.llm_model)

    def run(self, question: str) -> dict:
        """Run one question through the agent loop and return a structured result."""
        result = self.core.ask(question)
        return {
            "agent": self.name,
            "question": question,
            "explanation": result.get("explanation") or "",
            "answer": result.get("answer") or "",
            "sql": result.get("sql") or "",
            "rows": result.get("rows") or [],
            "truncated": bool(result.get("truncated", False)),
            "mode": result.get("mode", "deterministic"),
            "llm_enabled": self.llm_enabled,
            "error": result.get("error"),
        }

    def ask(self, question: str) -> dict:
        """Compatibility alias for BombiGetAgent.ask()."""
        return self.core.ask(question)

    def close(self):
        self.core.close()


if __name__ == "__main__":
    agent = FlintAgent()
    for q in [
        "How many orders do we have?",
        "Show me customer details",
    ]:
        out = agent.run(q)
        print(f"Q: {q}")
        print("  Explanation:", out["explanation"])
        print("  Answer:     ", out["answer"])
        print("  LLM mode:   ", out["llm_enabled"])
