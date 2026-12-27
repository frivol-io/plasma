# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow==27.0.0"]
# ///
import decimal
import math
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ROWS = 600
IDS = range(ROWS)


def real(i):
    if i % 200 == 150:
        return math.nan
    return -0.0 if i // 20 == 5 else (i - 100) / 4


table = pa.table(
    {
        "id": pa.array(IDS, pa.int32()),
        "big": pa.array(
            [None if i % 7 == 0 or i // 50 == 3 else (i // 30 * 7919) % 100 for i in IDS],
            pa.int64(),
        ),
        "unsigned": pa.array([2**32 - 1 - i * 5_000_000 for i in IDS], pa.uint32()),
        "price": pa.array([decimal.Decimal(i - 300) / 100 for i in IDS], pa.decimal128(20, 2)),
        "real": pa.array([real(i) for i in IDS], pa.float64()),
        "text": pa.array(
            [None if i % 11 == 0 else f"{'é' * (i // 100)}{i // 3:03}" for i in IDS], pa.string()
        ),
        "tags": pa.array([[i, i + 1] if i % 2 else [] for i in IDS], pa.list_(pa.int32())),
    }
)

pq.write_table(
    table,
    Path(__file__).parent / "page_index.parquet",
    row_group_size=250,
    max_rows_per_page=40,
    write_batch_size=8,
    data_page_size=250,
    use_dictionary=["text"],
    compression="none",
    store_schema=False,
    write_page_index=True,
    bloom_filter_options={
        name: {"ndv": 120, "fpp": 0.05}
        for name in ["id", "big", "unsigned", "price", "real", "text"]
    },
)
