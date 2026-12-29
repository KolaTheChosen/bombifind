"""Alpha: the in-project AI assistant for Bombifind.

Alpha is a conversational, database-grounded assistant. It:
  - Remembers the last topic / table / question in the conversation so follow-ups
    like "and how many of those are completed?" make sense.
  - Shows short, honest thinking steps (what it understood, what it checked,
    what it concluded) before giving the answer.
  - Has a consistent, warm, lightly witty personality without making things up.
  - Stays strictly inside the database: write attempts are blocked, off-topic
    questions are declined politely, and every claim comes from a real query.

When BOMBIFIND_LLM_MODEL and a provider key are set, the underlying engine uses
askmedb + LiteLLM to generate SQL with up to 3 self-correction attempts. Every
generated statement still passes through Bombifind's read-only guard, 50-row cap
and PII masking. Without a key, the same loop runs on the deterministic mapper,
so Alpha works offline out of the box.

No secrets are stored in this file; keys are read from environment variables.
"""

import os
import re
from collections import deque

from bombifind_agent import BombifindAgent, DEFAULT_DB, MAX_ROWS, mask_text
from local_llm import alpha_reply, llm_available

PERSONA = "Alpha"
MAX_HISTORY = 8

# Short greetings / thanks / small talk. Answer warmly, then steer back to data.
GREETINGS = re.compile(
    r"^\s*(?:hi|hey|hello|yo|sup|howdy|good\s+(?:morning|afternoon|evening)|"
    r"thanks|thank\s+you|thx|cheers|nice|ok|okay|cool|great|bye|goodbye|"
    r"who\s+are\s+you|what\s+are\s+you|what\s+can\s+you\s+do|help|"
    r"how\s+are\s+you|how'?s\s+it\s+going|what'?s\s+up)\s*[!?.,]*\s*$",
    re.IGNORECASE,
)

# Questions about Alpha itself / its capabilities (allowed, persona-grounded).
IDENTITY = re.compile(
    r"\b(who\s+are\s+you|what\s+are\s+you|what\s+can\s+you\s+do|"
    r"how\s+do\s+you\s+work|what\s+do\s+you\s+know|your\s+personality|"
    r"are\s+you\s+(?:an?\s+)?ai|explain\s+yourself)\b",
    re.IGNORECASE,
)

