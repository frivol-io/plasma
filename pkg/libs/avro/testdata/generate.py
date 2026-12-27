# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "fastavro==1.14.0",
#   "cramjam==2.15.1",
#   "backports.zstd; python_version < '3.14'",
#   "pyarrow",
#   "pyiceberg[pyiceberg-core,sql-sqlite]==0.12.0",
# ]
# ///
import datetime
import shutil
from pathlib import Path

import fastavro
import pyarrow as pa
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform, IdentityTransform
from pyiceberg.types import LongType, NestedField, StringType, TimestampType

OUT = Path(__file__).parent
WAREHOUSE = Path("/tmp/warehouse")

ROW = {
    "type": "record",
    "name": "Row",
    "namespace": "test",
    "fields": [
        {"name": "id", "type": "long"},
        {"name": "name", "type": ["null", "string"]},
        {"name": "tags", "type": {"type": "array", "items": "string"}},
    ],
}


def codecs():
    rows = [
        {"id": i, "name": None if i % 3 == 0 else f"row {i}", "tags": ["tag"] * (i % 4)}
        for i in range(100)
    ]
    for codec in ("null", "deflate", "snappy", "zstandard"):
        with open(OUT / f"{codec}.avro", "wb") as f:
            fastavro.writer(f, ROW, rows, codec=codec, sync_interval=1000)


def iceberg():
    shutil.rmtree(WAREHOUSE, ignore_errors=True)
    catalog = InMemoryCatalog("demo", warehouse=f"file://{WAREHOUSE}")
    catalog.create_namespace("demo")
    schema = Schema(
        NestedField(1, "id", LongType()),
        NestedField(2, "region", StringType()),
        NestedField(3, "at", TimestampType()),
    )
    spec = PartitionSpec(
        PartitionField(2, 1000, IdentityTransform(), "region"),
        PartitionField(3, 1001, DayTransform(), "at_day"),
    )
    table = catalog.create_table("demo.events", schema, partition_spec=spec)
    days = [datetime.datetime(2024, 1, 2), datetime.datetime(2024, 1, 3), None]
    rows = pa.table(
        {
            "id": [1, 2, None],
            "region": ["eu", "us", None],
            "at": pa.array(days, pa.timestamp("us")),
        }
    )
    table.append(rows)
    shutil.copy(table.inspect.manifests()["path"][0].as_py().removeprefix("file://"), OUT / "manifest.avro")
    table.append(rows.slice(0, 1))
    manifest_list = table.current_snapshot().manifest_list
    shutil.copy(manifest_list.removeprefix("file://"), OUT / "manifest-list.avro")


codecs()
iceberg()
