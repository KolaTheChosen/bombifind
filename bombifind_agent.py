"""Bombifind: read-only natural-language SQLite agent.

Safety layers (all enforced before any SQL reaches the database):
  1. Connection URL is forced to SQLite in read-only mode (mode=ro).
  2. Generated SQL is tokenised with comment and string literals removed, then
     checked to be a single SELECT with no forbidden keywords or stacked statements.
  3. Execution uses a second read-only sqlite3 connection with set_authorizer
     allowing SELECT/READ/FUNCTION/RECURSIVE only.
  4. Returned rows are capped at 50 and PII values are masked as ***.

If an LLM key is configured (BOMBIFIND_LLM_MODEL plus a provider API key),
AskMeDBEngine generates the SQL with up to 3 self-correction attempts.
Otherwise a deterministic question-to-SQL mapper answers common questions so
the service works end to end without credentials.
"""

import os
import re
import sqlite3
from urllib.parse import quote, urlparse
from sqlalchemy.engine import make_url

from askmedb import AskMeDBEngine, AskMeDBConfig, AutoSchemaProvider
from askmedb.context.schema import SchemaProvider
from askmedb.db.sqlalchemy_connector import SQLAlchemyConnector

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(HERE, "bombifind_demo.db")
MAX_ROWS = 50
MAX_RETRIES = 3
MASK = "***"

FORBIDDEN = frozenset(
    {
        "DROP", "DELETE", "UPDATE", "INSERT", "ALTER", "TRUNCATE",
        "CREATE", "REPLACE", "ATTACH", "DETACH", "PRAGMA", "VACUUM",
        "REINDEX", "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT",
        "GRANT", "REVOKE", "EXECUTE", "EXEC", "LOAD_EXTENSION",
    }
)

PII_COLUMN_HINTS = ("email", "phone", "national_id", "ssn", "passport", "id_number", "pesel")
PII_VALUE_PATTERNS = [
    re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?:\+\d[\d\s().\-]{7,}\d)"),
    re.compile(r"\b[A-Z]{2}-\d{6}-\d{5}\b"),
]

WRITE_INTENT = re.compile(
    r"\b(drop|delete|update|insert|alter|truncate|create|replace|overwrite|wipe|erase|remove|modify|edit|grant|revoke|attach|detach|vacuum|execute|exec|run sql)\b",
    re.IGNORECASE,
)


class ReadOnlyViolation(ValueError):
    """Raised when SQL is not a single read-only SELECT."""


def readonly_sqlite_url(db_path: str) -> str:
    """Build a SQLAlchemy SQLite URL that opens the file read-only."""
    abs_path = os.path.abspath(db_path)
    if not os.path.isfile(abs_path):
        raise FileNotFoundError(f"SQLite database not found: {abs_path}")
    # SQLAlchemy SQLite URI syntax: sqlite:///file:/abs/path.db?mode=ro&uri=true
    # The 'uri=true' flag makes SQLAlchemy pass the file: URI (with mode=ro)
    # straight to sqlite3.connect, so the handle cannot write to disk.
    encoded = quote(abs_path.replace("\\", "/"), safe="/:")
    return f"sqlite:///file:{encoded}?mode=ro&uri=true"


