# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow==27.0.0"]
# ///
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

OUT = Path(__file__).parent


def numbers(i: int) -> list[int | None] | None:
    if i % 11 == 0:
        return None
    # Row 500 is longer than a page.
    return [None if k % 7 == 3 else i + k for k in range(700 if i == 500 else i % 5)]


table = pa.table(
    {
        "numbers": pa.array([numbers(i) for i in range(1000)], pa.list_(pa.int32())),
        "pairs": pa.array([None if i % 13 == 0 else {"n": i, "words": [f"w{k}" for k in range(i % 4)]} for i in range(1000)], pa.struct([("n", pa.int64()), ("words", pa.list_(pa.string()))])),
        "needed": pa.array([{"n": i} for i in range(1000)], pa.struct([pa.field("n", pa.int64(), nullable=False)])),
    },
    schema=pa.schema(
        [
            pa.field("numbers", pa.list_(pa.int32())),
            pa.field("pairs", pa.struct([("n", pa.int64()), ("words", pa.list_(pa.string()))])),
            pa.field("needed", pa.struct([pa.field("n", pa.int64(), nullable=False)]), nullable=False),
        ]
    ),
)
pq.write_table(table, OUT / "nested_batches.parquet", compression="snappy", row_group_size=600, data_page_size=512, write_batch_size=16)
