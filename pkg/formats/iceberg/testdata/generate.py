# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "fastavro==1.14.0",
#   "pyarrow",
#   "pyiceberg[pyiceberg-core,sql-sqlite]==0.12.0",
#   "pyroaring",
# ]
# ///
"""Regenerates the fixture tables in `tables/`, run from the repo root:

    uv run pkg/formats/iceberg/testdata/generate.py

`events_v1` and `events_v2` are written by pyiceberg (another engine) so the reader is tested
against real v1 and v2 tables. `handmade_v2` is built here by hand (JSON metadata, fastavro
manifests) with exactly known entries for the pruning tests. `deleted_v2` and `deleted_v3` are
built by hand too: real Parquet data and delete files (position deletes, equality deletes) plus a
Puffin file with deletion vectors, with exactly known rows. All paths inside the fixtures are made
relative to the table folder, so the tables read the same from any checkout.
"""

import copy
import datetime
import itertools
import json
import shutil
import struct
import zlib
import uuid
from pathlib import Path

# Deterministic UUIDs, so the generated file names are stable across runs.
_uuid_counter = itertools.count(1)


def _fake_uuid4() -> uuid.UUID:
    return uuid.UUID(int=0xA000000000000000000000000000000 + next(_uuid_counter))


uuid.uuid4 = _fake_uuid4

import fastavro
import pyarrow as pa
import pyarrow.parquet as pq
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform, IdentityTransform, TruncateTransform
from pyiceberg.types import (
    BooleanType,
    DateType,
    DecimalType,
    DoubleType,
    IntegerType,
    LongType,
    NestedField,
    StringType,
    TimestamptzType,
)

OUT = Path(__file__).parent / "tables"
WAREHOUSE = Path("/tmp/iceberg-fixtures")

# Iceberg Appendix D single-value serialization: little-endian two's complement for the fixed
# width numbers, plain IEEE 754 little-endian for floats, raw bytes for strings, and a big-endian
# two's complement of the unscaled value for decimals.


def le32(v: int) -> bytes:
    return struct.pack("<i", v)


def le64(v: int) -> bytes:
    return struct.pack("<q", v)


def ledbl(v: float) -> bytes:
    return struct.pack("<d", v)


def dec(v: int) -> bytes:
    n = (v.bit_length() + 8) // 8
    return v.to_bytes(n, "big", signed=True)


def rewrite_avro(path: Path, change) -> None:
    with open(path, "rb") as f:
        reader = fastavro.reader(f)
        schema = reader.writer_schema
        records = [change(r) for r in reader]
    with open(path, "wb") as f:
        fastavro.writer(f, schema, records, codec="null")


def relativize(src: Path, table: str) -> Path:
    """Copies a pyiceberg table into OUT with every path relative to the table folder."""
    prefix = f"file://{WAREHOUSE}/demo/{table}/"
    dst = OUT / table
    shutil.copytree(src, dst)
    for meta in sorted((dst / "metadata").glob("*.metadata.json")):
        doc = json.loads(meta.read_text())
        doc["location"] = table
        for snap in doc.get("snapshots", []):
            snap["manifest-list"] = snap["manifest-list"].removeprefix(prefix)
        meta.write_text(json.dumps(doc, indent=2) + "\n")
    for avro in sorted((dst / "metadata").glob("*.avro")):
        if "snap-" in avro.name:  # manifest list
            rewrite_avro(avro, lambda r: {**r, "manifest_path": r["manifest_path"].removeprefix(prefix)})
        else:  # manifest
            def change(r):
                r["data_file"]["file_path"] = r["data_file"]["file_path"].removeprefix(prefix)
                return r

            rewrite_avro(avro, change)
    return dst


