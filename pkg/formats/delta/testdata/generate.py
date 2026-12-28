# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow==27.0.0"]
# ///
import datetime
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

OUT = Path(__file__).parent
UTC = datetime.UTC

text = pa.string()
number = pa.int64()
texts = pa.map_(text, text)
values = pa.struct([("id", number), ("at", pa.timestamp("us", "UTC")), ("inner", pa.struct([("x", pa.int32())]))])
nulls = pa.struct([("id", number), ("at", number), ("inner", pa.struct([("x", number)]))])
parsed = pa.struct([("numRecords", number), ("minValues", values), ("maxValues", values), ("nullCount", nulls), ("tightBounds", pa.bool_())])
vector = pa.struct([("storageType", text), ("pathOrInlineDv", text), ("offset", pa.int32()), ("sizeInBytes", pa.int32()), ("cardinality", number)])
schema = pa.schema(
    [
        ("txn", pa.struct([("appId", text), ("version", number)])),
        ("protocol", pa.struct([("minReaderVersion", pa.int32()), ("minWriterVersion", pa.int32()), ("readerFeatures", pa.list_(text)), ("writerFeatures", pa.list_(text))])),
        ("metaData", pa.struct([("id", text), ("name", text), ("description", text), ("format", pa.struct([("provider", text), ("options", texts)])), ("schemaString", text), ("partitionColumns", pa.list_(text)), ("configuration", texts), ("createdTime", number)])),
        ("add", pa.struct([("path", text), ("partitionValues", texts), ("size", number), ("modificationTime", number), ("dataChange", pa.bool_()), ("stats", text), ("stats_parsed", parsed), ("deletionVector", vector)])),
        ("remove", pa.struct([("path", text), ("deletionTimestamp", number), ("dataChange", pa.bool_())])),
        ("sidecar", pa.struct([("path", text), ("sizeInBytes", number), ("modificationTime", number)])),
        ("checkpointMetadata", pa.struct([("version", number)])),
    ]
)

fields = [
    {"name": "id", "type": "long", "nullable": True, "metadata": {}},
    {"name": "at", "type": "timestamp", "nullable": True, "metadata": {}},
    {"name": "inner", "type": {"type": "struct", "fields": [{"name": "x", "type": "integer", "nullable": True, "metadata": {}}]}, "nullable": True, "metadata": {}},
    {"name": "letter", "type": "string", "nullable": True, "metadata": {}},
]
protocol = {"protocol": {"minReaderVersion": 3, "minWriterVersion": 7, "readerFeatures": ["v2Checkpoint"], "writerFeatures": ["v2Checkpoint"]}}
metadata = {
    "metaData": {
        "id": "t-1",
        "name": "letters",
        "format": {"provider": "parquet", "options": []},
        "schemaString": json.dumps({"type": "struct", "fields": fields}),
        "partitionColumns": ["letter"],
        "configuration": [("delta.checkpointInterval", "2"), ("delta.appendOnly", "false")],
        "createdTime": 1700000000000,
    }
}
stats = json.dumps({"numRecords": 3, "minValues": {"id": 1}, "maxValues": {"id": 9}, "nullCount": {"id": 0}})
low = {"id": -5, "at": datetime.datetime(2020, 1, 1, tzinfo=UTC), "inner": {"x": 1}}
high = {"id": 5, "at": datetime.datetime(2020, 1, 2, tzinfo=UTC), "inner": {"x": 2}}
added = [
    {"add": {"path": "letter=a/1.parquet", "partitionValues": [("letter", "a")], "size": 10, "modificationTime": 1, "dataChange": False, "stats": stats}},
    {"add": {"path": "letter=b%20c/2.parquet", "partitionValues": [("letter", "b c")], "size": 20, "modificationTime": 2, "dataChange": False, "stats_parsed": {"numRecords": 4, "minValues": low, "maxValues": high, "nullCount": {"id": 1, "at": 0, "inner": {"x": 2}}}}},
    {"add": {"path": "3.parquet", "partitionValues": [("letter", None)], "size": 30, "modificationTime": 3, "dataChange": False}},
]
removed = [{"remove": {"path": "letter=a/0.parquet", "deletionTimestamp": 5, "dataChange": True}}]