# Anything matching these topics is off-limits even if it mentions a table word.
OFF_TOPIC = re.compile(
    r"\b(weather|forecast|news|politics|president|election|joke|jokes|"
    r"recipe|recipes|football|soccer|movie|movies|song|music|"
    r"translate|translation|write\s+(?:a|me|an)\s+(?:poem|story|essay|letter|email)|"
    r"code\s+review|your\s+name|my\s+name|date\s+of\s+birth|horoscope|"
    r"what\s+time\s+is\s+it|current\s+time|today'?s\s+date|"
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

# Follow-ups that refer back to the previous question / table.
FOLLOWUP = re.compile(
    r"^\s*(?:and|what\s+about|how\s+about|show\s+me\s+(?:those|them|it)|"
    r"those|that|them|it|same|now|then|also|plus|but)\b",
    re.IGNORECASE,
)

THAT = re.compile(r"\b(those|that|them|it|same)\b", re.IGNORECASE)


def classify_message(text: str, has_history: bool = False) -> str:
    """Return 'greeting', 'identity', 'off_topic', or 'database'."""
    q = (text or "").strip()
    if not q:
        return "off_topic"
    if IDENTITY.search(q) and not DATA_TERMS.search(q):
        return "identity"
    if GREETINGS.match(q):
        return "greeting"
    if OFF_TOPIC.search(q) and not re.match(r"^\s*SELECT\b", q, re.IGNORECASE):
        return "off_topic"
    if DATA_TERMS.search(q) or re.match(r"^\s*SELECT\b", q, re.IGNORECASE):
        return "database"
    if has_history and (FOLLOWUP.match(q) or THAT.search(q)):
        return "database"
    return "off_topic"


def _reply(kind: str, answer: str, thinking: list[str], mode: str = "guard") -> dict:
    """Shape a persona-consistent reply for non-query messages."""
    explanations = {
        "greeting": "Alpha is a conversational, database-only assistant.",
        "identity": "Alpha explains how it works, still staying inside the database.",
        "off_topic": "Alpha only answers questions about this database.",
    }
    return {
        "agent": PERSONA,
        "question": "",
        "thinking": thinking,
        "explanation": explanations[kind],
        "answer": answer,
        "sql": "",
        "rows": [],
        "truncated": False,
        "mode": mode,
        "llm_enabled": False,
        "error": None,
    }


def _voice(answer: str, ok: bool) -> str:
    """Add a light, consistent personality without changing the facts."""
    if not answer:
        return answer
    if not ok:
        if answer.startswith("Blocked:"):
            return "Nice try. " + answer
        if "cannot answer that from this database" in answer:
            return (
                "I only answer questions about the data in this database. "
                "Try asking about customers, products, employees, or orders, "
                "or name a table explicitly."
            )
    return answer


def _insight(question: str, rows: list[dict], error) -> str:
    """Generate one concrete, data-grounded observation when the numbers allow it.

    Never invents numbers: every figure comes straight from the returned rows.
    """
    if error or not rows or len(rows) > 12:
        return ""
    q = " " + question.lower() + " "
    first = rows[0]
    # Single aggregated number: add a short, human reading.
    if len(rows) == 1 and len(first) <= 3:
        vals = list(first.values())
        if len(vals) == 1 and isinstance(vals[0], (int, float)):
            col = list(first.keys())[0]
            if "count" in col or "row_count" in col:
                return f"So the current tally is {vals[0]}."
            return f"Reading: {col.replace('_', ' ')} is {vals[0]}."
        if "total_revenue" in first:
            return (
                f"That is {first['total_revenue']} across {first.get('order_count', '?')} "
                "completed orders."
            )
        if "avg_salary" in first:
            return f"Average: {first['avg_salary']}."
    # Status breakdown: point out the top status.
    if "status" in q and "row_count" in first:
        top = max(rows, key=lambda r: r.get("row_count") or 0)
        return f"Most frequent status: {top.get('group_key')} ({top.get('row_count')} rows)."
    # Department / category breakdowns: name the leader.
    if ("by department" in q or "by category" in q) and len(rows) >= 2:
        metric_key = next(
            (k for k in first if k.startswith("avg_") or k.startswith("total_") or k == "revenue"),
            "row_count",
        )
        top = max(rows, key=lambda r: r.get(metric_key) or 0)
        return f"Leading {top.get('group_key')} by {metric_key.replace('_', ' ')}: {top.get(metric_key)}."
    return ""


class AlphaAgent:
    """Alpha: conversational, reasoning, read-only, database-only assistant."""

    def __init__(self, db_path: str = DEFAULT_DB, llm_model: str | None = None):
        self.name = PERSONA
        self.core = BombifindAgent(db_path=db_path, llm_model=llm_model)
        self.max_rows = MAX_ROWS
        self.history: deque[dict] = deque(maxlen=MAX_HISTORY)
        self.local_llm_url = os.environ.get("BOMBIFIND_LOCAL_LLM", "http://127.0.0.1:8766")

    @property
    def llm_enabled(self) -> bool:
        """True when a real language model is available (local or configured)."""
        return bool(self.core.llm_model) or llm_available(self.local_llm_url)

    @property
    def local_model_name(self) -> str:
        if not llm_available(self.local_llm_url):
            return None
        try:
            import json, urllib.request
            with urllib.request.urlopen(self.local_llm_url.rstrip("/") + "/health", timeout=2) as r:
                return json.load(r).get("model")
        except Exception:
            return "local"

    def _remember(self, question: str, result: dict):
        if result.get("error") or result.get("mode") == "guard":
            return
        self.history.append(
            {
                "question": question,
                "sql": result.get("sql", ""),
                "rows": result.get("rows", []),
            }
        )

    def _resolve_followup(self, question: str) -> str:
        """Use the last database question to give follow-ups a real referent."""
        if not self.history or not FOLLOWUP.match(question):
            return question
        last = self.history[-1]
        base = last["question"]
        # Detach a trailing "and ..." into a standalone question about the same topic.
        q = re.sub(r"^\s*(?:and|also|plus|but|now|then)\s+", "", question).strip()
        if not THAT.search(q):
            return q.replace("those", "the").replace("them", "the") if q else base
        topic = re.search(
            r"\b(customers?|products?|employees?|orders?|revenue|salary|salaries|status|department)\b",
            base,
            re.IGNORECASE,
        )
        topic_word = topic.group(1).lower() if topic else "orders"
        q = THAT.sub(topic_word, q)
        # Clean up "of orders are completed" -> "orders are completed".
        q = re.sub(r"\bof\s+(" + re.escape(topic_word) + r")\b", r"\1", q, flags=re.IGNORECASE)
        return q

    def _thinking(self, question: str, kind: str, resolved: str, result: dict) -> list[str]:
        """Short, honest reasoning trace shown before the answer."""
        if kind == "greeting":
            return ["Greeting detected", "Scope check: conversation stays on the database"]
        if kind == "identity":
            return ["Question about Alpha", "Answering from my own capabilities, no data needed"]
        if kind == "off_topic":
            return ["Scope check: no link to this database", "Refusing to guess or invent facts"]
        steps = [f"Understood: {resolved}"]
        if resolved != question:
            steps.append("Resolved the follow-up using the previous question")
        mode = result.get("mode")
        if mode == "guard":
            steps.append("Safety check: read-only guard blocked the request")
        elif mode == "sql":
            steps.append("Checked the read-only SQL guard and 50-row cap")
            steps.append(f"Retrieved {len(result.get('rows') or [])} row(s), PII masked")
        elif result.get("error"):
            steps.append("Could not map this to the schema; no data was invented")
        else:
            steps.append("Matched the question to the live table schema")
            steps.append(
                f"Ran a read-only query ({result.get('mode')}), capped at {MAX_ROWS} rows, PII masked"
            )
        if not result.get("error"):
            steps.append("Checked the result for a useful takeaway")
        return steps

    def _facts_for_model(self, question: str, result: dict, answer: str) -> str:
        rows = result.get("rows") or []
        cols = list(rows[0].keys()) if rows else []
        sample = rows[:5]
        parts = [
            f"Question: {question}",
            f"Rows returned: {len(rows)}",
            f"Truncated to cap: {bool(result.get('truncated'))}",
            f"Columns: {', '.join(cols) if cols else '(none)'}",
            f"Deterministic summary: {answer}",
        ]
        if sample:
            parts.append("Sample rows (PII masked): " + str(sample))
        return mask_text("\n".join(parts))

    def run(self, question: str) -> dict:
        """Run one message through Alpha's loop and return a structured result."""
        text = (question or "").strip()
        kind = classify_message(text, has_history=bool(self.history))

        if kind in ("greeting", "identity", "off_topic"):
            base = {
                "greeting": (
                    "Hey, I'm Alpha. I live inside Bombifind and I only work with what's in this database. "
                    "Ask me about customers, products, employees, or orders and I'll dig in."
                ),
                "identity": (
                    "I'm Alpha, the assistant built into Bombifind. I work only with this read-only database, "
                    "keep results to 50 rows, hide personal details like emails and phone numbers, "
                    "and I can show the SQL evidence behind my answers."
                ),
                "off_topic": (
                    "I can only answer questions about this database. Ask me about customers, products, employees, or orders."
                ),
            }[kind]
            answer = base
            model_used = False
            # Use the LLM for warm personality on greeting/identity; keep off-topic
            # deterministic so the small model can't drift into made-up offers.
            if kind in ("greeting", "identity") and llm_available(self.local_llm_url):
                natural = alpha_reply(kind, text, history=list(self.history), url=self.local_llm_url)
                if natural:
                    answer = natural
                    model_used = True
            out = _reply(kind, answer, self._thinking(text, kind, text, {}))
            out["question"] = text
            out["llm_enabled"] = self.llm_enabled
            out["local_model"] = self.local_model_name if model_used else None
            return out

        resolved = self._resolve_followup(text)
        result = self.core.ask(resolved)
        error = result.get("error")
        answer = _voice(result.get("answer") or "", ok=not error)
        insight = _insight(resolved, result.get("rows") or [], error)
        if insight and insight not in answer:
            answer = answer.rstrip() + " " + insight

        thinking = self._thinking(text, kind, resolved, result)
        model_used = False
        if not error and llm_available(self.local_llm_url):
            facts = self._facts_for_model(resolved, result, answer)
            natural = alpha_reply("database", resolved, facts=facts, history=list(self.history), url=self.local_llm_url)
            if natural:
                answer = natural
                model_used = True
                thinking.append("Answered by local Qwen2.5-1.5B model (grounded in verified database facts)")

        self._remember(text, result)
        return {
            "agent": self.name,
            "question": text,
            "resolved_question": resolved,
            "thinking": thinking,
            "explanation": result.get("explanation") or "",
            "answer": answer,
            "sql": result.get("sql") or "",
            "rows": result.get("rows") or [],
            "truncated": bool(result.get("truncated", False)),
            "mode": result.get("mode", "deterministic"),
            "llm_enabled": self.llm_enabled,
            "local_model": self.local_model_name if model_used else None,
            "error": error,
        }

    def ask(self, question: str) -> dict:
        """Compatibility alias for BombifindAgent.ask(), with persona + scope."""
        return self.run(question)

    def close(self):
        self.core.close()


if __name__ == "__main__":
    agent = AlphaAgent()
    for q in [
        "hi",
        "who are you?",
        "What is the weather in Warsaw?",
        "How many orders do we have?",
        "and how many of those are completed?",
        "Show me customer details",
    ]:
        out = agent.run(q)
        print(f"Q: {q}")
        for step in out["thinking"]:
            print("  *", step)
        print("  Answer:", out["answer"])
        print("  LLM mode:", out["llm_enabled"])
