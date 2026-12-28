# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow==27.0.0"]
# ///
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

OUT = Path(__file__).parent

pair = pa.struct([pa.field("n", pa.int64()), pa.field("t", pa.string())])
schema = pa.schema(
    [
        pa.field("words", pa.map_(pa.string(), pa.int32())),
        pa.field("needed", pa.map_(pa.int64(), pa.string()), nullable=False),
        pa.field("pairs", pa.map_(pa.string(), pair)),
        pa.field("lists", pa.map_(pa.string(), pa.list_(pa.int32()))),
        pa.field("maps", pa.list_(pa.map_(pa.string(), pa.string()))),
        pa.field("list_first", pa.struct([pa.field("l", pa.list_(pa.int32())), pa.field("m", pa.map_(pa.string(), pa.int32())), pa.field("n", pa.int32())])),
    ]
)

rows = [
    ([("a", 1), ("b", None)], [(1, "x")], [("p", (1, "one")), ("q", None)], [("l", [1, 2]), ("m", None), ("n", [])], [[("k", "v")], [], None], ([1, 2, 3], [("x", 1), ("y", 2)], 7)),
    (None, [], None, None, None, None),
    ([], [(2, None), (3, "z")], [], [], [], ([], [], None)),
    ([("c", 3)], [], [("r", (None, None))], [("o", [None, 5])], [[("k", None), ("j", "w")]], (None, None, 8)),
    ([("a", 4), ("d", 5), ("e", 6)], [(4, "y")], [("s", (2, "two"))], [("p", [6])], None, ([4], [("z", None)], 9)),
]

columns = [pa.array([row[i] for row in rows], type=field.type) for i, field in enumerate(schema) if i < 5]
first = [None if row[5] is None else dict(zip(("l", "m", "n"), row[5])) for row in rows]
columns.append(pa.array(first, type=schema.field("list_first").type))
table = pa.Table.from_arrays(columns, schema=schema)

for version in ("1.0", "2.0"):
    pq.write_table(table, OUT / f"maps_v{version.replace('.', '')}.parquet", data_page_version=version, compression="snappy")
