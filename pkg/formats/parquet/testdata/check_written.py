# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow==27.0.0", "duckdb==2.0.1"]
# ///
"""Checks written_by_plasma.parquet, which the writer tests compare with what Plasma writes."""

import datetime
import decimal
import math
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

FILE = Path(__file__).with_name("written_by_plasma.parquet")
EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.UTC)


def real(i):
    return None if i % 7 == 0 else math.nan if i % 7 == 1 else i / 4


ROWS = [
    {
        "small": i % 256 - 128,
        "unsigned": 2**64 - 1 - i,
        "real": real(i),
        "day": EPOCH.date() + datetime.timedelta(days=i - 150),
        "instant": EPOCH + datetime.timedelta(microseconds=i * 1_000_001),
        "price": decimal.Decimal(i - 150).scaleb(-2),
        "total": decimal.Decimal((i - 150) * 1_000_000_007).scaleb(-5),
        "flag": None if i % 3 == 0 else i % 2 == 0,
        "label": None if i >= 200 else "é" * (1 + i % 4 * 20),
    }
    for i in range(300)
]

SCHEMA = pa.schema(
    [
        pa.field("small", pa.int8(), False),
        pa.field("unsigned", pa.uint64(), False),
        pa.field("real", pa.float64()),
        pa.field("day", pa.date32(), False),
        pa.field("instant", pa.timestamp("us", "UTC"), False),
        pa.field("price", pa.decimal128(9, 2), False),
        pa.field("total", pa.decimal128(25, 5), False),
        pa.field("flag", pa.bool_()),
        pa.field("label", pa.string()),
    ]
)


def comparable(rows):
    return [
        {k: "NaN" if isinstance(v, float) and math.isnan(v) else v for k, v in row.items()}
        for row in rows
    ]


file = pq.ParquetFile(FILE, page_checksum_verification=True)
table = file.read()
assert table.schema.equals(SCHEMA), table.schema
assert comparable(table.to_pylist()) == comparable(ROWS)

metadata = file.metadata
assert [metadata.row_group(g).num_rows for g in range(metadata.num_row_groups)] == [200, 100]
for g, part in enumerate([ROWS[:200], ROWS[200:]]):
    for c, name in enumerate(SCHEMA.names):
        statistics = metadata.row_group(g).column(c).statistics
        values = [r[name] for r in part if r[name] is not None]
        assert statistics.null_count == len(part) - len(values), name
        values = [v for v in values if v == v]
        if not values:
            assert not statistics.has_min_max, name
        elif name == "instant":
            assert statistics.min_raw == (min(values) - EPOCH) // datetime.timedelta(microseconds=1)
            assert statistics.max_raw == (max(values) - EPOCH) // datetime.timedelta(microseconds=1)
        elif name == "label":
            assert (statistics.min, statistics.max) == ("é", "é" * 31 + "ê")
        else:
            assert (statistics.min, statistics.max) == (min(values), max(values)), name

connection = duckdb.connect()
connection.execute("SET TimeZone = 'UTC'")
relation = connection.sql(f"SELECT * FROM read_parquet('{FILE}')")
assert comparable(relation.to_arrow_table().to_pylist()) == comparable(ROWS)
bounds = connection.sql(
    "SELECT stats_nan_count, min_is_exact, max_is_exact, path_in_schema, row_group_id "
    f"FROM parquet_metadata('{FILE}')"
).fetchall()
for nans, low_exact, high_exact, name, group in bounds:
    if name == "real":
        assert nans == sum(1 for i in range(group * 200, 200 + group * 100) if i % 7 == 1)
    if name == "label" and group == 0:
        assert (low_exact, high_exact) == (True, False)
print("ok")
