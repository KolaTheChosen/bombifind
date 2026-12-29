"""In-project AI assistant layer for BombiGet (the 'Flint' style agent).

This module wraps BombiGetAgent with a small, inspectable agent loop:
  1. Classify the message: database question, small talk, or out-of-scope.
  2. For database questions, ask the underlying SQL agent for a guarded
     read-only answer.
  3. Reply in a consistent, friendly voice with a plain-language explanation,
     the raw answer, the SQL, the masked rows, and the safety mode.

Flint is deliberately database-only: greetings get a warm hello with a nudge
toward the data, and anything unrelated to the database gets a polite refusal.
No general-purpose chat, no invented facts, no writing to the database.

When BOMBIGET_LLM_MODEL and a provider key are set, the underlying agent uses
askmedb + LiteLLM to generate SQL with up to 3 self-correction attempts. Every
generated statement still passes through BombiGet's read-only guard, 50-row cap
and PII masking. Without a key, the same loop runs on the deterministic mapper,
so the project works offline out of the box.

No secrets are stored in this file; keys are read from environment variables.
"""

import os
import re

from bombiget_agent import BombiGetAgent, DEFAULT_DB, MAX_ROWS

PERSONA = "Flint"

# Short greetings / thanks / small talk. Answer warmly, never pretend to chat
# about anything outside the database.
GREETINGS = re.compile(
    r"^\s*(?:hi|hey|hello|yo|sup|howdy|good\s+(?:morning|afternoon|evening)|"
    r"thanks|thank\s+you|thx|cheers|nice|ok|okay|cool|great|bye|goodbye|"
    r"who\s+are\s+you|what\s+are\s+you|what\s+can\s+you\s+do|help)\s*[!?.,]*\s*$",
    re.IGNORECASE,
)

# Anything matching these topics is off-limits even if it mentions a table word.
OFF_TOPIC = re.compile(
    r"\b(weather|forecast|news|politics|president|election|joke|jokes|"
    r"recipe|recipes|pierogi|football|soccer|movie|movies|song|music|"
    r"translate|translation|write\s+(?:a|me|an)\s+(?:poem|story|essay|letter|email)|"
    r"code\s+review|your\s+name|my\s+name|date\s+of\s+birth|horoscope|"
    r"how\s+are\s+you|what\s+time\s+is\s+it|current\s+time|today'?s\s+date|"
    r"internet|search\s+the\s+web|browse|calculator)\b",
    re.IGNORECASE,
)

# Positive signals that the user is asking about data in this database.
DATA_TERMS = re.compile(
    r"\b(?:select|schema|tables?|columns?|rows?|records?|data|database|db|"
    r"customers?|products?|employees?|orders?|revenue|sales|salary|salaries|"
    r"department|status|price|amount|count|average|avg|sum|total|top|latest|"
    r"newest|oldest|group|monthly|by\s+month|completed|signup|hire)\b",
    re.IGNORECASE,
)


def classify_message(text: str) -> str:
    """Return 'greeting', 'off_topic', or 'database'.

    The rule is conservative: if there is no clear database signal, Flint does
    not guess or try to answer from general knowledge.
    """
    q = (text or "").strip()
    if not q:
        return "off_topic"
    if GREETINGS.match(q):
        return "greeting"
    if OFF_TOPIC.search(q) and not re.match(r"^\s*SELECT\b", q, re.IGNORECASE):
        return "off_topic"
    if DATA_TERMS.search(q) or re.match(r"^\s*SELECT\b", q, re.IGNORECASE):
        return "database"
    return "off_topic"


def _reply(kind: str, answer: str) -> dict:
    """Shape a persona-consistent reply for non-query messages."""
    explanations = {
        "greeting": "Flint is a database-only assistant, ready for a data question.",
        "off_topic": "Flint only answers questions about this database.",
    }
    return {
        "agent": PERSONA,
        "question": "",
        "explanation": explanations[kind],
        "answer": answer,
        "sql": "",
        "rows": [],
        "truncated": False,
        "mode": "guard",
        "llm_enabled": False,
        "error": None,
    }


def _voice(answer: str, ok: bool) -> str:
    """Add a light, consistent personality without changing the facts."""
    if not answer:
        return answer
    if not ok:
        # Refusals / blocks get a short friendly framing, keeping the exact reason.
        if answer.startswith("Blocked:"):
            return "Nice try. " + answer
        if "cannot answer that from this database" in answer:
            return (
                "I only answer questions about the data in this database. "
                "Try asking about customers, products, employees, or orders, "
                "or name a table explicitly."
            )
    return answer


class FlintAgent:
    """A lightweight, read-only, database-only data analyst agent."""

    def __init__(self, db_path: str = DEFAULT_DB, llm_model: str | None = None):
        self.name = PERSONA
        self.core = BombiGetAgent(db_path=db_path, llm_model=llm_model)
        self.max_rows = MAX_ROWS

    @property
    def llm_enabled(self) -> bool:
        return bool(self.core.llm_model)

    def run(self, question: str) -> dict:
        """Run one message through the agent loop and return a structured result."""
        text = (question or "").strip()
        kind = classify_message(text)
        if kind == "greeting":
            return _reply(
                "greeting",
                "Hello, I am Flint. I keep to the database: ask me about "
                "customers, products, employees, or orders and I will fetch "
                "the numbers with personal details masked.",
            )
        if kind == "off_topic":
            return _reply(
                "off_topic",
                "I only answer things about this database. No weather reports, "
                "no small talk outside the data. Ask me about customers, "
                "products, employees, or orders instead.",
            )

        result = self.core.ask(text)
        error = result.get("error")
        return {
            "agent": self.name,
            "question": text,
            "explanation": result.get("explanation") or "",
            "answer": _voice(result.get("answer") or "", ok=not error),
            "sql": result.get("sql") or "",
            "rows": result.get("rows") or [],
            "truncated": bool(result.get("truncated", False)),
            "mode": result.get("mode", "deterministic"),
            "llm_enabled": self.llm_enabled,
            "error": error,
        }

    def ask(self, question: str) -> dict:
        """Compatibility alias for BombiGetAgent.ask(), with persona + scope."""
        return self.run(question)

    def close(self):
        self.core.close()


if __name__ == "__main__":
    agent = FlintAgent()
    for q in [
        "hi",
        "What is the weather in Warsaw?",
        "How many orders do we have?",
        "Show me customer details",
    ]:
        out = agent.run(q)
        print(f"Q: {q}")
        print("  Explanation:", out["explanation"])
        print("  Answer:     ", out["answer"])
        print("  LLM mode:   ", out["llm_enabled"])