def write(name: str, rows: list[dict]) -> None:
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), OUT / f"{name}.parquet", compression="snappy")


write("classic", [{"txn": {"appId": "a", "version": 1}}, protocol, metadata, *added, *removed])
write("part_1", [protocol, added[0], removed[0]])
write("part_2", [metadata, *added[1:]])
write("v2", [{"checkpointMetadata": {"version": 2}}, protocol, metadata, {"sidecar": {"path": "side%2D1.parquet", "sizeInBytes": 1, "modificationTime": 1}}, {"sidecar": {"path": "side-2.parquet", "sizeInBytes": 1, "modificationTime": 1}}])
write("side_1", added[:1] + removed)
write("side_2", added[1:])

features = {"protocol": {"minReaderVersion": 3, "minWriterVersion": 7, "readerFeatures": ["deletionVectors"], "writerFeatures": ["deletionVectors"]}}
# The rows 3, 4, 7, 11, 18 and 29.
inline = {"storageType": "i", "pathOrInlineDv": "^Bg9^0rr910000000000iXQKl0rr91000f55c8Xg0@@D72lkbi5=-{L", "sizeInBytes": 44, "cardinality": 6}
in_file = {"storageType": "u", "pathOrInlineDv": "ab^-aqEH.-t@S}K{vb[*k^", "offset": 4, "sizeInBytes": 36, "cardinality": 2}
write("vectors", [features, metadata, {"add": added[0]["add"] | {"deletionVector": inline}}, {"add": added[1]["add"] | {"deletionVector": in_file}}, added[2]])

item = pa.struct([("a", pa.int32()), ("b", text)])
rows = pa.table(
    {
        "id": pa.array([1, None, 3], number),
        "stamp": pa.array([datetime.datetime(2020, 1, 1, 12, 0, 0, 123456), None, datetime.datetime(1969, 12, 31, 23, 59, 59, 999999)], pa.timestamp("us")),
        "unmarked": pa.array([b"one", None, "drei \N{SNOWMAN}".encode()], pa.binary()),
        "pair": pa.array([{"a": 1, "b": "x"}, None, {"a": None, "b": "z"}], item),
        "items": pa.array([[{"a": 1, "b": "x"}, None], [], None], pa.list_(item)),
        "words": pa.array([[("k", 1)], None, [("m", None), ("n", 2)]], pa.map_(text, pa.int32())),
        "extra": pa.array([7, 8, 9], pa.int32()),
        "letter": pa.array(["wrong", "wrong", "wrong"], text),
    }
)
pq.write_table(rows, OUT / "rows.parquet", compression="snappy", use_deprecated_int96_timestamps=True)


def numbered(name: str, kind: pa.DataType, number: int) -> pa.Field:
    return pa.field(name, kind, metadata={"PARQUET:field_id": str(number)})


mapped = pa.schema(
    [
        numbered("one", pa.int64(), 1),
        numbered("two", pa.int64(), 2),
        numbered("pair", pa.struct([numbered("x", pa.int32(), 4), numbered("y", pa.int32(), 5)]), 3),
        numbered("items", pa.list_(pa.struct([numbered("x", pa.int32(), 7), numbered("y", pa.int32(), 8)])), 6),
        numbered("words", pa.map_(text, pa.struct([numbered("x", pa.int32(), 10), numbered("y", pa.int32(), 11)])), 9),
        numbered("plain", pa.list_(pa.int32()), 12),
    ]
)
mapped_rows = [
    {"one": 1, "two": 2, "pair": {"x": 4, "y": 5}, "items": [{"x": 7, "y": 8}, None], "words": [("k", {"x": 10, "y": 11})], "plain": [12]},
    {"one": None, "two": 20, "pair": None, "items": [], "words": None, "plain": [None]},
]
pq.write_table(pa.Table.from_pylist(mapped_rows, schema=mapped), OUT / "mapped.parquet", compression="snappy")
