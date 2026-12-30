#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["duckdb==2.0.1", "numpy==2.4.6", "pyarrow==27.0.0"]
# ///
"""Make the out-of-core data set and the answer checks of its workloads in bench/data/outofcore.

The fact table `events` is written as several Parquet files (or one CSV file), so a run reads it from
disk and spills what does not fit in the memory budget. The workloads below are the ones
bench/outofcore/queries.blood runs; the two lists must match, and a run that disagrees is a wrong
answer. The answers are computed with DuckDB over the generated files.
"""

import argparse
import pathlib

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.csv as csv
import pyarrow.parquet as pq

ROOT = pathlib.Path(__file__).resolve().parents[1] / "data" / "outofcore"
CHUNK = 1 << 20
SEED = 108
NOTES = [f"note-{i}" for i in range(100)]
CATEGORIES = [f"cat-{i}" for i in range(20)]

# (number, name, SQL, columns whose sums the answers check). Must match bench/outofcore/queries.blood.
WORKLOADS = [
    (1, "Sort all rows by amount", "SELECT event_id, user_id, amount FROM events ORDER BY amount DESC, event_id", ["event_id", "user_id", "amount"]),
    (2, "Top 1000 rows by amount", "SELECT event_id, amount FROM events ORDER BY amount DESC, event_id LIMIT 1000", ["event_id", "amount"]),
    (3, "Hash join events with items", "SELECT count(*) AS n, sum(e.amount * i.price) AS volume FROM events e JOIN items i ON e.item_id = i.item_id", ["n", "volume"]),
    (4, "Join and group by category", "SELECT i.category, count(*) AS n, sum(e.amount) AS total FROM events e JOIN items i ON e.item_id = i.item_id GROUP BY i.category", ["n", "total"]),
    (5, "Group by user, many groups", "SELECT user_id, count(*) AS n, sum(amount) AS total FROM events GROUP BY user_id", ["n", "total"]),
    (6, "Group by region and device", "SELECT region, device, count(*) AS n, avg(amount) AS avg_amount FROM events GROUP BY region, device", ["n", "avg_amount"]),
    (7, "Filter and aggregate", "SELECT count(*) AS n, sum(amount) AS total, max(user_id) AS max_user FROM events WHERE amount > 900", ["n", "total", "max_user"]),
    (8, "Count distinct users", "SELECT count(DISTINCT user_id) AS n FROM events", ["n"]),
]


def events_batch(rng: np.random.Generator, users: int, items: int, start: int, stop: int) -> pa.RecordBatch:
    n = stop - start
    return pa.RecordBatch.from_arrays(
        [
            np.arange(start + 1, stop + 1, dtype=np.int64),
            rng.integers(1, users + 1, n).astype(np.int64),
            rng.integers(1, items + 1, n).astype(np.int64),
            rng.integers(1, 33, n).astype(np.int32),
            rng.integers(1, 9, n).astype(np.int32),
            rng.integers(1, 11, n).astype(np.int32),
            np.round(rng.uniform(0, 1000, n), 6),
            np.array(NOTES, dtype=object)[rng.integers(0, len(NOTES), n)],
        ],
        names=["event_id", "user_id", "item_id", "region", "device", "quantity", "amount", "note"],
    )


def items_table(items: int) -> pa.Table:
    return pa.table(
        {
            "item_id": np.arange(1, items + 1, dtype=np.int64),
            "category": np.array(CATEGORIES, dtype=object)[np.arange(items) % len(CATEGORIES)],
            "price": np.round(np.random.default_rng(SEED + 1).uniform(1, 100, items), 6),
            "weight": np.round(np.random.default_rng(SEED + 2).uniform(0.1, 10, items), 6),
        }
    )


