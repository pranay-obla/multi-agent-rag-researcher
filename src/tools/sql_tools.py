"""Data agent tools: read-only SQL over the paper metadata database (data/papers.db).

Model-written SQL is untrusted, so run_sql is guarded three ways:
1. the database is opened read-only (mode=ro) with PRAGMA query_only,
2. only a single SELECT / WITH statement is accepted,
3. an SQLite authorizer allows reads only (no ATTACH, PRAGMA, writes, or schema changes),
plus a time limit and a row cap. Errors come back as text so the agent can correct its query.
"""

import json
import os
import re
import sqlite3
import time
from pathlib import Path

from langchain_core.tools import tool

MAX_ROWS = 50
TIME_LIMIT_S = 2.0
_ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


def db_path() -> Path:
    return Path(os.environ.get("PAPERS_DB", "data/papers.db"))


def _authorizer(action, *_args):
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


def _connect() -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{db_path()}?mode=ro", uri=True, check_same_thread=False)
    connection.execute("PRAGMA query_only = ON")
    connection.set_authorizer(_authorizer)
    return connection


def run_query(sql: str) -> dict:
    """Run one read-only query. Returns columns/rows, or an 'error' the model can act on."""
    statement = sql.strip().rstrip(";").strip()
    if not re.match(r"(?is)^(select|with)\b", statement):
        return {"error": "Only a single SELECT (or WITH ... SELECT) query is allowed.", "sql": sql}
    if ";" in statement:
        return {"error": "Only one statement per call; remove the extra ';'.", "sql": sql}

    connection = _connect()
    deadline = time.monotonic() + TIME_LIMIT_S
    # Returning non-zero from the progress handler aborts the query.
    connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
    try:
        cursor = connection.execute(statement)
        rows = cursor.fetchmany(MAX_ROWS + 1)
        columns = [d[0] for d in cursor.description]
    except sqlite3.Error as error:
        message = "Query took longer than 2 s and was stopped." if "interrupted" in str(error) else str(error)
        return {"error": message, "sql": statement}
    finally:
        connection.close()
    return {
        "sql": statement,
        "columns": columns,
        "rows": [list(row) for row in rows[:MAX_ROWS]],
        "row_count": min(len(rows), MAX_ROWS),
        "truncated": len(rows) > MAX_ROWS,
    }


def paper_titles() -> dict[str, str]:
    """{title: arxiv_id} for every paper. Internal lookup, so not subject to the 50-row cap of run_query."""
    connection = _connect()
    try:
        return {title: arxiv_id for arxiv_id, title in connection.execute("SELECT arxiv_id, title FROM papers")}
    finally:
        connection.close()


def schema_description() -> str:
    """CREATE statements plus row counts and the allowed values of the categorical columns."""
    connection = _connect()
    try:
        ddl = [row[0] for row in connection.execute("SELECT sql FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("papers", "authors", "paper_authors", "sections")
        }
        topics = [row[0] for row in connection.execute("SELECT DISTINCT topic FROM papers ORDER BY topic")]
        years = connection.execute("SELECT MIN(year), MAX(year) FROM papers").fetchone()
    finally:
        connection.close()
    return "\n\n".join(ddl) + (
        f"\n\nRow counts: {json.dumps(counts)}"
        f"\nTopics: {', '.join(topics)}"
        f"\nYears: {years[0]}-{years[1]}"
        "\nAuthor names are stored as written on arXiv, e.g. 'Shunyu Yao'; match them with LIKE for partial names."
    )


@tool
def describe_schema() -> str:
    """Show the tables, columns, row counts and allowed topic values of the paper metadata database."""
    return schema_description()


@tool
def run_sql(sql: str) -> str:
    """Run one read-only SQLite SELECT query against the paper metadata database.

    Returns JSON with the executed SQL, column names and up to 50 rows, or an error message to fix the query.
    """
    return json.dumps(run_query(sql), default=str)
