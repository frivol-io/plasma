# Memory

Plasma can query files that are larger than memory. It reads them in pieces, and writes temporary files to
disk when a query needs more memory than its limit.

## Set a limit

Set `PLASMA_MEMORY_LIMIT` before you start Python:

```sh
export PLASMA_MEMORY_LIMIT=8GB
```

The value is a whole number of bytes, or a number with a unit: `B`, `KB`, `MB`, `GB` or `TB`. A unit counts in powers of 1024, so
`GB` and `GiB` mean the same. Any other value gives an error when a query starts.

| System | Limit if you don't set one |
|---|---|
| Linux | 80% of the memory, or of the memory of the container (cgroup) if that is less |
| macOS | none |

The limit is for the rows a query keeps, not for the whole Python process.

## What happens at the limit

Plasma writes rows to temporary files and reads them back in parts. The answer stays the same, but the
query takes longer. This works for:

- `GROUP BY`
- `ORDER BY`, also with a large `LIMIT`
- joins
- window functions
- `UNION ALL`
- the rows of a large result

`CREATE TABLE AS`, `INSERT INTO ... SELECT` and `COPY` write their rows as they are made, so the new table can be larger
than the limit.

To keep a large result out of Python's memory as well, read it with
[`to_reader()`](sql-from-python.md#results).

After a sort that used temporary files, rows with equal sort keys can come in any order.

## Temporary files

They go to the system's temporary folder. Set `TMPDIR` to use another one. Plasma removes them when the
query ends, also after an error.

## When a query still needs too much

Some queries cannot be split into parts that fit:

- a join in which very many rows have the same key
- a window function with a partition that is larger than the limit. Without `PARTITION BY`, all rows are
  one partition
- a sort with a limit of only a few MiB
- a query that reads a Parquet file without a sort or `GROUP BY`, if one row group of the file is larger than the
  limit. Plasma writes up to 1,048,576 rows in a row group

They stop with an error that says how much was needed:

```text
the query needs more memory than its limit of 8192 MiB: it holds
8190 MiB and needs 64 MiB more. Raise memory_limit or
PLASMA_MEMORY_LIMIT
```

Raise the limit, or make the parts smaller, for example with a `PARTITION BY` that has more groups.

## Good to know

- A join needs about 150 bytes for each row in its hash table, besides the keys.
- With a small limit, Plasma reads files with fewer cores at once, so a query is slower.
- The rounds of a [recursive query](../sql/common-table-expressions.md#recursive-queries) may use 1 GiB on
  top of the default limit. If you set a limit, they count towards it.

[Memory and spilling](../internals/memory.md) explains how this works inside.
