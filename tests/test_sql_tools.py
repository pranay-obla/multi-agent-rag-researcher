import json

import pytest

from src.tools.sql_tools import MAX_ROWS, describe_schema, run_query, run_sql


def test_select_returns_columns_and_rows():
    result = run_query("SELECT topic, COUNT(*) AS n FROM papers GROUP BY topic ORDER BY n DESC")
    assert result["columns"] == ["topic", "n"]
    assert sum(n for _, n in result["rows"]) == 94
    assert result["truncated"] is False


def test_join_across_authors():
    result = run_query(
        "SELECT p.title FROM papers p JOIN paper_authors pa USING (arxiv_id) JOIN authors a USING (author_id) "
        "WHERE a.name = 'Shunyu Yao' AND p.arxiv_id = '2210.03629'"
    )
    assert result["rows"] == [["ReAct: Synergizing Reasoning and Acting in Language Models"]]


def test_row_cap_marks_truncation():
    result = run_query("SELECT * FROM paper_authors")
    assert result["row_count"] == MAX_ROWS
    assert result["truncated"] is True


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM papers",
        "UPDATE papers SET title = 'x'",
        "DROP TABLE papers",
        "ATTACH DATABASE 'other.db' AS other",
        "PRAGMA table_info(papers)",
        "SELECT 1; DROP TABLE papers",
    ],
)
def test_non_select_statements_are_refused(sql):
    assert "error" in run_query(sql)


def test_write_hidden_behind_with_is_blocked_by_the_authorizer():
    # Passes the SELECT/WITH prefix check; the read-only connection and authorizer must stop it.
    result = run_query("WITH x AS (SELECT 1) DELETE FROM papers")
    assert "error" in result
    assert run_query("SELECT COUNT(*) FROM papers")["rows"] == [[94]]


def test_extensions_cannot_be_loaded():
    assert "error" in run_query("SELECT load_extension('anything')")


def test_runaway_query_is_stopped():
    result = run_query("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT COUNT(*) FROM c")
    assert "longer than 2 s" in result["error"]


def test_bad_sql_returns_the_database_error():
    assert "no such column" in run_query("SELECT nonexistent FROM papers")["error"]


def test_langchain_tools_return_text():
    assert "CREATE TABLE papers" in describe_schema.invoke({})
    assert json.loads(run_sql.invoke({"sql": "SELECT COUNT(*) FROM authors"}))["rows"][0][0] > 0
