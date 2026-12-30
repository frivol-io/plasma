#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["duckdb==2.0.1", "numpy==2.4.6", "pyarrow==27.0.0"]
# ///
"""Make the example real-world bundle in bench/data/realworld, and the answers of its queries.

The bundle is a small TPC-DS-style star schema: a `sales` fact table in several Parquet files and the
`items`, `customers`, `stores` and `date_dim` dimensions, with six analytical queries in TPC-DS style
(star joins, a rollup, a top-k, a filtered join, a range aggregate and a distinct count). The answers
are computed with DuckDB over the generated files. Point bench/realworld/run.py at a local copy of a
bigger public data set the same way: a tables.txt, queries/NN.sql and answers/NN.txt — see
bench/README.md.
"""

import argparse
import pathlib

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = pathlib.Path(__file__).resolve().parents[1] / "data" / "realworld"
CHUNK = 1 << 20
SEED = 160
REGIONS = ["North", "South", "East", "West", "Central"]
CATEGORIES = [f"cat-{i}" for i in range(20)]
BRANDS = [f"brand-{i}" for i in range(50)]
CITIES = [f"city-{i}" for i in range(30)]

# The queries of the example bundle, in TPC-DS style. A bundle carries the same SQL in queries/NN.sql.
QUERIES = {
    1: "SELECT d.year, s.store_id, count(*) AS n, sum(s.amount) AS total FROM sales s JOIN date_dim d ON s.date_id = d.date_id JOIN stores st ON s.store_id = st.store_id GROUP BY d.year, s.store_id",
    2: "SELECT i.category, sum(s.qty) AS qty, sum(s.amount) AS total FROM sales s JOIN items i ON s.item_id = i.item_id GROUP BY ROLLUP(i.category)",
    3: "SELECT item_id, sum(amount) AS total FROM sales GROUP BY item_id ORDER BY total DESC, item_id LIMIT 20",
    4: "SELECT count(*) AS n, sum(s.net_paid) AS paid FROM sales s JOIN customers c ON s.customer_id = c.customer_id WHERE c.region = 'West' AND s.amount > 500",
    5: "SELECT d.month, avg(s.amount) AS avg_amount, count(*) AS n FROM sales s JOIN date_dim d ON s.date_id = d.date_id WHERE d.year = 2024 GROUP BY d.month ORDER BY d.month",
    6: "SELECT count(DISTINCT customer_id) AS n FROM sales WHERE qty > 5",
}

TABLES_TXT = """# name\tkind\tpath (relative to the bundle folder)
sales\tglob\tsales-*.parquet
items\tfile\titems.parquet
customers\tfile\tcustomers.parquet
stores\tfile\tstores.parquet
date_dim\tfile\tdate_dim.parquet
"""


def sales_batch(rng: np.random.Generator, items: int, customers: int, stores: int, dates: int, start: int, stop: int) -> pa.RecordBatch:
    n = stop - start
    qty = rng.integers(1, 11, n).astype(np.int32)
    amount = np.round(rng.uniform(1, 1000, n), 6)
    return pa.RecordBatch.from_arrays(
        [
            np.arange(start + 1, stop + 1, dtype=np.int64),
            rng.integers(1, items + 1, n).astype(np.int64),
            rng.integers(1, customers + 1, n).astype(np.int64),
            rng.integers(1, stores + 1, n).astype(np.int64),
            rng.integers(1, dates + 1, n).astype(np.int64),
            qty,
            amount,
            np.round(amount * qty * (1 - rng.uniform(0, 0.3, n)), 6),
        ],
        names=["sale_id", "item_id", "customer_id", "store_id", "date_id", "qty", "amount", "net_paid"],
    )