def strip_comments_and_literals(sql: str) -> str:
    """Replace SQL comments and quoted literals with spaces, preserving tokens."""
    out = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":
            j = sql.find("\n", i + 2)
            i = n if j == -1 else j + 1
            out.append(" ")
        elif ch == "/" and nxt == "*":
            j = sql.find("*/", i + 2)
            if j == -1:
                raise ReadOnlyViolation("Unterminated block comment in SQL")
            i = j + 2
            out.append(" ")
        elif ch in ("'", '"', "`", "["):
            closing = {"'": "'", '"': '"', "`": "`", "[": "]"}[ch]
            i += 1
            while i < n:
                if sql[i] == closing:
                    if i + 1 < n and sql[i + 1] == closing:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            else:
                raise ReadOnlyViolation("Unterminated string literal in SQL")
            out.append(" ")
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def validate_readonly_sql(sql: str) -> str:
    """Return cleaned SQL or raise ReadOnlyViolation. Blocks stacked statements."""
    if not sql or not sql.strip():
        raise ReadOnlyViolation("Empty SQL statement")
    cleaned = strip_comments_and_literals(sql)
    if ";" in cleaned.strip().rstrip(";"):
        raise ReadOnlyViolation("Multiple SQL statements are not allowed")
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", cleaned.upper())
    if not tokens or tokens[0] != "SELECT":
        raise ReadOnlyViolation("Only a single SELECT statement is allowed")
    bad = FORBIDDEN.intersection(tokens)
    if bad:
        raise ReadOnlyViolation(f"Forbidden SQL keyword(s): {', '.join(sorted(bad))}")
    if "INTO" in tokens:
        raise ReadOnlyViolation("SELECT INTO is not allowed")
    if re.search(r"\b(SELECT|WITH)\b.*\bINSERT\b", cleaned, re.IGNORECASE):
        raise ReadOnlyViolation("INSERT inside SELECT is not allowed")
    # Expressions over PII columns (e.g. substr(email,1,5), COUNT(email),
    # email || '@x') can leak personal data because mask_rows only inspects
    # the output column name. Reject them outright.
    pii_words = "|".join(re.escape(h) for h in PII_COLUMN_HINTS)
    pii_func = re.compile(
        r"(?:substr|substring|lower|upper|trim|length|replace|hex|coalesce|ifnull|count|concat|cast)\s*\([^)]*\b(?:"
        + pii_words + r")\b",
        re.IGNORECASE,
    )
    pii_concat = re.compile(r"\b(?:" + pii_words + r")\s*\|\|", re.IGNORECASE)
    select_part = re.split(r"\bFROM\b", cleaned, maxsplit=1, flags=re.IGNORECASE)[0]
    if pii_func.search(select_part) or pii_concat.search(select_part):
        raise ReadOnlyViolation("Expressions over PII columns are not allowed")
    return sql.strip().rstrip(";").strip()


def _authorizer(action, arg1, arg2, dbname, source):
    """sqlite3 authorizer allowlist: reads only."""
    allowed = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }
    denied_functions = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"}
    if action == sqlite3.SQLITE_FUNCTION and arg2 and arg2.lower() in denied_functions:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


def execute_readonly(db_path: str, sql: str, limit: int = MAX_ROWS):
    """Execute validated SELECT on a hard read-only connection with a row cap."""
    safe_sql = validate_readonly_sql(sql)
    uri = f"file:{quote(os.path.abspath(db_path).replace(chr(92), '/'))}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.set_authorizer(_authorizer)
        cur = conn.execute(safe_sql)
        columns = [d[0] for d in cur.description] if cur.description else []
        rows = [tuple(r) for r in cur.fetchmany(limit + 1)]
    finally:
        conn.close()
    truncated = len(rows) > limit
    return columns, rows[:limit], truncated


def mask_value(value, column_name: str = ""):
    if value is None:
        return None
    text = str(value)
    if any(hint in column_name.lower() for hint in PII_COLUMN_HINTS):
        return MASK
    for pattern in PII_VALUE_PATTERNS:
        if pattern.search(text):
            return MASK
    return value


def mask_text(text: str) -> str:
    if not text:
        return text
    for pattern in PII_VALUE_PATTERNS:
        text = pattern.sub(MASK, text)
    return text


def mask_rows(columns: list[str], rows: list[tuple]) -> list[dict]:
    return [
        {col: mask_value(val, col) for col, val in zip(columns, row)}
        for row in rows
    ]