def pyiceberg_tables() -> None:
    shutil.rmtree(WAREHOUSE, ignore_errors=True)
    catalog = InMemoryCatalog("demo", warehouse=f"file://{WAREHOUSE}")
    catalog.create_namespace("demo")

    v1_schema = Schema(
        NestedField(1, "id", LongType(), required=False),
        NestedField(2, "name", StringType(), required=False),
        NestedField(3, "qty", IntegerType(), required=False),
    )
    v1_spec = PartitionSpec(PartitionField(2, 1000, IdentityTransform(), "name"))
    v1 = catalog.create_table("demo.events_v1", v1_schema, partition_spec=v1_spec, properties={"format-version": "1"})
    v1_schema_arrow = pa.schema([("id", pa.int64()), ("name", pa.string()), ("qty", pa.int32())])
    v1.append(
        pa.table({"id": [1, 2, 3], "name": ["a", "a", "b"], "qty": [10, 20, 30]}, schema=v1_schema_arrow)
    )
    v1.append(
        pa.table({"id": [4, 5], "name": ["b", "c"], "qty": [40, 50]}, schema=v1_schema_arrow)
    )
    relativize(WAREHOUSE / "demo/events_v1", "events_v1")

    v2_schema = Schema(
        NestedField(1, "id", LongType(), required=False),
        NestedField(2, "region", StringType(), required=False),
        NestedField(3, "at", TimestamptzType(), required=False),
        NestedField(4, "price", DoubleType(), required=False),
    )
    v2_spec = PartitionSpec(
        PartitionField(2, 1000, IdentityTransform(), "region"),
        PartitionField(3, 1001, DayTransform(), "at_day"),
    )
    v2 = catalog.create_table("demo.events_v2", v2_schema, partition_spec=v2_spec, properties={"format-version": "2"})
    v2_arrow = pa.schema(
        [("id", pa.int64()), ("region", pa.string()), ("at", pa.timestamp("us", tz="UTC")), ("price", pa.float64())]
    )
    days = [datetime.datetime(2024, 1, 2, tzinfo=datetime.timezone.utc), datetime.datetime(2024, 1, 3, tzinfo=datetime.timezone.utc), None]
    v2.append(pa.table({"id": [1, 2, 3], "region": ["eu", "us", None], "at": days, "price": [1.5, 2.5, None]}, schema=v2_arrow))
    v2.append(pa.table({"id": [4], "region": ["eu"], "at": [datetime.datetime(2024, 1, 2, tzinfo=datetime.timezone.utc)], "price": [10.0]}, schema=v2_arrow))
    v2.update_schema().add_column("note", StringType()).commit()
    v2.append(
        pa.table(
            {
                "id": [5],
                "region": ["us"],
                "at": [datetime.datetime(2024, 1, 4, tzinfo=datetime.timezone.utc)],
                "price": [5.0],
                "note": ["new"],
            },
            schema=pa.schema(
                [("id", pa.int64()), ("region", pa.string()), ("at", pa.timestamp("us", tz="UTC")), ("price", pa.float64()), ("note", pa.string())]
            ),
        )
    )
    relativize(WAREHOUSE / "demo/events_v2", "events_v2")


MANIFEST_ENTRY_V2 = {
    "type": "record",
    "name": "manifest_entry",
    "fields": [
        {"name": "status", "type": "int", "field-id": 0},
        {"name": "snapshot_id", "type": ["null", "long"], "default": None, "field-id": 1},
        {"name": "sequence_number", "type": ["null", "long"], "default": None, "field-id": 3},
        {"name": "file_sequence_number", "type": ["null", "long"], "default": None, "field-id": 4},
        {
            "name": "data_file",
            "type": {
                "type": "record",
                "name": "r2",
                "fields": [
                    {"name": "content", "type": "int", "default": 0, "field-id": 134},
                    {"name": "file_path", "type": "string", "field-id": 100},
                    {"name": "file_format", "type": "string", "default": "PARQUET", "field-id": 101},
                    {
                        "name": "partition",
                        "type": {
                            "type": "record",
                            "name": "r102",
                            "fields": [
                                {"name": "region", "type": ["null", "string"], "default": None, "field-id": 1000},
                                {"name": "qty_trunc", "type": ["null", "int"], "default": None, "field-id": 1001},
                            ],
                        },
                        "field-id": 102,
                    },
                    {"name": "record_count", "type": "long", "field-id": 103},
                    {"name": "file_size_in_bytes", "type": "long", "field-id": 104},
                    {"name": "column_sizes", "type": ["null", {"type": "map", "values": "long"}], "default": None, "field-id": 108},
                    {"name": "value_counts", "type": ["null", {"type": "map", "values": "long"}], "default": None, "field-id": 109},
                    {"name": "null_value_counts", "type": ["null", {"type": "map", "values": "long"}], "default": None, "field-id": 137},
                    {"name": "nan_value_counts", "type": ["null", {"type": "map", "values": "long"}], "default": None, "field-id": 138},
                    {"name": "lower_bounds", "type": ["null", {"type": "map", "values": "bytes"}], "default": None, "field-id": 125},
                    {"name": "upper_bounds", "type": ["null", {"type": "map", "values": "bytes"}], "default": None, "field-id": 128},
                    {"name": "key_metadata", "type": ["null", "bytes"], "default": None, "field-id": 131},
                    {"name": "split_offsets", "type": ["null", {"type": "array", "items": "long"}], "default": None, "field-id": 132},
                    {"name": "equality_ids", "type": ["null", {"type": "array", "items": "int"}], "default": None, "field-id": 135},
                    {"name": "sort_order_id", "type": ["null", "int"], "default": None, "field-id": 140},
                ],
            },
            "field-id": 2,
        },
    ],
}

