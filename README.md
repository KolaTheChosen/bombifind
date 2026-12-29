# BombiGet

Ask a local SQLite database plain questions and get answers back, without the risk of changing anything. BombiGet is a read-only natural-language-to-SQL agent with an [AG-UI 1.0](https://docs.ag-ui.com/) connection for OpenBot, plus a browser chat page and a simple JSON API.

**In one sentence:** BombiGet turns "How many orders did we ship?" into a read-only database query, returns the rows, and hides personal details such as emails, phone numbers and national ID numbers.

It creates a small demo database of customers, products, employees and orders on first run, so you can try it straight away. No API key is needed to start.

---

## Quick start

You need Python 3.10 or newer.

**1. Install the dependencies**

```powershell
pip install -r requirements.txt
```

Or install the packages directly: `pip install fastapi uvicorn sqlalchemy ag-ui-protocol askmedb pillow`.

**2. Create the demo database (skip if `bombiget_demo.db` is already there)**

```powershell
python create_demo_db.py
```

**3. Start the server**

```powershell
uvicorn bombiget_server:app --host 127.0.0.1 --port 8765
```

**4. Check it is alive**

Open `http://127.0.0.1:8765/health` in a browser. You should see:

```json
{"status": "ok", "read_only": true, "database_only": true, "mode": "deterministic", "agent": "Flint (BombiGet)", "persona": "Friendly, concise, database-only", "max_rows": 50}
```

**5. Chat in the browser**

Open `http://127.0.0.1:8765/ui` and type a question. Everything runs on your own machine; nothing leaves it in deterministic mode.

---

## Features

- Schema-driven question mapping: counts, listings, top-N, averages, groups, joins and monthly summaries.
- A plain-language `explanation` for every answer, so you get a simple gloss next to the raw SQL and rows.
- Read-only SQLite (`mode=ro`), single-SELECT guard, SQLite authorizer allowlist, 50-row cap and PII masking.
- Three ways to talk to it: AG-UI 1.0 SSE (`POST /`), JSON API (`POST /api/ask`), and the browser chat (`GET /ui`).

---

## Built-in AI agent (Flint)

BombiGet includes a small in-project AI agent in `ai_agent.py`, called **Flint**. It wraps the guarded SQL agent in a single loop: question -> scope check -> guarded read-only query -> plain-language explanation + answer + SQL + masked rows.

- **Personality:** friendly, concise, and consistent. Greetings like `hi` get a warm hello that points you back to the data. Refusals stay polite and keep the exact safety reason.
- **Database-only scope:** Flint answers only questions about the tables in this database. Small talk, weather, jokes, general knowledge, and ambiguous input are declined without guessing or calling an LLM. Write attempts are blocked by the read-only guard.
- **No key needed (default):** Flint uses the schema-driven mapper offline. `POST /api/ask` returns `"agent": "Flint"` and `/health` shows `"mode": "deterministic"`.
- **With an LLM key:** set `BOMBIGET_LLM_MODEL` (for example `anthropic/claude-haiku-4-5-20251001`) plus the matching provider key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, etc.). Flint then uses `askmedb` + LiteLLM to generate SQL with up to 3 self-correction attempts, still passing every statement through the same read-only guard, 50-row cap and PII masking.

Try the agent directly from Python:

```powershell
python ai_agent.py
```

---

## Questions to try

These work with the generated demo database (after `python create_demo_db.py`):

| Question | What you get |
| --- | --- |
| `How many customers do we have?` | A single count: 10 |
| `Show me customer details` | Customer rows, with emails, phones and national IDs masked as `***` |
| `What is total completed revenue?` | Sum of completed order amounts and the order count |
| `Monthly revenue` | Revenue grouped by month |
| `Average salary by department` | Average salary and row count per department |
| `Orders by status` | Row count for each order status |
| `Top customers by completed spend` | Ranked customers, PII masked |
| `Top 3 products by price` | Highest-priced products |
| `Show me the latest 5 orders` | Five newest orders |
| `What tables are in the database?` | The table names |

You can also type a plain read-only SQL `SELECT` directly, for example `SELECT category, COUNT(*) FROM products GROUP BY category`. It still goes through the same guard, 50-row cap and PII masking.

Questions outside the database, such as `What is the weather in Warsaw?`, or `hi`, get a friendly Flint reply that keeps the conversation on the data. No off-topic chat and no guessed answers.

---

## Connect BombiGet to OpenBot

1. Start the server as shown above and leave it running.
2. In OpenBot: **New Bot > Bring your own agent**.
3. Enter `http://127.0.0.1:8765/` as the agent URL.
4. Open the new bot and ask it something like `How many orders do we have?`.

OpenBot talks to `POST /` using the AG-UI 1.0 event stream. The response streams the answer as text message events, followed by a run-finished event. If anything goes wrong, an AG-UI error event explains why.

---

## API examples

All examples assume the server is running on port 8765.

### Simple JSON endpoint: `POST /api/ask`

```powershell
curl -X POST http://127.0.0.1:8765/api/ask `
  -H "Content-Type: application/json" `
  -d '{"question": "How many customers do we have?"}'
```

The reply includes the plain-language `answer`, the generated `sql`, the masked `rows`, the safety flags such as `truncated` and `mode`, and an `explanation`: a one-sentence plain-words gloss of the question, for example "In plain words: this question asks for a count of records." The browser UI shows this explanation above the answer.

### AG-UI 1.0 stream: `POST /`