class GuardedConnector(SQLAlchemyConnector):
    """SQLAlchemyConnector that validates every SQL string before execution.

    Internal ReadOnlyAutoSchemaProvider._introspect_sqlite uses
    `PRAGMA table_info(...)` and `PRAGMA foreign_key_list(...)`, so those exact
    two introspection PRAGMAs are allowed only via the isolated `_introspect`
    path (schema building). User SQL and generated SQL are always restricted to
    a single SELECT by validate_readonly_sql.
    """

    _INTROSPECT_TABLES = (
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )

    def _introspect(self, sql: str) -> tuple[list[str], list[tuple]]:
        if sql.strip() == self._INTROSPECT_TABLES or re.fullmatch(
            r"PRAGMA\s+(?:table_info|foreign_key_list)\(\s*'[A-Za-z0-9_]+'\s*\)",
            sql.strip(),
            re.IGNORECASE,
        ):
            return super().execute(sql)
        raise ReadOnlyViolation(f"Unsupported introspection SQL: {sql}")

    def execute(self, sql: str) -> tuple[list[str], list[tuple]]:
        validate_readonly_sql(sql)
        return super().execute(sql)


class ReadOnlyAutoSchemaProvider(AutoSchemaProvider):
    """AutoSchemaProvider whose PRAGMA introspection uses the isolated _introspect path."""

    def _introspect_sqlite(self) -> dict:
        tables = []
        cols, rows = self.db._introspect(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        for (table_name,) in rows:
            _, info = self.db._introspect(f"PRAGMA table_info('{table_name}')")
            columns = [
                {
                    "name": r[1],
                    "type": r[2] or "TEXT",
                    "description": "",
                    "primary_key": bool(r[5]),
                }
                for r in info
            ]
            _, fk_rows = self.db._introspect(f"PRAGMA foreign_key_list('{table_name}')")
            relationships = [
                {"column": fk[3], "references": f"{fk[2]}.{fk[4]}", "type": "many-to-one"}
                for fk in fk_rows
            ]
            tables.append(
                {
                    "name": table_name,
                    "description": "",
                    "columns": columns,
                    "relationships": relationships or None,
                }
            )
        return {
            "database": self.database_name,
            "description": self.description,
            "tables": tables,
        }


def plain_explanation(question: str) -> str:
    """A one-sentence plain-language gloss for a question, so users get a simple
    answer next to the raw SQL and rows."""
    q = " " + question.lower()
    if any(w in q for w in ("how many", "count", "number of", "total records", "total rows")):
        return "In plain words: this question asks for a count of records."
    if any(w in q for w in ("top", "latest", "last", "newest")):
        return "In plain words: this question asks for a ranked list, limited to the top or latest items."
    if "by " in q and any(w in q for w in ("average", "avg", "total", "group", "per ")):
        return "In plain words: this question groups the records and summarizes each group."
    if any(w in q for w in ("show", "list", "details", "give me", "what are the")):
        return "In plain words: this question asks for the stored records of a table."
    if any(w in q for w in ("schema", "tables", "table names")):
        return "In plain words: this question asks about the database's table structure."
    return "In plain words: this question asks for data from the database."


class BombifindAgent:
    """Read-only natural-language query agent over a SQLite file."""

    def __init__(self, db_path: str = DEFAULT_DB, llm_model: str | None = None):
        self.db_path = os.path.abspath(db_path)
        self.url = readonly_sqlite_url(self.db_path)
        self.db = GuardedConnector(self.url)
        self.schema = ReadOnlyAutoSchemaProvider(self.db, database_name="Bombifind Demo")
        self.llm_model = llm_model or os.environ.get("BOMBIFIND_LLM_MODEL")
        self.engine = None
        if self.llm_model:
            config = AskMeDBConfig(
                model=self.llm_model,
                max_retries=MAX_RETRIES,
                max_correction_attempts=MAX_RETRIES,
                max_result_rows=MAX_ROWS,
                enable_learnings=False,
                system_prompt_prefix=(
                    "CRITICAL: Produce exactly one read-only SELECT statement. "
                    "Never emit INSERT, UPDATE, DELETE, DROP, ALTER, TRUNCATE, PRAGMA, "
                    "ATTACH, or multiple statements. Do not return raw emails, phone "
                    "numbers, or national ID numbers; mask them as ***."
                ),
            )
            self.engine = AskMeDBEngine(db=self.db, schema=self.schema, config=config)

    def close(self):
        self.db.close()

    def _schema_info(self) -> dict[str, list[str]]:
        """Read actual table/column names via the isolated read-only introspection path."""
        _, rows = self.db._introspect(self.db._INTROSPECT_TABLES)
        info = {}
        for (table,) in rows:
            _, cols = self.db._introspect(f"PRAGMA table_info('{table}')")
            info[table] = [r[1] for r in cols]
        return info

    @staticmethod
    def _word_in(text: str, word: str) -> bool:
        return bool(re.search(r"\b" + re.escape(word) + r"\b", text))

    @staticmethod
    def _plural_to_singular(word: str) -> str:
        if word.endswith("ies"):
            return word[:-3] + "y"
        if word.endswith("ses"):
            return word[:-2]
        if word.endswith("s") and not word.endswith("ss"):
            return word[:-1]
        return word

    def _detect_tables(self, q: str, schema: dict[str, list[str]]) -> list[str]:
        found = []
        for table in schema:
            singular = self._plural_to_singular(table)
            if self._word_in(q, table) or self._word_in(q, singular):
                found.append(table)
        # Column-only hints: salary -> employees, unit_price -> products,
        # total_amount / order_date -> orders, signup_date -> customers.
        if not found:
            col_hints = {
                "salary": "employees", "department": "employees", "hire_date": "employees",
                "unit_price": "products", "category": "products", "product_name": "products",
                "total_amount": "orders", "order_date": "orders", "status": "orders",
                "signup_date": "customers", "national_id": "customers",
            }
            for col, table in col_hints.items():
                if self._word_in(q, col) and table in schema and table not in found:
                    found.append(table)
        return found

    def _detect_limit(self, q: str) -> int | None:
        m = re.search(r"\b(?:latest|last|first|top|newest|oldest)\s+(\d{1,3})\b", q)
        if m:
            return max(1, min(int(m.group(1)), MAX_ROWS))
        if re.search(r"\b(?:latest|last|top)\s+rows\b", q):
            return 5
        return None

    def _detect_group_column(self, q: str, table: str, columns: list[str]) -> str | None:
        for col in columns:
            if self._word_in(q, col) and col not in ("order_id", "customer_id", "product_id", "employee_id"):
                if any(p in q for p in ("by ", "per ", "group by", "each ", "for each")):
                    return col
        if "monthly" in q or ("month" in q and "order_date" in columns):
            return "substr(order_date, 1, 7)"
        return None

    def _detect_column(self, q: str, columns: list[str]) -> str | None:
        for col in sorted(columns, key=len, reverse=True):
            parts = col.split("_")
            if self._word_in(q, col) or (len(parts) > 1 and all(self._word_in(q, p) for p in parts)):
                return col
        aliases = {
            "spend": "total_amount", "spent": "total_amount", "revenue": "total_amount",
            "sales": "total_amount", "amount": "total_amount", "price": "unit_price",
            "date": "order_date", "name": "full_name",
        }
        for alias, col in aliases.items():
            if self._word_in(q, alias) and col in columns:
                return col
        return None

    def _fallback_sql(self, question: str) -> tuple[str, str]:
        """Schema-driven deterministic question-to-SQL mapping for keyless operation.

        Returns (sql, label) or raises LookupError when question/intent cannot be
        answered from the current schema.
        """
        q = " " + question.lower().strip() + " "
        schema = self._schema_info()

        # Metadata questions about the database itself.
        if any(self._word_in(q, w) for w in ("schema", "tables", "table names")) and not re.search(
            r"\b(count|how many|records|rows|entries)\b.*\b(in|from)\b", q
        ):
            return (
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name",
                "Database tables.",
            )

        # Cross-table top-N ranking by a metric (e.g. "top customers by completed spend").
        if "top" in q and "customers" in schema and "orders" in schema and (
            self._word_in(q, "customer") or self._word_in(q, "customers")
        ):
            n = self._detect_limit(q) or 10
            return (
                "SELECT c.customer_id, c.full_name, c.email, c.phone, c.national_id, "
                "COUNT(o.order_id) AS order_count, ROUND(SUM(o.total_amount), 2) AS total_spent "
                "FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
                "WHERE o.status = 'completed' GROUP BY c.customer_id, c.full_name "
                f"ORDER BY total_spent DESC LIMIT {n}",
                f"Top {n} customers by completed spend (PII masked).",
            )

        tables = self._detect_tables(q, schema)
        if any(self._word_in(q, w) for w in ("revenue", "sales")):
            if "orders" in schema:
                tables = ["orders"]
        if len(tables) != 1:
            raise LookupError(
                "I cannot answer that from this database. Ask about customers, products, "
                "employees, or orders, or name a table explicitly."
            )
        table = tables[0]
        columns = schema[table]
        pk = columns[0]
        limit = self._detect_limit(q)

        # "top customers by completed spend" -> join-based ranking by a metric.
        if "top" in q and "customer" in q and table == "orders" and "customers" in schema:
            group_col = self._detect_group_column(q, table, columns)
            metric = self._detect_column(q, columns) or "total_amount"
            n = limit or 10
            return (
                "SELECT c.customer_id, c.full_name, COUNT(o.order_id) AS order_count, "
                f"ROUND(SUM(o.{metric}), 2) AS total_{metric} "
                "FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
                "WHERE o.status = 'completed' GROUP BY c.customer_id, c.full_name "
                f"ORDER BY total_{metric} DESC LIMIT {n}",
                f"Top {n} customers by completed {metric} (PII masked).",
            )
        if "top" in q and "product" in q and table == "products":
            n = limit or 10
            return (
                f"SELECT product_id, product_name, category, unit_price FROM products "
                f"ORDER BY unit_price DESC LIMIT {n}",
                f"Top {n} products by unit price.",
            )

        is_count = bool(
            re.search(r"\b(how many|count|number of|total records|total rows|records|entries)\b", q)
        )
        group_col = self._detect_group_column(q, table, columns)

        # Explicit group-by questions: "average salary by department", "orders by status".
        if group_col and not is_count:
            agg_word = "average" if "average" in q or "avg" in q else None
            if agg_word and "salary" in columns:
                return (
                    f"SELECT {group_col} AS group_key, ROUND(AVG(salary), 2) AS avg_salary, "
                    f"COUNT(*) AS row_count FROM {table} GROUP BY {group_col} ORDER BY {group_col}",
                    f"Average salary by {group_col}.",
                )
            metric = self._detect_column(q, columns)
            if metric and metric in ("total_amount", "unit_price", "quantity", "salary"):
                alias = "revenue" if metric == "total_amount" else f"total_{metric}"
                label_key = group_col.replace("substr(order_date, 1, 7)", "month")
                return (
                    f"SELECT {group_col} AS group_key, ROUND(SUM({metric}), 2) AS {alias}, "
                    f"COUNT(*) AS row_count FROM {table} GROUP BY {group_col} ORDER BY {group_col}",
                    f"Total {metric} by {label_key}.",
                )
            return (
                f"SELECT {group_col} AS group_key, COUNT(*) AS row_count "
                f"FROM {table} GROUP BY {group_col} ORDER BY row_count DESC",
                f"Row count by {group_col}.",
            )

        if is_count:
            if group_col:
                return (
                    f"SELECT {group_col} AS group_key, COUNT(*) AS row_count "
                    f"FROM {table} GROUP BY {group_col} ORDER BY row_count DESC",
                    f"Count by {group_col}.",
                )
            if "completed" in q and "status" in columns:
                return (
                    f"SELECT COUNT(*) AS {table}_count FROM {table} WHERE status = 'completed'",
                    f"Number of completed {table}.",
                )
            return (
                f"SELECT COUNT(*) AS {table}_count FROM {table}",
                f"Number of records in table {table}.",
            )

        # Aggregates over the whole table.
        if "revenue" in q or "total sales" in q or ("total" in q and "total_amount" in columns):
            if "monthly" in q or "by month" in q:
                return (
                    "SELECT substr(order_date, 1, 7) AS month, ROUND(SUM(total_amount), 2) AS revenue, "
                    "COUNT(*) AS order_count FROM orders GROUP BY month ORDER BY month",
                    "Completed revenue by month.",
                )
            return (
                "SELECT ROUND(SUM(total_amount), 2) AS total_revenue, COUNT(*) AS order_count "
                "FROM orders WHERE status = 'completed'",
                "Total completed revenue.",
            )
        if "average" in q or "avg" in q:
            metric = self._detect_column(q, columns)
            if metric in ("salary", "unit_price", "total_amount", "quantity"):
                return (
                    f"SELECT ROUND(AVG({metric}), 2) AS avg_{metric}, COUNT(*) AS row_count FROM {table}",
                    f"Average {metric} in {table}.",
                )

        # "latest 5 orders" / "last 10 orders": order by date then primary key.
        if limit is not None and (any(w in q for w in ("latest", "last", "newest", "top", "first", "oldest"))):
            order_col = "order_date" if "order_date" in columns else ("signup_date" if "signup_date" in columns else ("hire_date" if "hire_date" in columns else pk))
            direction = "ASC" if any(w in q for w in ("oldest", "first")) else "DESC"
            if "top" in q:
                sort_col = self._detect_column(q, columns) or order_col
                direction = "DESC"
            else:
                sort_col = order_col
            select_cols = ", ".join(columns)
            return (
                f"SELECT {select_cols} FROM {table} ORDER BY {sort_col} {direction}, {pk} {direction} LIMIT {limit}",
                f"Latest/top {limit} {table} by {sort_col} (PII masked).",
            )

        # Plain list of the table (capped at 50 rows).
        select_cols = ", ".join(columns)
        return (
            f"SELECT {select_cols} FROM {table} ORDER BY {pk}",
            f"{table.capitalize()} list (PII masked).",
        )

    def _llm_ask(self, question: str) -> dict:
        """Use AskMeDBEngine with an LLM key, guarding generated SQL at every step."""
        generated_sql = []
        attempt_errors = []

        def on_sql_generated(sql: str):
            generated_sql.append(sql)
            try:
                validate_readonly_sql(sql)
            except ReadOnlyViolation as exc:
                raise RuntimeError(f"Read-only guard blocked generated SQL: {exc}") from exc

        def on_sql_corrected(sql: str, _reasoning: str):
            on_sql_generated(sql)

        def on_sql_error(error: str, _sql: str, attempt: int):
            attempt_errors.append(f"attempt {attempt}: {error}")

        self.engine.on_sql_generated = on_sql_generated
        self.engine.on_sql_corrected = on_sql_corrected
        self.engine.on_sql_error = on_sql_error

        result = self.engine.ask(question)
        sql = result.sql or (generated_sql[-1] if generated_sql else "")
        if result.error:
            return {
                "answer": f"Query failed after {len(attempt_errors) or 1} attempt(s): {result.error}",
                "sql": sql,
                "rows": [],
                "error": result.error,
                "mode": "llm",
                "truncated": False,
            }
        if not sql:
            return {
                "answer": mask_text(result.answer or ""),
                "sql": "",
                "rows": [],
                "error": None,
                "mode": "llm",
                "truncated": False,
            }
        # Always re-run through our hard read-only connection with the 50-row cap.
        columns, rows, truncated = execute_readonly(self.db_path, sql, MAX_ROWS)
        answer = mask_text(result.answer or "")
        return {
            "answer": answer + ("\n[Results truncated to 50 rows.]" if truncated else ""),
            "sql": sql,
            "rows": mask_rows(columns, rows),
            "error": None,
            "mode": "llm",
            "truncated": truncated,
        }

    def _ask_impl(self, question: str) -> dict:
        """Answer a natural-language question with {answer, sql, rows} (plus safety metadata)."""
        if not question or not question.strip():
            return {
                "answer": "Please provide a question.",
                "sql": "",
                "rows": [],
                "error": "Empty question",
                "mode": "deterministic",
                "truncated": False,
            }
        question = question.strip()
        # Exact single SELECT statements are handled by the SQL guard, which
        # correctly treats string literals as data (e.g. SELECT 'DROP TABLE ...').
        is_raw_select = bool(re.match(r"^\s*SELECT\b", question, re.IGNORECASE))
        if not is_raw_select and WRITE_INTENT.search(question):
            msg = "Blocked: Bombifind is read-only and cannot modify data, tables, or permissions."
            return {
                "answer": msg,
                "sql": "",
                "rows": [],
                "error": msg,
                "mode": "guard",
                "truncated": False,
            }
        if is_raw_select:
            try:
                columns, rows, truncated = execute_readonly(self.db_path, question, MAX_ROWS)
                masked = mask_rows(columns, rows)
                answer = f"Query returned {len(masked)} row(s) (PII masked)."
                if truncated:
                    answer += " Results truncated to 50 rows; refine your query for a narrower answer."
                return {
                    "answer": mask_text(answer),
                    "sql": validate_readonly_sql(question),
                    "rows": masked,
                    "error": None,
                    "mode": "sql",
                    "truncated": truncated,
                }
            except ReadOnlyViolation as exc:
                msg = f"Blocked: {exc}"
                return {
                    "answer": msg,
                    "sql": "",
                    "rows": [],
                    "error": msg,
                    "mode": "guard",
                    "truncated": False,
                }
            except Exception as exc:
                return {
                    "answer": f"Query failed: {exc}",
                    "sql": "",
                    "rows": [],
                    "error": str(exc),
                    "mode": "sql",
                    "truncated": False,
                }
        if self.engine:
            try:
                return self._llm_ask(question)
            except Exception as exc:
                # A guard or LLM failure is reported explicitly, never silently swallowed.
                return {
                    "answer": f"LLM query path failed: {exc}",
                    "sql": "",
                    "rows": [],
                    "error": str(exc),
                    "mode": "llm",
                    "truncated": False,
                }

        try:
            try:
                sql, label = self._fallback_sql(question)
            except LookupError as exc:
                msg = str(exc)
                return {
                    "answer": msg,
                    "sql": "",
                    "rows": [],
                    "error": msg,
                    "mode": "deterministic",
                    "truncated": False,
                }
            columns, rows, truncated = execute_readonly(self.db_path, sql, MAX_ROWS)
            masked = mask_rows(columns, rows)
            summary_parts = [label]
            if rows and len(columns) == 1 and isinstance(rows[0][0], (int, float)):
                summary_parts.append(f"{columns[0]}: {rows[0][0]}")
            else:
                summary_parts.append(f"{len(masked)} row(s) returned")
            if truncated:
                summary_parts.append("Results truncated to 50 rows; refine your question for a narrower answer")
            answer = ". ".join(part.rstrip(".") for part in summary_parts) + "."
            return {
                "answer": mask_text(answer),
                "sql": sql,
                "rows": masked,
                "error": None,
                "mode": "deterministic",
                "truncated": truncated,
            }
        except Exception as exc:
            return {
                "answer": f"Query failed: {exc}",
                "sql": "",
                "rows": [],
                "error": str(exc),
                "mode": "deterministic",
                "truncated": False,
            }


    def ask(self, question: str) -> dict:
        """Public entry point: adds a plain-language explanation to every result."""
        result = self._ask_impl(question)
        if not result.get("explanation"):
            result["explanation"] = plain_explanation(question)
        return result


if __name__ == "__main__":
    agent = BombifindAgent()
    for q in [
        "How many customers do we have?",
        "Show me customer details",
        "What is total completed revenue?",
        "Average salary by department",
    ]:
        out = agent.ask(q)
        print(f"Q: {q}\n  SQL: {out['sql']}\n  Answer: {out['answer']}\n  Rows: {len(out['rows'])}")
