#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["duckdb==2.0.1", "tpchgen-cli==4.0.0"]
# ///
"""Make TPC-H data, the 22 queries and their answers in bench/data/tpch."""

import argparse
import pathlib
import shutil
import subprocess
import sys

import duckdb

TABLES = ("region", "nation", "supplier", "customer", "part", "partsupp", "orders", "lineitem")
ROOT = pathlib.Path(__file__).resolve().parents[1] / "data" / "tpch"


def generate(folder: pathlib.Path, scale: str, file_format: str) -> None:
    if all((folder / f"{table}.{file_format}").exists() for table in TABLES):
        print(f"{folder} already has the {file_format} files")
        return
    tool = shutil.which("tpchgen-cli", path=str(pathlib.Path(sys.executable).parent))
    if tool is None:
        sys.exit("tpchgen-cli is missing; run this script with `uv run --script`")
    # A run that stops halfway must not leave files that look complete.
    parts = folder / "unfinished"
    shutil.rmtree(parts, ignore_errors=True)
    subprocess.run([tool, file_format, "-s", scale, "-o", parts], check=True)
    for file in parts.iterdir():
        file.replace(folder / file.name)
    parts.rmdir()


def connect() -> duckdb.DuckDBPyConnection:
    extensions = ROOT / "duckdb_extensions"
    extensions.mkdir(parents=True, exist_ok=True)
    db = duckdb.connect(config={"extension_directory": str(extensions)})
    db.execute("INSTALL tpch")
    db.execute("LOAD tpch")
    return db


def computed(db: duckdb.DuckDBPyConnection, query: str) -> str:
    result = db.execute(query)
    names = [column[0] for column in result.description]
    result = db.execute(f"SELECT COLUMNS(*)::VARCHAR FROM ({query.strip().rstrip(';')})")
    lines = ["|".join(names)]
    lines += ["|".join("" if cell is None else cell for cell in row) for row in result.fetchall()]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", default="1", help="scale factor, such as 0.01, 1, 10 or 100")
    parser.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    arguments = parser.parse_args()
    folder = ROOT / f"sf{arguments.scale}"
    (folder / "queries").mkdir(parents=True, exist_ok=True)
    (folder / "answers").mkdir(exist_ok=True)
    generate(folder, arguments.scale, arguments.format)

    db = connect()
    queries = db.execute("SELECT query_nr, query FROM tpch_queries() ORDER BY query_nr").fetchall()
    answers = dict(
        db.execute(
            "SELECT query_nr, answer FROM tpch_answers() WHERE scale_factor = ?::DOUBLE",
            [arguments.scale],
        ).fetchall()
    )
    if not answers:
        print(f"There are no published answers for scale {arguments.scale}, so DuckDB computes them")
        db.execute("CALL dbgen(sf = 0)")
        for table in TABLES:
            file = str(folder / f"{table}.{arguments.format}").replace("'", "''")
            options = ""
            if arguments.format == "csv":
                # DuckDB would guess DOUBLE for the decimals, and the answers would not be exact.
                types = {row[0]: row[1] for row in db.execute(f"DESCRIBE {table}").fetchall()}
                options = f", header = true, columns = {types}"
            db.execute(f"DROP TABLE {table}")
            db.execute(f"CREATE VIEW {table} AS SELECT * FROM read_{arguments.format}('{file}'{options})")
    for number, query in queries:
        (folder / "queries" / f"{number}.sql").write_text(query)
        answer = answers[number] if answers else computed(db, query)
        (folder / "answers" / f"{number}.txt").write_text(answer)
    print(f"Ready: {folder}")


if __name__ == "__main__":
    main()