```powershell
curl -X POST http://127.0.0.1:8765/ `
  -H "Content-Type: application/json" `
  -H "Accept: text/event-stream" `
  -d '{
    "threadId": "t1",
    "runId": "r1",
    "messages": [
      {"id": "m1", "role": "user", "content": "Show me customer details"}
    ]
  }'
```

The stream emits `RUN_STARTED`, `TEXT_MESSAGE_START`, `TEXT_MESSAGE_CONTENT`, `TEXT_MESSAGE_END`, and `RUN_FINISHED` in that order. When rows are returned, the masked row table is appended to the answer text so chat users can see the data.

### Browser chat: `GET /ui`

Open `http://127.0.0.1:8765/ui` for the built-in black-and-white chat page backed by `/api/ask`. It shows the plain-language explanation, the answer, collapsible SQL and the masked rows.

### Health check: `GET /health`

Returns `status`, `agent`, `read_only`, `database_only`, `persona`, `mode` (`deterministic`, `sql`, `guard`, or `llm`), and `max_rows`.

---

## Safety model

BombiGet is built to answer questions, never to change data. Several independent layers enforce that:

1. **Read-only file handle.** Both the SQLAlchemy connector and the direct SQLite connection open the database with `mode=ro`, so the file cannot be written to even if something slips through.
2. **Single SELECT guard.** Comments and quoted text are stripped before checking. Every statement must start with `SELECT`, may not contain a second statement (no semicolon stacking), and may not use write or schema keywords such as `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `PRAGMA`, or `ATTACH`. A quoted word such as `SELECT 'DROP TABLE customers'` is treated as text, not a command.
3. **SQLite authorizer allowlist.** Execution runs on a second read-only connection with `set_authorizer` allowing only `SELECT`, `READ`, `FUNCTION`, and `RECURSIVE`.
4. **50-row cap.** Queries fetch at most 51 rows; if there are more, results stop at 50 and the answer says they were truncated.
5. **PII masking.** Columns named `email`, `phone`, `national_id`, `ssn`, `passport`, `id_number`, or `pesel`, plus values matching email, phone, or national-ID patterns, become `***` in both rows and answer text.
6. **Write intent rejected early.** Requests like "delete all orders" are refused before any SQL is built, with a clear message.

Schema inspection uses an isolated internal path for the two `PRAGMA` calls needed to read table details; user text can never reach it.

---

## Configuration

| Environment variable | What it does | Default |
| --- | --- | --- |
| `BOMBIGET_DB` | Path to the SQLite database file to query | `bombiget_demo.db` next to the script |
| `BOMBIGET_LLM_MODEL` | Enables optional LLM mode via `askmedb` when set, for example `anthropic/claude-haiku-4-5-20251001` | unset (deterministic mapper) |
| Provider API key | Required only in LLM mode, for example `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` depending on the model | unset |

Set variables in PowerShell before starting the server:

```powershell
$env:BOMBIGET_DB = "C:/path/to/your/database.db"
$env:BOMBIGET_LLM_MODEL = "anthropic/claude-haiku-4-5-20251001"
$env:ANTHROPIC_API_KEY = "your-key"
uvicorn bombiget_server:app --host 127.0.0.1 --port 8765
```

**Deterministic mode (default).** A schema-driven question mapper builds SQL from the words in the question and the real table and column names in the database. It needs no key and no network access, and covers counts, listings, top-N, averages, groups, joins, monthly revenue and plain `SELECT` input.

**Optional LLM mode.** With `BOMBIGET_LLM_MODEL` and a provider key, `askmedb` generates SQL with up to 3 self-correction attempts. Every generated statement still passes through the exact same read-only guard, 50-row cap, and PII masking before you see it.

---

## Tests

```powershell
python test_bombiget.py
python test_server.py
python test_web.py
python test_ai_agent.py
```

`test_bombiget.py` checks the read-only URL, the SQL guard against write attempts and stacked statements, the SQLite authorizer, the 50-row cap, PII masking, and a range of natural-language questions. `test_server.py` checks `/health` and the exact AG-UI SSE event sequence, including masking and blocking a write request. `test_web.py` checks the `/ui` page, `/icon.png`, and the `/api/ask` JSON endpoint. `test_ai_agent.py` checks the in-project Flint agent loop and its read-only guard. See [CONTRIBUTING.md](CONTRIBUTING.md) for the process and safety rules. All scripts are plain Python with no test runner needed.

---

## Project structure

```text
bombiget-app/
  ai_agent.py            # Flint: in-project AI agent loop
  bombiget_agent.py      # Read-only SQL guard, PII masking, question mapper, optional LLM path
  bombiget_server.py     # FastAPI app: POST / (AG-UI SSE), POST /api/ask, GET /ui, GET /health
  create_demo_db.py      # Builds bombiget_demo.db with sample customers, products, employees, orders
  test_bombiget.py       # Safety and behaviour checks
  test_server.py         # End-to-end AG-UI SSE checks
  test_web.py            # Web UI and /api/ask checks
  ui.html                # Built-in browser chat page (served at /ui)
  icon.png, icon.ico, favicon.png   # BombiGet mark (icon.png source, icon.ico multi-size, favicon.png)
  run_app.py             # Launcher that starts the server and opens the browser
  bombiget.spec          # PyInstaller build spec (optional)
  pyproject.toml, requirements.txt
  README.md              # This guide
  CONTRIBUTING.md        # Process and safety rules
  LICENSE                # MIT license
```
`bombiget_demo.db` is created by `python create_demo_db.py` and is not stored in the repository.

---

## License

MIT. See [LICENSE](LICENSE). Copyright (c) 2026 KolaTheChosen.
