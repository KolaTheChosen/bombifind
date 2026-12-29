# Contributing to BombiGet

BombiGet is a read-only natural-language-to-SQL application with an in-project AI agent (Flint). Keep it simple, safe and testable.

## Process

1. Create the demo database if missing: `python create_demo_db.py`.
2. Install dependencies: `pip install -r requirements.txt`.
3. Make a small, focused change. Never weaken the read-only guard, the 50-row cap, or PII masking.
4. Run all checks before committing:

```powershell
python test_bombiget.py
python test_server.py
python test_web.py
python test_ai_agent.py
```

5. Commit with a plain message and no co-author trailer. Push to `main`.

## Where things live

- `bombiget_agent.py`: read-only SQL guard, PII masking, schema-driven question mapping, optional `askmedb` LLM path.
- `ai_agent.py`: the in-project Flint AI agent loop, personality, and database-only scope check wrapping `BombiGetAgent`.
- `bombiget_server.py`: FastAPI app (`POST /` AG-UI SSE, `POST /api/ask`, `GET /ui`, `GET /health`).
- `ui.html`: black-and-white browser chat page.
- `create_demo_db.py`: regenerates `bombiget_demo.db` (gitignored).
- `test_*.py`: plain Python checks, no test runner needed.

## Safety rules

- All SQL must go through `execute_readonly` (`mode=ro` + single-SELECT guard + `set_authorizer` allowlist).
- Flint stays database-only: greetings redirect to the data, off-topic messages are declined, and no response may invent facts outside the database.
- Never expose raw email, phone, or national ID values. Use `mask_rows` / `mask_text`.
- Never commit secrets, `.env`, `__pycache__`, or the generated DB file.