# The manifest entry schema of the delete fixtures: an unpartitioned table (an empty partition
# record) that also carries the v3 deletion-vector fields 143-145.
MANIFEST_ENTRY_V2_UNPARTITIONED = copy.deepcopy(MANIFEST_ENTRY_V2)
MANIFEST_ENTRY_V2_UNPARTITIONED["fields"][-1]["type"]["fields"][3]["type"]["fields"] = []
_data_file_fields = MANIFEST_ENTRY_V2_UNPARTITIONED["fields"][-1]["type"]["fields"]
_data_file_fields += [
    {"name": "referenced_data_file", "type": ["null", "string"], "default": None, "field-id": 143},
    {"name": "content_offset", "type": ["null", "long"], "default": None, "field-id": 144},
    {"name": "content_size_in_bytes", "type": ["null", "long"], "default": None, "field-id": 145},
]

MANIFEST_LIST_V2 = {
    "type": "record",
    "name": "manifest_file",
    "fields": [
        {"name": "manifest_path", "type": "string", "field-id": 500},
        {"name": "manifest_length", "type": "long", "field-id": 501},
        {"name": "partition_spec_id", "type": "int", "field-id": 502},
        {"name": "content", "type": "int", "default": 0, "field-id": 517},
        {"name": "sequence_number", "type": "long", "default": 0, "field-id": 515},
        {"name": "min_sequence_number", "type": "long", "default": 0, "field-id": 516},
        {"name": "added_snapshot_id", "type": "long", "field-id": 503},
        {"name": "added_files_count", "type": "int", "field-id": 504},
        {"name": "existing_files_count", "type": "int", "field-id": 505},
        {"name": "deleted_files_count", "type": "int", "field-id": 506},
        {"name": "added_rows_count", "type": "long", "field-id": 512},
        {"name": "existing_rows_count", "type": "long", "field-id": 513},
        {"name": "deleted_rows_count", "type": "long", "field-id": 514},
        {
            "name": "partitions",
            "type": [
                "null",
                {
                    "type": "array",
                    "items": {
                        "type": "record",
                        "name": "r508",
                        "fields": [
                            {"name": "contains_null", "type": "boolean", "field-id": 518},
                            {"name": "contains_nan", "type": ["null", "boolean"], "default": None, "field-id": 522},
                            {"name": "lower_bound", "type": ["null", "bytes"], "default": None, "field-id": 520},
                            {"name": "upper_bound", "type": ["null", "bytes"], "default": None, "field-id": 521},
                        ],
                    },
                },
            ],
            "default": None,
            "field-id": 507,
        },
        {"name": "key_metadata", "type": ["null", "bytes"], "default": None, "field-id": 508},
    ],
}

SCHEMA_V2 = {
    "type": "struct",
    "schema-id": 0,
    "fields": [
        {"id": 1, "name": "id", "required": False, "type": "long"},
        {"id": 2, "name": "region", "required": False, "type": "string"},
        {"id": 3, "name": "qty", "required": False, "type": "int"},
        {"id": 4, "name": "price", "required": False, "type": "double"},
        {"id": 5, "name": "active", "required": False, "type": "boolean"},
        {"id": 6, "name": "amount", "required": False, "type": {"type": "decimal", "precision": 10, "scale": 2}},
        {"id": 7, "name": "day", "required": False, "type": "date"},
        {
            "id": 9,
            "name": "info",
            "required": False,
            "type": {
                "type": "struct",
                "fields": [
                    {"id": 10, "name": "note", "required": False, "type": "string"},
                    {"id": 11, "name": "score", "required": False, "type": "double"},
                ],
            },
        },
    ],
}


