"""Local LLM bridge for Alpha (Bombifind).

Talks to the free local model server at local_llm.py (Qwen2.5-1.5B-Instruct)
over a simple OpenAI-compatible HTTP endpoint. No key, no cloud, no cost.

The model is used ONLY for:
  1. Short, in-character phrasing of Alpha's answers (personality).
  2.可选的 SQL drafting, always re-validated by Bombifind's read-only guard.
  3. Explaining schema / results in plain language.

Hard safety rules are enforced in Python, never trusted to the model:
  - Every SQL string goes through validate_readonly_sql + execute_readonly.
  - PII is masked by mask_text / mask_rows after the model sees any text.
  - Off-topic and write-intent messages are blocked before the model is called.
  - The model output is length-capped and stripped of code fences.
"""

import json
import os
import re
import urllib.request

DEFAULT_LLM_URL = os.environ.get("BOMBIFIND_LOCAL_LLM", "http://127.0.0.1:8766")
TIMEOUT = 45

SYSTEM_PROMPT = (
    "You are Alpha, the assistant built into Bombifind, a read-only SQLite database tool. "
    "Personality: warm, sharp, concise, lightly witty, a little dry. "
    "You answer ONLY about the database tables: customers, products, employees, orders. "
    "Never invent numbers, facts, names, or tables. Never give personal data such as "
    "emails, phone numbers, or national IDs. Never write or change data. "
    "If asked about anything outside the database, politely decline in one sentence. "
    "Keep replies to 1-3 short sentences."
)


def llm_available(url: str = DEFAULT_LLM_URL) -> bool:
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=2) as r:
            return json.load(r).get("status") == "ok"
    except Exception:
        return False


def chat(messages: list[dict], max_tokens: int = 220, temperature: float = 0.35,
         url: str = DEFAULT_LLM_URL) -> str:
    """Call the local model. Returns '' if unavailable or on error."""
    body = json.dumps({
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }).encode()
    req = urllib.request.Request(
        url.rstrip("/") + "/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = json.load(r)
        return (data["choices"][0]["message"]["content"] or "").strip()
    except Exception:
        return ""


def polish_answer(question: str, facts: str, url: str = DEFAULT_LLM_URL) -> str:
    """Ask the local model to phrase verified facts in Alpha's voice.

    `facts` is already computed from real query results; the model may only
    rephrase it, never add new numbers or claims.
    """
    text = chat(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Rewrite these verified facts in your own warm, concise voice. "
                    "Use every number exactly as given. Add no new facts.\n"
                    f"Question: {question}\nVerified facts: {facts}"
                ),
            },
        ],
        max_tokens=180,
        temperature=0.4,
        url=url,
    )
    text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    if not text or len(text) > 600:
        return ""
    # Guard against hallucinated extra numbers: every number in the reply
    # must appear in the verified facts.
    fact_nums = set(re.findall(r"\d+(?:[.,]\d+)?", facts))
    reply_nums = set(re.findall(r"\d+(?:[.,]\d+)?", text))
    if reply_nums - fact_nums:
        return ""
    return text
