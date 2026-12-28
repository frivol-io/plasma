#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow==27.0.0"]
# ///
"""Read the reader tables of Delta Acceptance Testing (DAT) and compare them with their expected rows."""

import argparse
import decimal
import hashlib
import io
import json
import pathlib
import shutil
import struct
import subprocess
import sys
import tarfile
import urllib.request

import pyarrow as pa
import pyarrow.parquet as pq

VERSION = "0.0.3"
URL = f"https://github.com/delta-incubator/dat/releases/download/v{VERSION}/deltalake-dat-v{VERSION}.tar.gz"
SHA256 = "19c045bc6f4e8531d1985d0f7bb156d788e65078b435d613c8e4a9c753b4a982"
WIDE = decimal.Context(prec=80)
ROOT = pathlib.Path(__file__).resolve().parents[2]

# Tables that Plasma has to refuse, with a part of the error.
REFUSED = {
    "column_mapping": "column mapping by name",
    "deletion_vectors": "has a deletion vector",
    "iceberg_compat_v1": "column mapping by name",
}


def download(folder: pathlib.Path) -> None:
    if folder.exists():
        return
    with urllib.request.urlopen(URL, timeout=60) as response:
        data = response.read()
    found = hashlib.sha256(data).hexdigest()
    if found != SHA256:
        sys.exit(f"{URL} has the SHA-256 {found}, expected {SHA256}")
    # A run that stops halfway must not leave a folder that looks complete.
    parts = folder.with_name(folder.name + ".unfinished")
    shutil.rmtree(parts, ignore_errors=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(parts, filter="data")
    parts.rename(folder)


def cell(value: pa.Scalar) -> object:
    """The JSON form of a value in which the Plasma program prints it."""
    kind = value.type
    if not value.is_valid:
        return None
    if pa.types.is_struct(kind):
        return [cell(value[i]) for i in range(kind.num_fields)]
    if pa.types.is_map(kind):
        entries = value.values
        return [[cell(entries.field(0)[i]), cell(entries.field(1)[i])] for i in range(len(entries))]
    if pa.types.is_list(kind):
        return [cell(item) for item in value.values]
    if pa.types.is_float32(kind):
        return struct.unpack("<I", struct.pack("<f", value.as_py()))[0]
    if pa.types.is_float64(kind):
        return struct.unpack("<Q", struct.pack("<d", value.as_py()))[0]
    if pa.types.is_decimal(kind):
        unscaled = int(value.as_py().scaleb(kind.scale, context=WIDE))
        return [unscaled >> 64, unscaled & (2**64 - 1)]
    if pa.types.is_timestamp(kind):
        return value.cast(pa.timestamp("us", kind.tz), safe=False).value
    if pa.types.is_date32(kind):
        return value.value
    if pa.types.is_binary(kind):
        return value.as_py().hex()
    return value.as_py()


def read_expected(folder: pathlib.Path, columns: list[str]) -> list[str]:
    rows = []
    for file in sorted(folder.glob("*.parquet")):
        table = pq.ParquetFile(file).read()
        if sorted(table.column_names) != sorted(columns):
            sys.exit(f"{file} has the columns {table.column_names}, Plasma gave {columns}")
        rows += [json.dumps([cell(table[c][i]) for c in columns]) for i in range(table.num_rows)]
    return sorted(rows)


def compare(program: pathlib.Path, table: pathlib.Path) -> str | None:
    """What is wrong with the way Plasma reads this table, if anything."""
    run = subprocess.run([program, table / "delta"], capture_output=True, text=True, timeout=120)
    if table.name in REFUSED:
        if run.returncode == 1 and REFUSED[table.name] in run.stderr:
            return None
        return f"expected an error with `{REFUSED[table.name]}`, got exit code {run.returncode}: {run.stderr.strip()}"
    if run.returncode != 0:
        return f"exit code {run.returncode}: {run.stderr.strip()}"
    lines = [json.loads(line) for line in run.stdout.splitlines()]
    head, rows = lines[0], sorted(json.dumps(line) for line in lines[1:])
    wanted = json.loads((table / "expected/latest/table_version_metadata.json").read_text())
    for name, want in [("version", "version"), ("reader", "min_reader_version"), ("writer", "min_writer_version"), ("properties", "properties")]:
        if head[name] != wanted[want]:
            return f"{name} is {head[name]}, expected {wanted[want]}"
    expected = read_expected(table / "expected/latest/table_content", head["columns"])
    if rows != expected:
        return f"the rows differ\n  Plasma:   {rows[:5]}\n  expected: {expected[:5]}"
    if head["rows"] not in (None, len(expected)):
        return f"the statistics count {head['rows']} rows, expected {len(expected)}"
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    folder = ROOT / "tests/data/dat" / f"v{VERSION}"
    folder.parent.mkdir(parents=True, exist_ok=True)
    download(folder)
    program = ROOT / "build/delta-rows"
    program.parent.mkdir(exist_ok=True)
    subprocess.run(["blood", "build", "plasma.tests.delta.main", "-o", program], cwd=ROOT, check=True)
    tables = sorted(info.parent for info in folder.glob("out/reader_tests/generated/*/test_case_info.json"))
    if not tables:
        sys.exit(f"{folder} has no tables; remove it and run this script again")
    wrong = 0
    for table in tables:
        problem = compare(program, table)
        result = "refused" if table.name in REFUSED else "ok"
        print(f"{table.name}: {result if problem is None else 'WRONG: ' + problem}")
        wrong += problem is not None
    if wrong:
        sys.exit(f"{wrong} of {len(tables)} tables are wrong")


if __name__ == "__main__":
    main()