def entry(status: int, snapshot_id: int, seq: int, file_seq: int, path: str, partition: dict, records: int, size: int, counts: dict | None = None, nulls: dict | None = None, nans: dict | None = None, lower: dict | None = None, upper: dict | None = None) -> dict:
    return {
        "status": status,
        "snapshot_id": snapshot_id,
        "sequence_number": seq,
        "file_sequence_number": file_seq,
        "data_file": {
            "content": 0,
            "file_path": path,
            "file_format": "PARQUET",
            "partition": partition,
            "record_count": records,
            "file_size_in_bytes": size,
            "column_sizes": {str(k): size // 10 for k in (counts or {})},
            "value_counts": {str(k): v for k, v in (counts or {}).items()},
            "null_value_counts": {str(k): v for k, v in (nulls or {}).items()},
            "nan_value_counts": {str(k): v for k, v in (nans or {}).items()} if nans else None,
            "lower_bounds": {str(k): v for k, v in (lower or {}).items()} if lower else None,
            "upper_bounds": {str(k): v for k, v in (upper or {}).items()} if upper else None,
            "key_metadata": None,
            "split_offsets": [4],
            "equality_ids": None,
            "sort_order_id": None,
        },
    }


def handmade_v2() -> None:
    table = OUT / "handmade_v2"
    shutil.rmtree(table, ignore_errors=True)
    meta = table / "metadata"
    (table / "data").mkdir(parents=True)
    meta.mkdir(parents=True)

    m0 = [
        entry(
            1, 1, 1, 1, "data/f1.parquet", {"region": "eu", "qty_trunc": 0}, 10, 1000,
            counts={1: 10, 2: 10, 3: 10, 4: 10, 5: 10, 6: 10, 7: 10, 10: 10, 11: 10},
            nulls={1: 0, 2: 0, 3: 0},
            nans={4: 0},
            lower={1: le64(1), 2: b"eu", 3: le32(0), 4: ledbl(1.5), 5: b"\x01", 6: dec(1050), 7: le32(19724), 10: b"a", 11: ledbl(0.5)},
            upper={1: le64(10), 2: b"eu", 3: le32(9), 4: ledbl(9.5), 5: b"\x01", 6: dec(2050), 7: le32(19724), 10: b"m", 11: ledbl(8.5)},
        ),
        entry(
            1, 1, 1, 2, "data/f2.parquet", {"region": "us", "qty_trunc": 100}, 20, 2000,
            counts={1: 20, 4: 20},
            nulls={2: 5},
            lower={1: le64(100), 4: ledbl(10.0)},
            upper={1: le64(200), 4: ledbl(20.0)},
        ),
    ]
    m1 = [
        entry(1, 2, 2, 3, "data/f3.parquet", {"region": None, "qty_trunc": 50}, 5, 500, counts={1: 5, 2: 5}, nulls={1: 5, 2: 5}),
        entry(2, 2, 2, None, "data/old.parquet", {"region": "eu", "qty_trunc": 0}, 99, 9999, counts={1: 99}),
    ]
    m2 = [
        entry(
            1, 3, 3, 4, "data/f4.parquet", {"region": "eu", "qty_trunc": 20}, 7, 700,
            counts={1: 7}, nulls={1: 0}, lower={1: le64(300)}, upper={1: le64(400)},
        ),
        entry(1, 3, 3, 5, "data/f5.parquet", {"region": "us", "qty_trunc": 90}, 0, 50, counts={1: 0}),
    ]
    manifests = {"m0.avro": m0, "m1.avro": m1, "m2.avro": m2}
    lengths = {}
    for name, rows in manifests.items():
        with open(meta / name, "wb") as f:
            fastavro.writer(f, MANIFEST_ENTRY_V2, rows, codec="null", metadata={"format-version": "2", "content": "data"})
        lengths[name] = (meta / name).stat().st_size

    def manifest_list(name: str, rows: list[dict]) -> None:
        with open(meta / name, "wb") as f:
            fastavro.writer(f, MANIFEST_LIST_V2, rows, codec="null", metadata={"snapshot-id": str(rows[0]["added_snapshot_id"])})

    def mfile(manifest: str, snap: int, seq: int, added: int, existing: int, deleted: int, rows_added: int, rows_existing: int, rows_deleted: int, partitions=None) -> dict:
        return {
            "manifest_path": f"metadata/{manifest}",
            "manifest_length": lengths[manifest],
            "partition_spec_id": 0,
            "content": 0,
            "sequence_number": seq,
            "min_sequence_number": seq,
            "added_snapshot_id": snap,
            "added_files_count": added,
            "existing_files_count": existing,
            "deleted_files_count": deleted,
            "added_rows_count": rows_added,
            "existing_rows_count": rows_existing,
            "deleted_rows_count": rows_deleted,
            "partitions": partitions,
            "key_metadata": None,
        }

    summaries = [
        {"contains_null": False, "contains_nan": None, "lower_bound": b"eu", "upper_bound": b"us"},
        {"contains_null": True, "contains_nan": None, "lower_bound": le32(0), "upper_bound": le32(100)},
    ]
    manifest_list("snap-1.avro", [mfile("m0.avro", 1, 1, 2, 0, 0, 30, 0, 0, summaries)])
    manifest_list("snap-2.avro", [mfile("m0.avro", 1, 1, 0, 2, 0, 0, 30, 0, summaries), mfile("m1.avro", 2, 2, 1, 0, 1, 5, 0, 99)])
    manifest_list("snap-3.avro", [mfile("m2.avro", 3, 3, 2, 0, 0, 7, 0, 0)])

    doc = {
        "format-version": 2,
        "table-uuid": str(uuid.UUID("9c2f0b6a-1111-4a2b-8c3d-0123456789ab")),
        "location": "handmade_v2",
        "last-updated-ms": 1700000200000,
        "last-column-id": 11,
        "last-sequence-number": 3,
        "schemas": [SCHEMA_V2],
        "current-schema-id": 0,
        "partition-specs": [
            {
                "spec-id": 0,
                "fields": [
                    {"name": "region", "transform": "identity", "source-id": 2, "field-id": 1000},
                    {"name": "qty_trunc", "transform": "truncate[10]", "source-id": 3, "field-id": 1001},
                ],
            }
        ],
        "default-spec-id": 0,
        "last-partition-id": 1001,
        "properties": {"owner": "plasma-tests"},
        "current-snapshot-id": 3,
        "snapshots": [
            {"snapshot-id": 1, "sequence-number": 1, "timestamp-ms": 1700000000000, "manifest-list": "metadata/snap-1.avro", "summary": {"operation": "append", "added-data-files": "2", "added-records": "30"}},
            {"snapshot-id": 2, "sequence-number": 2, "timestamp-ms": 1700000100000, "manifest-list": "metadata/snap-2.avro", "summary": {"operation": "append", "added-data-files": "1"}},
            {"snapshot-id": 3, "sequence-number": 3, "timestamp-ms": 1700000200000, "manifest-list": "metadata/snap-3.avro", "summary": {"operation": "overwrite"}},
        ],
        "refs": {"main": {"snapshot-id": 3, "type": "branch"}},
    }
    (meta / "00000-handmade.metadata.json").write_text(json.dumps(doc, indent=2) + "\n")
    (meta / "version-hint.text").write_text("0\n")


# The field ids of the columns of a position delete file.
PATH_FIELD_ID = 2147483546
POS_FIELD_ID = 2147483545

# The magic bytes at the start of a serialized deletion vector (little-endian).
DV_MAGIC = 1681511377


def iceberg_field(name: str, kind: pa.DataType, field_id: int) -> pa.Field:
    return pa.field(name, kind, metadata={"PARQUET:field_id": str(field_id)})


def write_parquet(path: Path, columns: list[tuple[str, pa.DataType, int, list]]) -> int:
    """Writes a Parquet file whose columns carry Iceberg field ids; returns its size."""
    schema = pa.schema([iceberg_field(name, kind, fid) for name, kind, fid, _ in columns])
    table = pa.table({name: pa.array(values, type=kind) for name, kind, _, values in columns}, schema=schema)
    pq.write_table(table, path)
    return path.stat().st_size


def data_file_entry(status: int, snapshot_id: int, seq: int, file_seq: int, path: str, records: int, size: int) -> dict:
    return {
        "status": status,
        "snapshot_id": snapshot_id,
        "sequence_number": seq,
        "file_sequence_number": file_seq,
        "data_file": {
            "content": 0,
            "file_path": path,
            "file_format": "PARQUET",
            "partition": {},
            "record_count": records,
            "file_size_in_bytes": size,
            "column_sizes": None,
            "value_counts": None,
            "null_value_counts": None,
            "nan_value_counts": None,
            "lower_bounds": None,
            "upper_bounds": None,
            "key_metadata": None,
            "split_offsets": None,
            "equality_ids": None,
            "sort_order_id": None,
            "referenced_data_file": None,
            "content_offset": None,
            "content_size_in_bytes": None,
        },
    }


def delete_file_entry(
    status: int,
    snapshot_id: int,
    seq: int,
    file_seq: int,
    path: str,
    file_format: str,
    content: int,
    records: int,
    size: int,
    equality_ids: list[int] | None = None,
    lower: dict | None = None,
    upper: dict | None = None,
    referenced: str | None = None,
    offset: int | None = None,
    blob_size: int | None = None,
) -> dict:
    return {
        "status": status,
        "snapshot_id": snapshot_id,
        "sequence_number": seq,
        "file_sequence_number": file_seq,
        "data_file": {
            "content": content,
            "file_path": path,
            "file_format": file_format,
            "partition": {},
            "record_count": records,
            "file_size_in_bytes": size,
            "column_sizes": None,
            "value_counts": None,
            "null_value_counts": None,
            "nan_value_counts": None,
            "lower_bounds": lower,
            "upper_bounds": upper,
            "key_metadata": None,
            "split_offsets": None,
            "equality_ids": equality_ids,
            "sort_order_id": None,
            "referenced_data_file": referenced,
            "content_offset": offset,
            "content_size_in_bytes": blob_size,
        },
    }


def write_manifest(meta: Path, name: str, rows: list[dict], content: str) -> int:
    with open(meta / name, "wb") as f:
        fastavro.writer(f, MANIFEST_ENTRY_V2_UNPARTITIONED, rows, codec="null", metadata={"format-version": "2", "content": content})
    return (meta / name).stat().st_size


def write_manifest_list(meta: Path, name: str, rows: list[dict]) -> None:
    with open(meta / name, "wb") as f:
        fastavro.writer(f, MANIFEST_LIST_V2, rows, codec="null", metadata={"snapshot-id": str(rows[0]["added_snapshot_id"])})


def unpartitioned_mfile(manifest: str, length: int, content: int, snap: int, seq: int, added: int, existing: int, rows_added: int, rows_existing: int) -> dict:
    return {
        "manifest_path": f"metadata/{manifest}",
        "manifest_length": length,
        "partition_spec_id": 0,
        "content": content,
        "sequence_number": seq,
        "min_sequence_number": seq,
        "added_snapshot_id": snap,
        "added_files_count": added,
        "existing_files_count": existing,
        "deleted_files_count": 0,
        "added_rows_count": rows_added,
        "existing_rows_count": rows_existing,
        "deleted_rows_count": 0,
        "partitions": None,
        "key_metadata": None,
    }


def unpartitioned_metadata_doc(table: str, format_version: int, last_seq: int, snapshots: list[dict]) -> dict:
    return {
        "format-version": format_version,
        "table-uuid": str(uuid.UUID("9c2f0b6a-2222-4a2b-8c3d-0123456789ab")),
        "location": table,
        "last-updated-ms": 1700000200000,
        "last-column-id": 3,
        "last-sequence-number": last_seq,
        "schemas": [
            {
                "type": "struct",
                "schema-id": 0,
                "fields": [
                    {"id": 1, "name": "id", "required": False, "type": "long"},
                    {"id": 2, "name": "name", "required": False, "type": "string"},
                    {"id": 3, "name": "qty", "required": False, "type": "int"},
                ],
            }
        ],
        "current-schema-id": 0,
        "partition-specs": [{"spec-id": 0, "fields": []}],
        "default-spec-id": 0,
        "last-partition-id": 1000,
        "properties": {"owner": "plasma-tests"},
        "current-snapshot-id": snapshots[-1]["snapshot-id"],
        "snapshots": snapshots,
        "refs": {"main": {"snapshot-id": snapshots[-1]["snapshot-id"], "type": "branch"}},
    }


def deleted_v2() -> None:
    """A format-version 2 table with position deletes and an equality delete file.

    Snapshot 1 adds three data files; snapshot 2 adds a position delete file that deletes rows 1 and 3
    of d1 and row 0 of d2, an equality delete file that deletes the rows with id 2 and 7, and a second
    position delete file that deletes every row of d3 and names d3 in its `file_path` bounds.
    """
    table = OUT / "deleted_v2"
    shutil.rmtree(table, ignore_errors=True)
    meta = table / "metadata"
    data = table / "data"
    data.mkdir(parents=True)
    meta.mkdir(parents=True)

    import pyarrow.parquet as pq

    sizes = {}
    sizes["d1"] = write_parquet(
        data / "d1.parquet",
        [("id", pa.int64(), 1, [1, 2, 3, 4, 5]), ("name", pa.string(), 2, ["a", "b", "c", "d", "e"]), ("qty", pa.int32(), 3, [10, 20, 30, 40, 50])],
    )
    sizes["d2"] = write_parquet(
        data / "d2.parquet",
        [("id", pa.int64(), 1, [6, 7, 8]), ("name", pa.string(), 2, ["f", "g", "h"]), ("qty", pa.int32(), 3, [60, 70, 80])],
    )
    sizes["d3"] = write_parquet(
        data / "d3.parquet",
        [("id", pa.int64(), 1, [9, 10, 11, 12]), ("name", pa.string(), 2, ["i", "j", "k", "l"]), ("qty", pa.int32(), 3, [90, 100, 110, 120])],
    )
    sizes["pd1"] = write_parquet(
        data / "pd1.parquet",
        [
            ("file_path", pa.string(), PATH_FIELD_ID, ["data/d1.parquet", "data/d1.parquet", "data/d2.parquet"]),
            ("pos", pa.int64(), POS_FIELD_ID, [1, 3, 0]),
        ],
    )
    sizes["pd2"] = write_parquet(
        data / "pd2.parquet",
        [
            ("file_path", pa.string(), PATH_FIELD_ID, ["data/d3.parquet"] * 4),
            ("pos", pa.int64(), POS_FIELD_ID, [0, 1, 2, 3]),
        ],
    )
    sizes["ed1"] = write_parquet(data / "ed1.parquet", [("id", pa.int64(), 1, [2, 7])])

    m0 = [
        data_file_entry(1, 1, 1, 1, "data/d1.parquet", 5, sizes["d1"]),
        data_file_entry(1, 1, 1, 2, "data/d2.parquet", 3, sizes["d2"]),
        data_file_entry(1, 1, 1, 3, "data/d3.parquet", 4, sizes["d3"]),
    ]
    md0 = [
        delete_file_entry(1, 2, 2, 4, "data/pd1.parquet", "PARQUET", 1, 3, sizes["pd1"]),
        delete_file_entry(1, 2, 2, 5, "data/ed1.parquet", "PARQUET", 2, 2, sizes["ed1"], equality_ids=[1]),
        delete_file_entry(
            1, 2, 2, 6, "data/pd2.parquet", "PARQUET", 1, 4, sizes["pd2"],
            lower={str(PATH_FIELD_ID): b"data/d3.parquet"}, upper={str(PATH_FIELD_ID): b"data/d3.parquet"},
        ),
    ]
    m0_len = write_manifest(meta, "m0.avro", m0, "data")
    md0_len = write_manifest(meta, "md0.avro", md0, "deletes")
    write_manifest_list(meta, "snap-1.avro", [unpartitioned_mfile("m0.avro", m0_len, 0, 1, 1, 3, 0, 12, 0)])
    write_manifest_list(
        meta,
        "snap-2.avro",
        [unpartitioned_mfile("m0.avro", m0_len, 0, 1, 1, 0, 3, 0, 12), unpartitioned_mfile("md0.avro", md0_len, 1, 2, 2, 3, 0, 9, 0)],
    )

    doc = unpartitioned_metadata_doc(
        "deleted_v2",
        2,
        2,
        [
            {"snapshot-id": 1, "sequence-number": 1, "timestamp-ms": 1700000000000, "manifest-list": "metadata/snap-1.avro", "summary": {"operation": "append", "added-data-files": "3"}},
            {"snapshot-id": 2, "sequence-number": 2, "timestamp-ms": 1700000100000, "manifest-list": "metadata/snap-2.avro", "summary": {"operation": "delete", "added-delete-files": "3", "total-delete-files": "3"}},
        ],
    )
    (meta / "00000-deleted.metadata.json").write_text(json.dumps(doc, indent=2) + "\n")
    (meta / "version-hint.text").write_text("0\n")


def dv_blob(positions: list[int]) -> bytes:
    """A deletion-vector-v1 blob: big-endian length, magic and Roaring bitmap, big-endian CRC-32."""
    import pyroaring

    bitmap = pyroaring.BitMap(positions)
    payload = struct.pack("<Q", 1) + struct.pack("<I", 0) + bitmap.serialize()
    body = struct.pack("<I", DV_MAGIC) + payload
    return struct.pack(">I", len(body)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def puffin_file(blobs: list[tuple[str, bytes]]) -> bytes:
    """A Puffin file holding one deletion-vector-v1 blob per `(referenced data file, blob)`."""
    out = bytearray(b"PFA1")
    entries = []
    for referenced, blob in blobs:
        entries.append(
            {
                "type": "iceberg.deletion-vector.v1",
                "fields": [POS_FIELD_ID],
                "snapshot-id": -1,
                "sequence-number": -1,
                "offset": len(out),
                "length": len(blob),
                "properties": {"referenced-data-file": referenced},
            }
        )
        out += blob
    footer = json.dumps({"blobs": entries, "properties": {}}).encode()
    out += footer + struct.pack("<i", len(footer)) + b"\x00\x00\x00\x00" + b"PFA1"
    return bytes(out)


def deleted_v3() -> None:
    """A format-version 3 table with deletion vectors in one Puffin file.

    Snapshot 1 adds two data files; snapshot 2 adds a Puffin file whose first vector deletes rows 1
    and 4 of v1 and whose second vector deletes every row of v2.
    """
    table = OUT / "deleted_v3"
    shutil.rmtree(table, ignore_errors=True)
    meta = table / "metadata"
    data = table / "data"
    data.mkdir(parents=True)
    meta.mkdir(parents=True)

    import pyarrow.parquet as pq

    sizes = {}
    sizes["v1"] = write_parquet(
        data / "v1.parquet",
        [("id", pa.int64(), 1, [1, 2, 3, 4, 5, 6]), ("name", pa.string(), 2, ["a", "b", "c", "d", "e", "f"]), ("qty", pa.int32(), 3, [10, 20, 30, 40, 50, 60])],
    )
    sizes["v2"] = write_parquet(
        data / "v2.parquet",
        [("id", pa.int64(), 1, [10, 11, 12]), ("name", pa.string(), 2, ["x", "y", "z"]), ("qty", pa.int32(), 3, [100, 110, 120])],
    )
    blob_v1 = dv_blob([1, 4])
    blob_v2 = dv_blob([0, 1, 2])
    puffin = puffin_file([("data/v1.parquet", blob_v1), ("data/v2.parquet", blob_v2)])
    (data / "dv.puffin").write_bytes(puffin)
    sizes["dv"] = len(puffin)
    offset_v1 = 4
    offset_v2 = 4 + len(blob_v1)

    m0 = [
        data_file_entry(1, 1, 1, 1, "data/v1.parquet", 6, sizes["v1"]),
        data_file_entry(1, 1, 1, 2, "data/v2.parquet", 3, sizes["v2"]),
    ]
    md0 = [
        delete_file_entry(1, 2, 2, 3, "data/dv.puffin", "PUFFIN", 1, 2, sizes["dv"], referenced="data/v1.parquet", offset=offset_v1, blob_size=len(blob_v1)),
        delete_file_entry(1, 2, 2, 3, "data/dv.puffin", "PUFFIN", 1, 3, sizes["dv"], referenced="data/v2.parquet", offset=offset_v2, blob_size=len(blob_v2)),
    ]
    m0_len = write_manifest(meta, "m0.avro", m0, "data")
    md0_len = write_manifest(meta, "md0.avro", md0, "deletes")
    write_manifest_list(meta, "snap-1.avro", [unpartitioned_mfile("m0.avro", m0_len, 0, 1, 1, 2, 0, 9, 0)])
    write_manifest_list(
        meta,
        "snap-2.avro",
        [unpartitioned_mfile("m0.avro", m0_len, 0, 1, 1, 0, 2, 0, 9), unpartitioned_mfile("md0.avro", md0_len, 1, 2, 2, 2, 0, 5, 0)],
    )

    doc = unpartitioned_metadata_doc(
        "deleted_v3",
        3,
        2,
        [
            {"snapshot-id": 1, "sequence-number": 1, "timestamp-ms": 1700000000000, "manifest-list": "metadata/snap-1.avro", "summary": {"operation": "append", "added-data-files": "2"}},
            {"snapshot-id": 2, "sequence-number": 2, "timestamp-ms": 1700000100000, "manifest-list": "metadata/snap-2.avro", "summary": {"operation": "delete", "added-delete-files": "2", "total-delete-files": "2"}},
        ],
    )
    (meta / "00000-deleted.metadata.json").write_text(json.dumps(doc, indent=2) + "\n")
    (meta / "version-hint.text").write_text("0\n")


shutil.rmtree(OUT, ignore_errors=True)
OUT.mkdir(parents=True)
pyiceberg_tables()
handmade_v2()
deleted_v2()
deleted_v3()

for table in sorted(OUT.iterdir()):
    print(f"== {table.name}")
    for p in sorted(table.rglob("*")):
        if p.is_file():
            print(f"   {p.relative_to(table)}  {p.stat().st_size} bytes")
