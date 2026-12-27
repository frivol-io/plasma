# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow==27.0.0"]
# ///
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

OUT = Path(__file__).parent

schema = pa.schema(
    [
        pa.field("nums", pa.list_(pa.int64()), nullable=True),
        pa.field("tags", pa.list_(pa.string()), nullable=False),
        pa.field(
            "point",
            pa.struct([pa.field("x", pa.int32(), nullable=True), pa.field("y", pa.string(), nullable=False)]),
            nullable=True,
        ),
        pa.field(
            "grids",
            pa.list_(pa.list_(pa.int32())),
            nullable=True,
        ),
        pa.field(
            "items",
            pa.list_(pa.struct([pa.field("id", pa.int64(), nullable=False), pa.field("note", pa.string(), nullable=True)])),
            nullable=True,
        ),
    ]
)

rows = [
    ([1, 2, 3], ["a", "b"], (10, "ten"), [[1, 2], [], [3]], [(1, "one"), (2, None)]),
    (None, [], None, None, None),
    ([], ["c"], (None, "zero"), [[]], [(3, "three")]),
    ([4], ["d", "e", "f"], (40, "forty"), [[7]], []),
    (None, ["g"], None, [[], [8, 9]], [(4, None)]),
]

table = pa.Table.from_pylist([dict(zip(schema.names, row)) for row in rows], schema=schema)

for version in ("1.0", "2.0"):
    pq.write_table(
        table,
        OUT / f"nested_v{version.replace('.', '')}.parquet",
        data_page_version=version,
        compression="snappy",
    )

pq.write_table(
    table,
    OUT / "nested_dict.parquet",
    data_page_version="2.0",
    compression="snappy",
    use_dictionary=["tags", "point", "items"],
)
