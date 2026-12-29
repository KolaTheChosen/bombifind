# Contributing to Bombifind

Bombifind is a read-only natural-language-to-SQL application with an in-project conversational AI assistant (Alpha). Keep it simple, safe and testable.

## Process

1. Create the demo database if missing: `python create_demo_db.py`.
2. Install dependencies: `pip install -r requirements.txt`.
3. Make a small, focused change. Never weaken the read-only guard, the 50-row cap, or PII masking.
4. Run all checks before committing:

```powershell
python test_bombifind.py
python test_server.py
python test_web.py
python test_ai_agent.py
```

5. Commit with a plain message and no co-author trailer. Push to `main`.

## Where things live

- `bombifind_agent.py`: read-only SQL guard, PII masking, schema-driven question mapping, optional `askmedb` LLM path.
- `ai_agent.py`: Alpha's conversational loop, personality, short thinking steps, follow-up memory, and database-only scope check wrapping `BombifindAgent`.
- `bombifind_server.py`: FastAPI app (`POST /` AG-UI SSE, `POST /api/ask`, `GET /ui`, `GET /health`).
- `ui.html`: black-and-white browser chat page.
- `create_demo_db.py`: regenerates `bombifind_demo.db` (gitignored).
- `test_*.py`: plain Python checks, no test runner needed.

## Safety rules

- All SQL must go through `execute_readonly` (`mode=ro` + single-SELECT guard + `set_authorizer` allowlist).
- Alpha stays database-only: greetings and identity questions get persona replies, off-topic messages are declined, follow-ups resolve against remembered questions, and no response may invent facts outside the database.
- Never expose raw email, phone, or national ID values. Use `mask_rows` / `mask_text`.
- Never commit secrets, `.env`, `__pycache__`, or the generated DB file.
