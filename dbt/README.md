# dbt-plasma

A [dbt-core](https://docs.getdbt.com/guides/adapter-creation) adapter for
[Plasma](../README.md) (issue [#166](https://github.com/frivol-io/plasma/issues/166)),
skeleton scope: the relation + credentials + connection protocol over Plasma's Python API
(`pm.sql` / `LazyFrame`), with macros for the `table`, `view` and `incremental` (append)
materializations on **local Parquet/CSV files**.

dbt-core is **not vendored**: it is a dev/CI dependency only (the `dev` group in
`pyproject.toml`, installed ad hoc with `uv run --with`). The Plasma engine
(`blood-plasma`, `import plasma`) comes from this repository's `python/` package.

## How it maps dbt onto Plasma

| dbt concept | Plasma adapter |
|---|---|
| profile `type` | `plasma` (entry point `dbt.adapters` → `dbt.adapters.plasma:Plugin`) |
| `database` | accepted (dbt requires it), not part of the file layout |
| `schema` | a subdirectory of the data directory: `<path>/<schema>/` |
| table relation | one file: `<path>/<schema>/<identifier>.parquet` (or `.csv` with `format: csv`) |
| view relation | a sidecar SQL file: `<path>/<schema>/<identifier>.view.sql` |
| running a model's SQL | `pm.sql(sql, **{name: file})` — relation names in the compiled SQL are bound to their files (views to the result of their stored SQL) |
| writing a result | `pm.write_parquet` / `pm.write_csv` (LazyFrame sinks) |
| append (incremental) | `SELECT * FROM existing UNION ALL SELECT * FROM new`, then rewrite the file |

In generated SQL a relation renders as its quoted identifier only (`"orders"`), because
`pm.sql` binds plain names to tables, not `schema.identifier` paths — so identifiers must
be unique across schemas for now. Quoting keeps the case; Plasma lowercases unquoted names.

## Profile

```yaml
# profiles.yml
my_project:
  target: dev
  outputs:
    dev:
      type: plasma
      database: plasma        # required by dbt; not used in the file layout
      schema: main            # -> <path>/main/
      path: plasma_data       # the data directory, created if missing
      format: parquet         # parquet (default) or csv
```

## Materializations

- `table` — runs the model SQL and writes the rows to the relation's file (dropping an
  existing relation first).
- `view` — stores the model SQL in the `<identifier>.view.sql` sidecar; referencing the
  view runs the stored SQL and binds the result as a table.
- `incremental` — only `incremental_strategy: append` is supported: new rows are
  `UNION ALL`-ed onto the existing file (full refresh / first run builds a fresh table).

The macros live in `dbt/include/plasma/macros/materializations/` and call the adapter's
`@available` methods (`create_table_as`, `create_view_as`, `append_to_relation`) instead of
DDL, because Plasma's Python API runs queries (`pm.sql`) and writes results (LazyFrame
sinks) rather than executing `CREATE TABLE AS` in a session.

## Layout

```text
dbt/
├── pyproject.toml                  # the dbt-plasma distribution + dev group (dbt-core, pytest)
├── dbt/
│   ├── adapters/plasma/
│   │   ├── __init__.py             # lazy Plugin export (importable without dbt-core)
│   │   ├── _sql.py                 # pure SQL/path helpers; no dbt-core, no plasma
│   │   ├── relation.py             # PlasmaRelation: a file under the data dir
│   │   ├── connections.py          # PlasmaCredentials, PlasmaConnection(Manager)
│   │   └── impl.py                 # PlasmaAdapter (SQLAdapter)
│   └── include/plasma/             # dbt project: dbt_project.yml + macros/
└── tests/
    ├── test_sql_generation.py      # no dbt-core needed
    └── test_adapter.py             # skipped without dbt-core; runs the real engine
```

## Verified end to end

With dbt-core installed ad hoc and the repo's `dbt/` directory on `PYTHONPATH`, a scratch
project (models with `table`, `view`, `incremental` + `incremental_strategy: append`, and
`{{ ref(...) }}` across them) runs green:

```sh
PYTHONPATH="$PWD/dbt" uv run --no-sync --with "dbt-core>=1.10,<2" \
  dbt run --project-dir <project> --profiles-dir <project>
# PASS: table -> parquet file, view -> .view.sql sidecar, incremental re-run appends
# (verified with `dbt run` twice and `dbt run --full-refresh`).
```

One subtlety this surfaced: the include project's `dbt_project.yml` must be named
`dbt_plasma` (the plugin's `project_name` is `dbt_<include dir name>`), or dbt files the
adapter's macros as "imported" and runs the `default` materializations instead.

## Tests

From the repository root, with the repo's venv (which has `blood-plasma`, `pytest`,
`pyarrow`, `pandas`):

```sh
# with dbt-core installed ad hoc (dev/CI dependency, not vendored):
uv run --no-sync --with "dbt-core>=1.10,<2" pytest dbt/tests -q

# plain targeted run (SQL-generation tests pass even without dbt-core; the adapter
# tests skip):
uv run --no-sync pytest dbt/tests -q
```

CI runs the same command through the `pytest-dbt` hook in
`.pre-commit-config.yaml` (pre-push stage, triggered by changes under `dbt/`).

## Status and next steps (the epic)

This is the skeleton of the epic in [#166](https://github.com/frivol-io/plasma/issues/166):
the adapter will move to `frivol-io/dbt-plasma` and grow MERGE-based incremental on Delta
Lake/Iceberg, ephemeral relations, seeds, snapshots, Python models and dbt's adapter test
suites. Not in scope here: transactions (Plasma runs single statements, so `begin`/`commit`
are no-ops), cancellation, and relations spanning several schemas under one identifier.
