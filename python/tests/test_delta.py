"""Query Delta Lake tables from Python: ``pm.scan_delta``, ``pm.read_delta`` and ``pm.sql``.

The fixtures are small Delta tables written here: a Parquet file per data file, and a JSON log in
``_delta_log``. They cover several versions, a deletion vector, partition pruning with statistics, and
column mapping.
"""

import json
import os
import struct
import zlib

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import plasma as pm

Z85 = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.-:+=^!/*?&<>()[]{}@%$$#"


def z85(data: bytes) -> str:
    out = []
    for g in range(len(data) // 4):
        word = struct.unpack(">I", data[g * 4 : g * 4 + 4])[0]
        chars = []
        for shift in (85**4, 85**3, 85**2, 85, 1):
            digit, word = divmod(word, shift)
            chars.append(Z85[digit])
        out.append("".join(chars))
    return "".join(out)


def inline_deletion_vector(deleted: list[int]) -> dict:
    """An inline deletion vector (storage type ``i``) that deletes the rows `deleted` of a file."""
    bitmap = struct.pack("<II", 12346, 1) + struct.pack("<HH", 0, len(deleted) - 1) + struct.pack("<I", 16)
    bitmap += b"".join(struct.pack("<H", r) for r in sorted(deleted))
    data = struct.pack("<I", 1681511377) + struct.pack("<Q", 1) + struct.pack("<I", 0) + bitmap
    size = len(data)
    while len(data) % 4:
        data += b"\0"
    return {"storageType": "i", "pathOrInlineDv": z85(data), "sizeInBytes": size, "cardinality": len(deleted)}


def write_log(table: str, actions: list[dict], version: int = 0, modified_ms: int | None = None) -> None:
    os.makedirs(os.path.join(table, "_delta_log"), exist_ok=True)
    name = f"{version:020d}.json"
    path = os.path.join(table, "_delta_log", name)
    with open(path, "w") as f:
        for action in actions:
            f.write(json.dumps(action) + "\n")
    if modified_ms is not None:
        # Without in-commit timestamps, the time of a commit is the time the store wrote its log file.
        os.utime(path, (modified_ms / 1000, modified_ms / 1000))


def schema_string(fields: list[dict]) -> str:
    return json.dumps({"type": "struct", "fields": fields})


LONG = {"name": "id", "type": "long", "nullable": False}
TEXT = {"name": "city", "type": "string", "nullable": True}
INT = {"name": "day", "type": "integer", "nullable": False}


def meta_action(fields: list[dict], partition_columns: list[str] = (), configuration: dict | None = None) -> dict:
    return {
        "metaData": {
            "id": "fixture",
            "format": {"provider": "parquet", "options": {}},
            "schemaString": schema_string(fields),
            "partitionColumns": list(partition_columns),
            "configuration": configuration or {},
            "createdTime": 0,
        }
    }


def add_action(table: str, name: str, table_obj: pa.Table, partition_values: dict | None = None, stats: dict | None = None, dv: dict | None = None) -> dict:
    pq.write_table(table_obj, os.path.join(table, name))
    add = {
        "path": name,
        "partitionValues": partition_values or {},
        "size": os.path.getsize(os.path.join(table, name)),
        "modificationTime": 0,
        "dataChange": True,
    }
    if stats is not None:
        add["stats"] = json.dumps(stats)
    if dv is not None:
        add["deletionVector"] = dv
    return {"add": add}


def new_table(folder: str, name: str = "t") -> str:
    table = os.path.join(folder, name)
    os.makedirs(table, exist_ok=True)
    return table


@pytest.fixture
def versions_table(tmp_path):
    """A table with two commits: version 0 has ids 1 and 2, version 1 adds id 3."""
    table = new_table(str(tmp_path))
    write_log(table, [
        {"protocol": {"minReaderVersion": 1, "minWriterVersion": 2}},
        meta_action([LONG, TEXT]),
        add_action(table, "part-0.parquet", pa.table({"id": [1, 2], "city": ["Oslo", "Lima"]}), stats={"numRecords": 2}),
    ], version=0, modified_ms=1_000)
    write_log(table, [
        add_action(table, "part-1.parquet", pa.table({"id": [3], "city": ["Rome"]}), stats={"numRecords": 1}),
    ], version=1, modified_ms=2_000)
    return table


@pytest.fixture
def deleted_table(tmp_path):
    """A table whose one file has a deletion vector that deletes its second row."""
    table = new_table(str(tmp_path))
    write_log(table, [
        {"protocol": {"minReaderVersion": 3, "minWriterVersion": 7, "readerFeatures": ["deletionVectors"], "writerFeatures": ["deletionVectors"]}},
        meta_action([LONG, TEXT]),
        add_action(table, "part-0.parquet", pa.table({"id": [1, 2, 3], "city": ["Oslo", "Lima", "Rome"]}),
                   stats={"numRecords": 3}, dv=inline_deletion_vector([1])),
    ])
    return table


@pytest.fixture
def partitioned_table(tmp_path):
    """A table partitioned by `day`, with statistics, so a filter on `day` can skip files."""
    table = new_table(str(tmp_path))
    write_log(table, [
        {"protocol": {"minReaderVersion": 1, "minWriterVersion": 2}},
        meta_action([LONG, TEXT, INT], partition_columns=["day"]),
        add_action(table, "part-0.parquet", pa.table({"id": [1, 2], "city": ["Oslo", "Lima"], "day": [1, 1]}),
                   partition_values={"day": "1"}, stats={"numRecords": 2, "minValues": {"id": 1}, "maxValues": {"id": 2}}),
        add_action(table, "part-1.parquet", pa.table({"id": [3, 4], "city": ["Rome", "Oslo"], "day": [2, 2]}),
                   partition_values={"day": "2"}, stats={"numRecords": 2, "minValues": {"id": 3}, "maxValues": {"id": 4}}),
    ])
    return table


@pytest.fixture
def mapped_table(tmp_path):
    """A table with column mapping: the file stores the column `id` under the physical name `id_col`."""
    table = new_table(str(tmp_path))
    id_field = {"name": "id", "type": "long", "nullable": False,
                "metadata": {"delta.columnMapping.id": 1, "delta.columnMapping.physicalName": "id_col"}}
    city_field = {"name": "city", "type": "string", "nullable": True,
                  "metadata": {"delta.columnMapping.id": 2, "delta.columnMapping.physicalName": "city"}}
    write_log(table, [
        {"protocol": {"minReaderVersion": 3, "minWriterVersion": 7, "readerFeatures": ["columnMapping"], "writerFeatures": ["columnMapping"]}},
        meta_action([id_field, city_field], configuration={"delta.columnMapping.mode": "name"}),
        add_action(table, "part-0.parquet", pa.table({"id_col": [1, 2], "city": ["Oslo", "Lima"]}), stats={"numRecords": 2}),
    ])
    return table


def test_read_delta_returns_the_rows_of_the_newest_version(versions_table):
    assert pm.read_delta(versions_table).to_pylist() == [
        {"id": 1, "city": "Oslo"},
        {"id": 2, "city": "Lima"},
        {"id": 3, "city": "Rome"},
    ]


def test_read_delta_of_an_older_version(versions_table):
    assert pm.read_delta(versions_table, version=0).to_pylist() == [{"id": 1, "city": "Oslo"}, {"id": 2, "city": "Lima"}]


def test_read_delta_at_a_time(versions_table):
    # Version 0 was written at 1000 ms and version 1 at 2000 ms after the epoch.
    assert pm.read_delta(versions_table, at="1970-01-01T00:00:01.500Z").to_pylist() == [
        {"id": 1, "city": "Oslo"},
        {"id": 2, "city": "Lima"},
    ]
    assert pm.read_delta(versions_table, at="1970-01-01T00:00:03Z").to_pylist() == [
        {"id": 1, "city": "Oslo"},
        {"id": 2, "city": "Lima"},
        {"id": 3, "city": "Rome"},
    ]


def test_scan_delta_is_lazy_and_filters(versions_table):
    frame = pm.scan_delta(versions_table).filter(pm.col("id") >= 2).select(pm.col("city"))
    assert isinstance(frame, pm.LazyFrame)
    assert frame.collect().to_pylist() == [{"city": "Lima"}, {"city": "Rome"}]


def test_scan_delta_of_an_older_version(versions_table):
    assert pm.scan_delta(versions_table, version=0).collect().to_pylist() == [
        {"id": 1, "city": "Oslo"},
        {"id": 2, "city": "Lima"},
    ]


def test_deletion_vectors_leave_the_deleted_rows_out(deleted_table):
    assert pm.read_delta(deleted_table).to_pylist() == [{"id": 1, "city": "Oslo"}, {"id": 3, "city": "Rome"}]


def test_a_filter_on_a_partition_column_returns_the_right_rows(partitioned_table):
    out = pm.sql("SELECT id, city FROM t WHERE day = 2 ORDER BY id", t=partitioned_table).to_arrow().to_pylist()
    assert out == [{"id": 3, "city": "Rome"}, {"id": 4, "city": "Oslo"}]
    frame = pm.scan_delta(partitioned_table).filter(pm.col("day") == 1).collect().to_pylist()
    assert sorted(frame, key=lambda r: r["id"]) == [{"id": 1, "city": "Oslo", "day": 1}, {"id": 2, "city": "Lima", "day": 1}]


def test_a_filter_the_statistics_skip_files_by(partitioned_table):
    out = pm.sql("SELECT id FROM t WHERE id < 3 ORDER BY id", t=partitioned_table).to_arrow().to_pylist()
    assert out == [{"id": 1}, {"id": 2}]


def test_column_mapping_reads_the_physical_names(mapped_table):
    assert pm.sql("SELECT id, city FROM t ORDER BY id", t=mapped_table).to_arrow().to_pylist() == [
        {"id": 1, "city": "Oslo"},
        {"id": 2, "city": "Lima"},
    ]


def test_sql_with_a_delta_path(versions_table):
    out = pm.sql("SELECT city FROM t WHERE id = 3", t=versions_table).to_arrow().to_pydict()
    assert out == {"city": ["Rome"]}


def test_sql_with_a_delta_table_object(versions_table):
    out = pm.sql("SELECT count(*) AS n FROM t", t=pm.DeltaTable(versions_table, version=0)).to_arrow().to_pydict()
    assert out == {"n": [2]}


def test_sql_finds_a_delta_table_in_a_local_variable(versions_table):
    events = pm.DeltaTable(versions_table)
    assert pm.sql("SELECT sum(id) AS total FROM events").to_arrow().to_pydict() == {"total": [6]}


def test_a_parquet_path_is_still_a_file(tmp_path):
    parquet = tmp_path / "sales.parquet"
    pq.write_table(pa.table({"qty": [2, 5]}), parquet)
    assert pm.sql("SELECT sum(qty) AS total FROM sales", sales=str(parquet)).to_arrow().to_pydict() == {"total": [7]}


def test_a_folder_without_a_log_is_not_a_delta_table(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(pm.SqlError, match="cannot read"):
        pm.sql("SELECT * FROM plain", plain=str(plain))


def test_a_delta_table_that_is_not_there_says_so(tmp_path):
    with pytest.raises(pm.SqlError, match="_delta_log"):
        pm.read_delta(str(tmp_path / "gone"))


def test_version_and_at_together_are_refused(versions_table):
    with pytest.raises(ValueError, match="either version or at"):
        pm.DeltaTable(versions_table, version=1, at="1970-01-01T00:00:00Z")