def write_events(folder: pathlib.Path, rows: int, users: int, items: int, parts: int, file_format: str, row_group_rows: int) -> None:
    rng = np.random.default_rng(SEED)
    per_part = (rows + parts - 1) // parts
    if file_format == "csv":
        target = folder / "events.csv.unfinished"
        with target.open("wb") as out:
            first = events_batch(rng, users, items, 0, min(CHUNK, rows))
            out.write((",".join(first.schema.names) + "\n").encode())
            options = csv.WriteOptions(include_header=False, quoting_style="none")
            with csv.CSVWriter(out, first.schema, write_options=options) as writer:
                writer.write_batch(first)
                for start in range(CHUNK, rows, CHUNK):
                    writer.write_batch(events_batch(rng, users, items, start, min(start + CHUNK, rows)))
        target.replace(folder / "events.csv")
        return
    for part in range(parts):
        start = part * per_part
        stop = min(start + per_part, rows)
        if start >= stop:
            break
        target = folder / f"events-{part}.parquet.unfinished"
        with pq.ParquetWriter(target, events_batch(rng, users, items, 0, 1).schema) as writer:
            for at in range(start, stop, CHUNK):
                writer.write_batch(events_batch(rng, users, items, at, min(at + CHUNK, stop)), row_group_size=row_group_rows)
        target.replace(folder / f"events-{part}.parquet")


def write_items(folder: pathlib.Path, items: int, file_format: str) -> None:
    table = items_table(items)
    target = folder / f"items.{file_format}.unfinished"
    if file_format == "csv":
        with target.open("wb") as out:
            options = csv.WriteOptions(include_header=True, quoting_style="none")
            with csv.CSVWriter(out, table.schema, write_options=options) as writer:
                writer.write_table(table)
    else:
        pq.write_table(table, target)
    target.replace(folder / f"items.{file_format}")


def register(db: duckdb.DuckDBPyConnection, folder: pathlib.Path, file_format: str) -> None:
    if file_format == "csv":
        db.execute(f"CREATE VIEW events AS SELECT * FROM read_csv('{folder}/events.csv', header = true)")
        db.execute(f"CREATE VIEW items AS SELECT * FROM read_csv('{folder}/items.csv', header = true)")
    else:
        db.execute(f"CREATE VIEW events AS SELECT * FROM read_parquet('{folder}/events-*.parquet')")
        db.execute(f"CREATE VIEW items AS SELECT * FROM read_parquet('{folder}/items.parquet')")


def answers(db: duckdb.DuckDBPyConnection) -> str:
    lines = []
    for number, _name, sql, checks in WORKLOADS:
        result = db.execute(sql)
        rows = result.fetchall()
        columns = len(result.description)
        sums = []
        for check in checks:
            value = db.execute(f'SELECT sum("{check}")::DOUBLE FROM ({sql.rstrip(";")})').fetchone()[0]
            sums.append(repr(float(value) if value is not None else 0.0))
        lines.append(f"{number}|{len(rows)}|{columns}|" + "|".join(sums))
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1_000_000, help="rows in the events fact table; 100000000 with a small memory limit is multi-GB")
    parser.add_argument("--items", type=int, default=100_000, help="rows in the items dimension")
    parser.add_argument("--parts", type=int, default=8, help="Parquet files of events")
    parser.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    parser.add_argument("--row-group-rows", type=int, default=65_536, help="rows per Parquet row group")
    parser.add_argument("--folder", default="", help="where to write; default bench/data/outofcore/rows-<rows>-<format>")
    arguments = parser.parse_args()
    if arguments.rows < 1 or arguments.items < 1 or arguments.parts < 1:
        raise SystemExit("use at least 1 row, 1 item and 1 part")
    folder = pathlib.Path(arguments.folder) if arguments.folder else ROOT / f"rows-{arguments.rows}-{arguments.format}"
    folder.mkdir(parents=True, exist_ok=True)
    users = max(1000, arguments.rows // 10)
    write_events(folder, arguments.rows, users, arguments.items, arguments.parts, arguments.format, arguments.row_group_rows)
    write_items(folder, arguments.items, arguments.format)
    db = duckdb.connect()
    register(db, folder, arguments.format)
    (folder / "answers.txt").write_text(answers(db))
    db.close()
    total = sum(f.stat().st_size for f in folder.iterdir() if f.is_file() and f.name != "answers.txt")
    print(f"Ready: {folder} ({arguments.rows} events rows, {arguments.items} items, {total / 2**20:.1f} MiB of {arguments.format} files)")


if __name__ == "__main__":
    main()
