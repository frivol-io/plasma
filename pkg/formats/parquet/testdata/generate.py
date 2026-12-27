# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow==27.0.0"]
# ///
import decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

OUT = Path(__file__).parent
ROWS = 300


def column(value, data_type, nullable):
    values = [None if nullable and i % 3 == 0 else value(i) for i in range(ROWS)]
    return pa.field("", data_type, nullable), pa.array(values, data_type)


COLUMNS = {
    "i64": column(lambda i: (i * 7919) % 1000 * 10_000_000_000 - i, pa.int64(), True),
    "i32": column(lambda i: (i * 37) % 101 - 50, pa.int32(), False),
    "u16": column(lambda i: 65_535 - i, pa.uint16(), False),
    "f64": column(lambda i: i / 8, pa.float64(), True),
    "f32": column(lambda i: i / -4, pa.float32(), False),
    "text": column(lambda i: f"row {i % 40}" * (i % 4), pa.string(), True),
    "fixed": column(lambda i: bytes([i % 5, 0, i % 7]), pa.binary(3), False),
    "flag": column(lambda i: i % 5 < 2, pa.bool_(), True),
    "money": column(
        lambda i: decimal.Decimal(i * 1000 - 150_000) / 100, pa.decimal128(20, 2), False
    ),
}

ENCODINGS = {
    "i64": "DELTA_BINARY_PACKED",
    "i32": "DELTA_BINARY_PACKED",
    "u16": "BYTE_STREAM_SPLIT",
    "f64": "BYTE_STREAM_SPLIT",
    "f32": "BYTE_STREAM_SPLIT",
    "text": "DELTA_BYTE_ARRAY",
    "fixed": "DELTA_BYTE_ARRAY",
    "flag": "RLE",
    "money": "BYTE_STREAM_SPLIT",
}

table = pa.table(
    [array for _, array in COLUMNS.values()],
    schema=pa.schema([field.with_name(name) for name, (field, _) in COLUMNS.items()]),
)


def write(name, **options):
    pq.write_table(
        table,
        OUT / f"{name}.parquet",
        row_group_size=170,
        data_page_size=300,
        write_batch_size=50,
        write_page_checksum=True,
        store_schema=False,
        **options,
    )


write(
    "encodings_v1",
    compression="none",
    data_page_version="1.0",
    use_dictionary=False,
    column_encoding=ENCODINGS,
)
write(
    "encodings_v2",
    compression="zstd",
    data_page_version="2.0",
    use_dictionary=False,
    column_encoding=ENCODINGS | {"text": "DELTA_LENGTH_BYTE_ARRAY"},
)
write("dictionary_snappy", compression="snappy", data_page_version="2.0")
write("dictionary_gzip", compression="gzip", data_page_version="1.0")
write("dictionary_lz4", compression="lz4", data_page_version="1.0")
write("dictionary_brotli", compression="brotli", data_page_version="1.0")