def write_sales(folder: pathlib.Path, rows: int, items: int, customers: int, stores: int, dates: int, parts: int) -> None:
    rng = np.random.default_rng(SEED)
    per_part = (rows + parts - 1) // parts
    schema = sales_batch(rng, items, customers, stores, dates, 0, 1).schema
    for part in range(parts):
        start = part * per_part
        stop = min(start + per_part, rows)
        if start >= stop:
            break
        target = folder / f"sales-{part}.parquet.unfinished"
        with pq.ParquetWriter(target, schema) as writer:
            for at in range(start, stop, CHUNK):
                writer.write_batch(sales_batch(rng, items, customers, stores, dates, at, min(at + CHUNK, stop)), row_group_size=65_536)
        target.replace(folder / f"sales-{part}.parquet")


def write_dims(folder: pathlib.Path, items: int, customers: int, stores: int, dates: int) -> None:
    rng = np.random.default_rng(SEED + 1)
    pq.write_table(
        pa.table(
            {
                "item_id": np.arange(1, items + 1, dtype=np.int64),
                "category": np.array(CATEGORIES, dtype=object)[np.arange(items) % len(CATEGORIES)],
                "brand": np.array(BRANDS, dtype=object)[rng.integers(0, len(BRANDS), items)],
                "price": np.round(rng.uniform(1, 500, items), 6),
            }
        ),
        folder / "items.parquet",
    )
    pq.write_table(
        pa.table(
            {
                "customer_id": np.arange(1, customers + 1, dtype=np.int64),
                "region": np.array(REGIONS, dtype=object)[rng.integers(0, len(REGIONS), customers)],
                "age": rng.integers(18, 90, customers).astype(np.int32),
            }
        ),
        folder / "customers.parquet",
    )
    pq.write_table(
        pa.table(
            {
                "store_id": np.arange(1, stores + 1, dtype=np.int64),
                "city": np.array(CITIES, dtype=object)[rng.integers(0, len(CITIES), stores)],
                "size": rng.integers(1, 100, stores).astype(np.int32),
            }
        ),
        folder / "stores.parquet",
    )
    day = np.arange(1, dates + 1, dtype=np.int64)
    pq.write_table(
        pa.table(
            {
                "date_id": day,
                "year": (2021 + (day - 1) // 365).astype(np.int32),
                "month": (((day - 1) % 365) // 30 + 1).astype(np.int32),
                "day": (((day - 1) % 30) + 1).astype(np.int32),
            }
        ),
        folder / "date_dim.parquet",
    )


def computed(db: duckdb.DuckDBPyConnection, query: str) -> str:
    result = db.execute(query)
    names = [column[0] for column in result.description]
    lines = ["|".join(names)]
    lines += ["|".join("" if cell is None else str(cell) for cell in row) for row in result.fetchall()]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=200_000, help="rows of the sales fact table; small by default so a smoke run is quick")
    parser.add_argument("--items", type=int, default=10_000)
    parser.add_argument("--customers", type=int, default=20_000)
    parser.add_argument("--stores", type=int, default=100)
    parser.add_argument("--dates", type=int, default=1461, help="rows of date_dim, four years")
    parser.add_argument("--parts", type=int, default=4, help="Parquet files of sales")
    parser.add_argument("--folder", default="", help="default bench/data/realworld/example")
    arguments = parser.parse_args()
    folder = pathlib.Path(arguments.folder) if arguments.folder else ROOT / "example"
    (folder / "queries").mkdir(parents=True, exist_ok=True)
    (folder / "answers").mkdir(parents=True, exist_ok=True)
    write_sales(folder, arguments.rows, arguments.items, arguments.customers, arguments.stores, arguments.dates, arguments.parts)
    write_dims(folder, arguments.items, arguments.customers, arguments.stores, arguments.dates)
    (folder / "tables.txt").write_text(TABLES_TXT)

    db = duckdb.connect()
    db.execute(f"CREATE VIEW sales AS SELECT * FROM read_parquet('{folder}/sales-*.parquet')")
    for name in ("items", "customers", "stores", "date_dim"):
        db.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{folder}/{name}.parquet')")
    for number, query in QUERIES.items():
        (folder / "queries" / f"{number}.sql").write_text(query + "\n")
        (folder / "answers" / f"{number}.txt").write_text(computed(db, query))
    db.close()
    print(f"Ready: {folder} ({arguments.rows} sales rows)")


if __name__ == "__main__":
    main()
