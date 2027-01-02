import os

import pyarrow as pa
import pytest

import plasma as pm
from plasma import cli


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def test_sql_command_runs_a_script_and_prints_the_last_outcome(tmp_path, capsys):
    script = _write(tmp_path, "q.sql", "SELECT 1 AS one; SELECT 2 AS two;\n")
    code = cli.main(["sql", script, "--dir", str(tmp_path / "data")])
    assert code == 0
    out = capsys.readouterr().out
    assert "two" in out and "2" in out


def test_sql_command_runs_ddl_then_a_query(tmp_path, capsys):
    script = _write(tmp_path, "ddl.sql", "CREATE TABLE t AS SELECT 1 AS one; INSERT INTO t VALUES (2); SELECT * FROM t ORDER BY 1;\n")
    code = cli.main(["sql", script, "--dir", str(tmp_path / "data")])
    assert code == 0
    assert "1, 2" in capsys.readouterr().out.replace("[[1,2]]", "1, 2")


def test_sql_command_reports_errors(tmp_path, capsys):
    script = _write(tmp_path, "bad.sql", "SELECT 1; FROBNICATE;\n")
    code = cli.main(["sql", script, "--dir", str(tmp_path / "data")])
    assert code == 1
    assert "plasma sql:" in capsys.readouterr().err


def test_sql_command_requires_a_file(capsys):
    assert cli.main(["sql"]) == 2
    assert "usage: plasma" in capsys.readouterr().err


def test_run_script_returns_the_last_outcome(tmp_path):
    script = _write(tmp_path, "q.sql", "CREATE VIEW v AS SELECT 1; SELECT * FROM v;\n")
    table = pm.run_script(script, dir=str(tmp_path / "data"))
    assert isinstance(table, pa.Table)
    assert table.to_pydict() == {"1": [1]} or table.num_rows == 1


def test_run_script_ddl_only_returns_a_text_row(tmp_path):
    script = _write(tmp_path, "v.sql", "CREATE VIEW v AS SELECT 1;\n")
    table = pm.run_script(script, dir=str(tmp_path / "data"))
    assert table.num_rows == 1
    assert "created view v" in table.column("result").to_pylist()[0]


def test_run_script_drops_and_replaces_tables_of_an_earlier_run(tmp_path):
    data = tmp_path / "data"
    make = _write(tmp_path, "make.sql", "CREATE TABLE a AS SELECT 1 AS x; CREATE TABLE b AS SELECT 1 AS x;\n")
    pm.run_script(make, dir=str(data))
    again = _write(
        tmp_path,
        "again.sql",
        "CREATE OR REPLACE TABLE a AS SELECT 2 AS x; DROP TABLE IF EXISTS b, c; SELECT x FROM a;\n",
    )
    assert pm.run_script(again, dir=str(data)).to_pydict() == {"x": [2]}
    assert sorted(p.name for p in data.iterdir()) == ["a.parquet"]
