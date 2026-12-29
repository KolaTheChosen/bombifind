"""AG-UI 1.0 HTTP/SSE server for Bombifind.

Start with:
    uvicorn bombifind_server:app --host 127.0.0.1 --port 8765

OpenBot connection: New Bot > Bring your own agent > http://127.0.0.1:8765/
"""

import os
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse

from ag_ui.core.events import (
    RunStartedEvent,
    RunFinishedEvent,
    RunErrorEvent,
    TextMessageStartEvent,
    TextMessageContentEvent,
    TextMessageEndEvent,
)
from ag_ui.encoder import EventEncoder

from ai_agent import AlphaAgent
from bombifind_agent import DEFAULT_DB
from features import ai_summary, dataset_pulse, schema_tour, suggest_questions

HERE = os.path.dirname(os.path.abspath(__file__))

app = FastAPI(title="Bombifind", description="Read-only, database-only SQLite AG-UI agent (Alpha)")
agent = AlphaAgent(os.environ.get("BOMBIFIND_DB", DEFAULT_DB))
encoder = EventEncoder()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "read_only": True,
        "database_only": True,
        "mode": "llm" if agent.llm_enabled else "deterministic",
        "agent": "Alpha (Bombifind)",
        "persona": "Conversational, thoughtful, database-only",
        "local_llm": agent.local_model_name,
        "max_rows": 50,
    }


@app.get("/api/schema")
def api_schema():
    """AI-friendly schema tour: tables, row counts, columns and meanings."""
    return schema_tour(os.environ.get("BOMBIFIND_DB", DEFAULT_DB))


@app.get("/api/suggestions")
def api_suggestions():
    """Context-aware question suggestions for the current database."""
    return {
        "questions": suggest_questions(os.environ.get("BOMBIFIND_DB", DEFAULT_DB)),
        "summary": ai_summary(os.environ.get("BOMBIFIND_DB", DEFAULT_DB)),
    }


@app.get("/api/pulse")
def api_pulse():
    """Headline metrics computed from the live database."""
    return dataset_pulse(os.environ.get("BOMBIFIND_DB", DEFAULT_DB))


def _extract_question(payload: dict) -> str:
    messages = payload.get("messages") or []
    for msg in reversed(messages):
        if msg.get("role") in ("user", None):
            content = msg.get("content")
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, list):
                parts = [
                    c.get("text", "") if isinstance(c, dict) else str(c)
                    for c in content
                    if isinstance(c, dict) and c.get("type") in (None, "text", "input_text")
                ]
                return " ".join(p for p in parts if p).strip()
    return ""


@app.post("/")
async def run_agent(request: Request):
    try:
        payload = await request.json()
    except Exception as exc:
        return JSONResponse({"error": f"Invalid JSON body: {exc}"}, status_code=400)

    if not isinstance(payload, dict):
        return JSONResponse(
            {"error": "RunAgentInput must be a JSON object"},
            status_code=400,
        )

    thread_id = str(payload.get("threadId") or "default")
    run_id = str(payload.get("runId") or uuid.uuid4())
    question = _extract_question(payload)
    accept = request.headers.get("accept", "")
    if not question:
        return JSONResponse(
            {"error": "RunAgentInput must include a user message with text"},
            status_code=400,
        )

    async def event_stream():
        try:
            yield encoder.encode(
                RunStartedEvent(threadId=thread_id, runId=run_id)
            )
            message_id = f"msg_{uuid.uuid4().hex}"
            result = agent.ask(question)
            answer = result["answer"] or "No answer produced."
            # Show Alpha's short reasoning steps in OpenBot chat.
            steps = result.get("thinking") or []
            if steps:
                answer = "Thinking:\n" + "\n".join("- " + s for s in steps) + "\n\n" + answer
            # Include the masked row table so OpenBot users can see the data,
            # while keeping all PII values masked as ***.
            if result["rows"]:
                import json

                answer += "\n\nRows (PII masked):\n" + json.dumps(result["rows"], indent=2)
            yield encoder.encode(
                TextMessageStartEvent(messageId=message_id, role="assistant")
            )
            yield encoder.encode(
                TextMessageContentEvent(messageId=message_id, delta=answer)
            )
            yield encoder.encode(TextMessageEndEvent(messageId=message_id))
            yield encoder.encode(
                RunFinishedEvent(threadId=thread_id, runId=run_id)
            )
        except Exception as exc:
            yield encoder.encode(
                RunErrorEvent(message=f"Bombifind failed: {exc}", code="INTERNAL_ERROR")
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Accept": accept or "text/event-stream",
        },
    )


@app.get("/")
def root():
    return RedirectResponse(url="/ui")


@app.get("/ui")
def ui():
    return FileResponse(os.path.join(HERE, "ui.html"))


@app.get("/icon.png")
def icon_png():
    return FileResponse(os.path.join(HERE, "icon.png"))


@app.post("/api/ask")
async def api_ask(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse(
            {"error": "RunAgentInput must be a JSON object"}, status_code=400
        )
    question = payload.get("question")
    if not isinstance(question, str) or not question.strip():
        return JSONResponse(
            {"error": "RunAgentInput must include a question"}, status_code=400
        )
    result = agent.ask(question.strip())
    resp = {
        "agent": result.get("agent") or "Alpha",
        "answer": result.get("answer") or "No answer produced.",
        "thinking": result.get("thinking") or [],
        "resolved_question": result.get("resolved_question") or question.strip(),
        "explanation": result.get("explanation") or "",
        "sql": result.get("sql") or "",
        "rows": result.get("rows") or [],
        "truncated": bool(result.get("truncated", False)),
        "mode": result.get("mode", "deterministic"),
        "llm_enabled": bool(result.get("llm_enabled")),
        "local_model": result.get("local_model"),
    }
    if result.get("error"):
        resp["error"] = result["error"]
    return resp


@app.on_event("shutdown")
def shutdown():
    agent.close()
