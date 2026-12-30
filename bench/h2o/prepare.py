#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy==2.4.6", "pyarrow==27.0.0"]
# ///
"""Make the data of the H2O db-benchmark and the checks of its answers in bench/data/h2o."""

import argparse
import pathlib
from collections.abc import Callable

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as csv
import pyarrow.parquet as pq

ROOT = pathlib.Path(__file__).resolve().parents[1] / "data" / "h2o"
ROWS = {"0.5GB": 10**7, "5GB": 10**8, "50GB": 10**9}
GROUPS = {"1e2": 100, "1e1": 10, "2e0": 2}
CHUNK = 1 << 20
SEED = 108

Column = tuple[np.ndarray, np.ndarray | None]


def pretty(n: int) -> str:
    digits = str(n)
    return f"{digits[0]}e{len(digits) - 1}"


def sample_rows(rng: np.random.Generator, n: int, count: int) -> np.ndarray:
    mask = np.zeros(n, dtype=bool)
    mask[rng.choice(n, size=count, replace=False)] = True
    return mask


def null_ids(rng: np.random.Generator, values: np.ndarray, nas: int) -> np.ndarray | None:
    present = np.unique(values)
    count = int(len(present) * nas / 100)
    if count == 0:
        return None
    return np.isin(values, rng.choice(present, size=count, replace=False))


def null_values(rng: np.random.Generator, n: int, nas: int) -> np.ndarray | None:
    count = int(n * nas / 100)
    return sample_rows(rng, n, count) if count else None


def arrow(column: Column, start: int, stop: int) -> pa.Array:
    values, nulls = column
    return pa.array(values[start:stop], mask=None if nulls is None else nulls[start:stop])


def labels(column: Column, start: int, stop: int, width: int) -> pa.Array:
    text = pc.utf8_lpad(pc.cast(arrow(column, start, stop), pa.string()), width, padding="0")
    return pc.binary_join_element_wise("id", text, "")


def write(path: pathlib.Path, file_format: str, rows: int, batch: Callable[[int, int], pa.RecordBatch]) -> None:
    # A run that stops halfway must not leave files that look complete.
    unfinished = path.with_name(path.name + ".unfinished")
    first = batch(0, min(CHUNK, rows))
    if file_format == "csv":
        with unfinished.open("wb") as out:
            out.write((",".join(first.schema.names) + "\n").encode())
            options = csv.WriteOptions(include_header=False, quoting_style="none")
            with csv.CSVWriter(out, first.schema, write_options=options) as writer:
                writer.write_batch(first)
                for start in range(CHUNK, rows, CHUNK):
                    writer.write_batch(batch(start, min(start + CHUNK, rows)))
    else:
        with pq.ParquetWriter(unfinished, first.schema) as writer:
            writer.write_batch(first, row_group_size=CHUNK)
            for start in range(CHUNK, rows, CHUNK):
                writer.write_batch(batch(start, min(start + CHUNK, rows)), row_group_size=CHUNK)
    unfinished.replace(path)


def checks(table: pa.Table, keys: list[str], aggregates: list[tuple]) -> tuple[int, list[float]]:
    grouped = table.group_by(keys, use_threads=False).aggregate(aggregates).drop_columns(keys)
    return grouped.num_rows, [float(pc.sum(column).as_py() or 0) for column in grouped.columns]


def middle(keys: np.ndarray, values: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    order = np.lexsort((values, keys))
    keys, values = keys[order], values[order]
    starts = np.flatnonzero(np.r_[True, keys[1:] != keys[:-1]]) if len(keys) else np.zeros(0, dtype=np.int64)
    counts = np.diff(np.r_[starts, len(keys)])
    return values, starts, counts


def groupby_answers(c: dict[str, Column], groups: int) -> dict[int, tuple[int, int, list[float]]]:
    t = pa.table({name: arrow(column, 0, len(column[0])) for name, column in c.items()})
    stddev = pc.VarianceOptions(ddof=1)
    answers = {}
    answers[1] = (2, *checks(t, ["id1"], [("v1", "sum")]))
    answers[2] = (3, *checks(t, ["id1", "id2"], [("v1", "sum")]))
    answers[3] = (3, *checks(t, ["id3"], [("v1", "sum"), ("v3", "mean")]))
    answers[4] = (4, *checks(t, ["id4"], [("v1", "mean"), ("v2", "mean"), ("v3", "mean")]))
    answers[5] = (4, *checks(t, ["id6"], [("v1", "sum"), ("v2", "sum"), ("v3", "sum")]))

    rows, (deviations,) = checks(t, ["id4", "id5"], [("v3", "stddev", stddev)])
    known = valid(c["v3"])
    pair = code(c["id4"]) * (groups + 1) + code(c["id5"])
    values, starts, counts = middle(pair[known], c["v3"][0][known])
    medians = (values[starts + (counts - 1) // 2] + values[starts + counts // 2]) / 2
    answers[6] = (4, rows, [float(medians.sum()), deviations])

    grouped = t.group_by(["id3"], use_threads=False).aggregate([("v1", "max"), ("v2", "min")])
    ranges = pc.subtract(pc.cast(grouped["v1_max"], pa.int64()), pc.cast(grouped["v2_min"], pa.int64()))
    answers[7] = (2, grouped.num_rows, [float(pc.sum(ranges).as_py() or 0)])

    values, starts, counts = middle(code(c["id6"])[known], -c["v3"][0][known])
    second = starts[counts >= 2] + 1
    answers[8] = (2, int(np.minimum(counts, 2).sum()), [float(-(values[starts].sum() + values[second].sum()))])

    both = valid(c["v1"]) & valid(c["v2"])
    x = np.where(both, c["v1"][0], 0).astype(np.float64)
    y = np.where(both, c["v2"][0], 0).astype(np.float64)
    moments = pa.table({
        "id2": t["id2"], "id4": t["id4"], "n": both.astype(np.float64),
        "x": x, "y": y, "xx": x * x, "yy": y * y, "xy": x * y,
    })
    grouped = moments.group_by(["id2", "id4"], use_threads=False).aggregate(
        [(name, "sum") for name in ("n", "x", "y", "xx", "yy", "xy")]
    )
    n, sx, sy, sxx, syy, sxy = (grouped[f"{name}_sum"].to_numpy() for name in ("n", "x", "y", "xx", "yy", "xy"))
    spread = (n * sxx - sx * sx) * (n * syy - sy * sy)
    with np.errstate(divide="ignore", invalid="ignore"):
        r2 = np.where(spread > 0, (n * sxy - sx * sy) ** 2 / spread, 0.0)
    answers[9] = (3, grouped.num_rows, [float(r2.sum())])

    answers[10] = (8, *checks(t, ["id1", "id2", "id3", "id4", "id5", "id6"], [("v3", "sum"), ([], "count_all")]))
    return answers


def nulls(column: Column) -> np.ndarray:
    values, mask = column
    return np.zeros(len(values), dtype=bool) if mask is None else mask


def valid(column: Column) -> np.ndarray:
    return ~nulls(column)


def code(column: Column) -> np.ndarray:
    return np.where(nulls(column), 0, column[0]).astype(np.int64)


def groupby(folder: pathlib.Path, rows: int, groups: int, nas: int, ordered: bool, file_format: str) -> None:
    rng = np.random.default_rng(SEED)
    small = np.int8 if groups < 128 else np.int32
    c: dict[str, Column] = {}
    for name in ("id1", "id2"):
        c[name] = (rng.integers(1, groups + 1, rows, dtype=small), None)
    c["id3"] = (rng.integers(1, rows // groups + 1, rows, dtype=np.int32), None)
    for name in ("id4", "id5"):
        c[name] = (rng.integers(1, groups + 1, rows, dtype=small), None)
    c["id6"] = (rng.integers(1, rows // groups + 1, rows, dtype=np.int32), None)
    c["v1"] = (rng.integers(1, 6, rows, dtype=np.int8), None)
    c["v2"] = (rng.integers(1, 16, rows, dtype=np.int8), None)
    c["v3"] = (np.round(rng.uniform(0, 100, rows), 6), None)
    if nas:
        for name in ("id1", "id2", "id3", "id4", "id5", "id6"):
            c[name] = (c[name][0], null_ids(rng, c[name][0], nas))
        for name in ("v1", "v2", "v3"):
            c[name] = (c[name][0], null_values(rng, rows, nas))
    if ordered:
        # Nulls sort first, as in the generator's keyed sort.
        keys = [code(c[f"id{i}"]) for i in range(6, 0, -1)]
        order = np.lexsort(keys)
        c = {name: (v[order], None if m is None else m[order]) for name, (v, m) in c.items()}

    def batch(start: int, stop: int) -> pa.RecordBatch:
        arrays = [labels(c["id1"], start, stop, 3), labels(c["id2"], start, stop, 3), labels(c["id3"], start, stop, 10)]
        arrays += [pc.cast(arrow(c[name], start, stop), pa.int32()) for name in ("id4", "id5", "id6", "v1", "v2")]
        arrays.append(arrow(c["v3"], start, stop))
        return pa.RecordBatch.from_arrays(arrays, names=list(c))

    write(folder / f"x.{file_format}", file_format, rows, batch)
    save(folder, groupby_answers(c, groups))


def split(rng: np.random.Generator, n: int) -> dict[str, np.ndarray]:
    key = rng.permutation(n * 11 // 10).astype(np.int32) + 1
    common = n * 9 // 10
    return {"x": key[:common], "l": key[common:n], "r": key[n:]}


def sample_all(rng: np.random.Generator, keys: list[np.ndarray], size: int) -> np.ndarray:
    pool = np.concatenate(keys)
    return rng.permutation(np.concatenate([pool, rng.choice(pool, size=max(size - len(pool), 0))]))


def join_table(columns: dict[str, Column], strings: list[str], value: str) -> Callable[[int, int], pa.RecordBatch]:
    def batch(start: int, stop: int) -> pa.RecordBatch:
        names, arrays = [], []
        for name in columns:
            if name == value:
                continue
            names.append(name)
            arrays.append(arrow(columns[name], start, stop))
        for source, name in zip(("id1", "id2", "id3"), strings, strict=False):
            names.append(name)
            arrays.append(pc.binary_join_element_wise("id", pc.cast(arrow(columns[source], start, stop), pa.string()), ""))
        names.append(value)
        arrays.append(arrow(columns[value], start, stop))
        return pa.RecordBatch.from_arrays(arrays, names=names)

    return batch


def join_answer(left: dict[str, Column], key: str, right: dict[str, Column], outer: bool, width: int) -> tuple[int, int, list[float]]:
    order = np.argsort(right[key][0])
    keys, v2 = right[key][0][order], right["v2"][0][order]
    at = np.minimum(np.searchsorted(keys, left[key][0]), len(keys) - 1)
    matched = (keys[at] == left[key][0]) & valid(left[key])
    kept = valid(left["v1"]) & (True if outer else matched)
    rows = len(matched) if outer else int(matched.sum())
    return width, rows, [float(left["v1"][0][kept].sum()), float(v2[at[matched]].sum())]


def join(folder: pathlib.Path, rows: int, nas: int, ordered: bool, file_format: str) -> None:
    rng = np.random.default_rng(SEED)
    key1, key2, key3 = split(rng, rows // 10**6), split(rng, rows // 10**3), split(rng, rows)

    x: dict[str, Column] = {
        "id1": (sample_all(rng, [key1["x"], key1["l"]], rows), None),
        "id2": (sample_all(rng, [key2["x"], key2["l"]], rows), None),
        "id3": (sample_all(rng, [key3["x"], key3["l"]], rows), None),
    }
    if ordered:
        order = np.lexsort((x["id3"][0], x["id2"][0], x["id1"][0]))
        x = {name: (v[order], None) for name, (v, _) in x.items()}
    x["v1"] = (np.round(rng.uniform(0, 100, rows), 6), None)
    if nas:
        for name in ("id1", "id2", "id3"):
            x[name] = (x[name][0], null_ids(rng, x[name][0], nas))
        x["v1"] = (x["v1"][0], null_values(rng, rows, nas))
    write(folder / f"x.{file_format}", file_format, rows, join_table(x, ["id4", "id5", "id6"], "v1"))

    tables = {}
    for name, size, used in (("small", rows // 10**6, 1), ("medium", rows // 10**3, 2), ("big", rows, 3)):
        sources = (key1, key2, key3)[:used]
        y: dict[str, Column] = {
            f"id{i + 1}": (sample_all(rng, [k["x"], k["r"]], size), None) for i, k in enumerate(sources)
        }
        if ordered:
            order = np.argsort(y[f"id{used}"][0], kind="stable")
            y = {n: (v[order], None) for n, (v, _) in y.items()}
        y["v2"] = (np.round(rng.uniform(0, 100, size), 6), None)
        write(folder / f"{name}.{file_format}", file_format, size, join_table(y, ["id4", "id5", "id6"][:used], "v2"))
        tables[name] = y

    save(folder, {
        1: join_answer(x, "id1", tables["small"], False, 9),
        2: join_answer(x, "id2", tables["medium"], False, 11),
        3: join_answer(x, "id2", tables["medium"], True, 11),
        4: join_answer(x, "id2", tables["medium"], False, 11),
        5: join_answer(x, "id3", tables["big"], False, 13),
    })


def save(folder: pathlib.Path, answers: dict[int, tuple[int, int, list[float]]]) -> None:
    lines = [f"{q}|{rows}|{columns}|" + "|".join(repr(float(v)) for v in values) for q, (columns, rows, values) in answers.items()]
    (folder / "answers.txt").write_text("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", choices=list(ROWS), default="0.5GB", help="size of the group-by CSV file")
    parser.add_argument("--task", choices=["groupby", "join", "all"], default="all")
    parser.add_argument("--groups", choices=list(GROUPS), default="1e2", help="K, the number of groups of id1, id2, id4 and id5")
    parser.add_argument("--nas", type=int, choices=[0, 5], default=0, help="percent of missing values")
    parser.add_argument("--sorted", action="store_true", help="sort the rows by their id columns")
    parser.add_argument("--format", choices=["csv", "parquet"], default="csv")
    arguments = parser.parse_args()
    rows, ordered = ROWS[arguments.size], int(arguments.sorted)
    jobs = []
    if arguments.task in ("groupby", "all"):
        jobs.append((f"G1_{pretty(rows)}_{arguments.groups}_{arguments.nas}_{ordered}", "groupby"))
    if arguments.task in ("join", "all"):
        jobs.append((f"J1_{pretty(rows)}_NA_{arguments.nas}_{ordered}", "join"))
    for name, task in jobs:
        folder = ROOT / name
        tables = ["x"] if task == "groupby" else ["x", "small", "medium", "big"]
        if (folder / "answers.txt").exists() and all((folder / f"{t}.{arguments.format}").exists() for t in tables):
            print(f"{folder} already has the {arguments.format} files")
            continue
        folder.mkdir(parents=True, exist_ok=True)
        print(f"Making {name} ({rows} rows) as {arguments.format}", flush=True)
        if task == "groupby":
            groupby(folder, rows, GROUPS[arguments.groups], arguments.nas, arguments.sorted, arguments.format)
        else:
            join(folder, rows, arguments.nas, arguments.sorted, arguments.format)
        print(f"Ready: {folder}")


if __name__ == "__main__":
    main()
