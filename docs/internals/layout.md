# Code layout

Plasma's Blood code lives in `pkg/`, one package per folder, grouped by layer. The groups follow the
path a query takes through the engine.

**`pkg/core/`**: building blocks every layer uses

| Folder | Package | What it holds |
|---|---|---|
| `columnar/` | `plasma.columnar` | Arrow-compatible arrays, bitmaps, string views, nested types, Arrow C Data / C Stream Interface |
| `types/` | `plasma.types` | logical types with SQL semantics (coercion, nullability, decimals) |
| `kernels/` | `plasma.kernels` | vectorized compute: arithmetic, comparison, cast, hash, filter, take |
| `memory/` | `plasma.memory` | memory manager, budgets, reservations, spill files |

**`pkg/frontend/`**: ways to describe a query

| Folder | Package | What it holds |
|---|---|---|
| `sql/` | `plasma.sql` | lexer, parser, lowering of SQL to the logical plan |
| `dataframe/` | `plasma.dataframe` | expression API core used by the Python package |

**`pkg/planner/`**: what to compute

| Folder | Package | What it holds |
|---|---|---|
| `plan/` | `plasma.plan` | logical plan, expressions, binder (names and types), plan JSON |
| `substrait/` | `plasma.substrait` | Substrait protobuf import/export of logical plans |
| `optimizer/` | `plasma.optimizer` | rewrites: pushdowns, folding, decorrelation, join order |

**`pkg/exec/`**: how to compute it

| Folder | Package | What it holds |
|---|---|---|
| `operators/` | `plasma.exec.operators` | physical planner, pipelines, operators, metrics |
| `scheduler/` | `plasma.exec.scheduler` | morsel-driven worker threads, 1 to N cores |
| `explain/` | `plasma.exec.explain` | EXPLAIN and EXPLAIN ANALYZE, text and JSON |

**`pkg/formats/`**: reading and writing data

| Folder | Package | What it holds |
|---|---|---|
| `csv/` | `plasma.formats.csv` | CSV files |
| `json/` | `plasma.formats.json` | JSON and NDJSON files |
| `parquet/` | `plasma.formats.parquet` | Parquet files |
| `delta/` | `plasma.formats.delta` | Delta Lake tables (Parquet checkpoints, JSON log) |
| `remote/` | `plasma.formats.remote` | Parquet files in object storage, read with range requests |
| `iceberg/` | `plasma.formats.iceberg` | Apache Iceberg tables (Parquet data, Avro manifests, REST/Glue/Hive/Unity catalogs) |

**`pkg/bindings/`**: how other languages reach the engine

| Folder | Package | What it holds |
|---|---|---|
| `capi/` | `plasma.capi` | stable C API: libplasma and plasma.h |
| `adbc/` | `plasma.adbc` | ADBC driver: libplasma_adbc and AdbcDriverInit, over the C API |

**`pkg/libs/`**: generic Blood libraries, no Plasma dependencies

| Folder | Package | What it holds |
|---|---|---|
| `thrift/` | `thrift` | Thrift compact protocol, RPC message framing and the `Transport` service (Parquet metadata, Hive Metastore) |
| `avro/` | `avro` | Avro container files (Iceberg manifests) |
| `golden/` | `golden` | compares test output with the files in tests/golden/ |
| `protobuf/` | `protobuf` | minimal protobuf wire format (varint, tags, length-delimited) |
| `objstore/` | `objstore` | local, S3, GCS, Azure and HTTP storage |
| `awslc/` | `awslc` | aws-lc TLS `Transport` for `objstore` remote backends (FFI via `tls.awslc`) |
```text
pkg/
├── core/            building blocks every layer uses
│   ├── columnar/    plasma.columnar      Arrow-compatible arrays, bitmaps, string views, nested types,
│   │                                     Arrow C Data / C Stream Interface
│   ├── types/       plasma.types         logical types with SQL semantics (coercion, nullability, decimals)
│   ├── kernels/     plasma.kernels       vectorized compute: arithmetic, comparison, cast, hash, filter, take
│   └── memory/      plasma.memory        memory manager, budgets, reservations, spill files
├── frontend/        ways to describe a query
│   ├── sql/         plasma.sql           lexer, parser, lowering of SQL to the logical plan
│   └── dataframe/   plasma.dataframe     expression API core used by the Python package
├── planner/         what to compute
│   ├── plan/        plasma.plan          logical plan, expressions, binder, plan JSON
│   ├── substrait/   plasma.substrait     Substrait protobuf import/export of logical plans
│   └── optimizer/   plasma.optimizer     rewrites: pushdowns, folding, decorrelation, join order
├── exec/            how to compute it
│   ├── operators/   plasma.exec.operators  physical planner, pipelines, operators, metrics
│   ├── scheduler/   plasma.exec.scheduler  morsel-driven worker threads, 1 to N cores
│   └── explain/     plasma.exec.explain    EXPLAIN and EXPLAIN ANALYZE, text and JSON
├── formats/         reading and writing data
│   ├── csv/         plasma.formats.csv
│   ├── json/        plasma.formats.json
│   ├── parquet/     plasma.formats.parquet
│   ├── delta/       plasma.formats.delta     Delta Lake tables (Parquet checkpoints, JSON log)
│   ├── remote/      plasma.formats.remote    Parquet files in object storage, read with range requests
│   └── iceberg/     plasma.formats.iceberg   Apache Iceberg tables (Parquet data, Avro manifests, catalogs)
├── bindings/        how other languages reach the engine
│   ├── capi/        plasma.capi          stable C API: libplasma and plasma.h
│   └── adbc/        plasma.adbc          ADBC driver: libplasma_adbc and AdbcDriverInit, over the C API
└── libs/            generic Blood libraries, no Plasma dependencies
    ├── thrift/      thrift               Thrift compact protocol, RPC framing, Transport
    ├── avro/        avro                 Avro container files (Iceberg manifests)
    ├── golden/      golden               compares test output with the files in tests/golden/
    ├── protobuf/    protobuf             minimal protobuf wire format (Substrait plans)
    ├── objstore/    objstore             local, S3, GCS, Azure and HTTP storage
    └── awslc/      awslc               aws-lc TLS Transport for objstore (FFI via tls.awslc)
```

Every package has an `AGENTS.md` with its scope and tracking epic, and its unit tests sit next to
the code.

## Dependency rules

Dependencies point down this list, never up:

| Layer | May depend on |
|---|---|
| `libs/` | Blood's standard library and first-party packages only. **Never** a `plasma.*` package |
| `core/` | other `core/` packages |
| `planner/` | `core/` |
| `frontend/` | `planner/`, `core/` |
| `formats/` | `core/`, `libs/`, and other `formats/` (Delta and Iceberg build on Parquet and JSON) |
| `exec/` | `core/`, `planner/`, `formats/` |
| `bindings/` | anything |

Tests may use packages from any layer through `test_deps`. For example, the tests of `plasma.exec.explain`
start from SQL text.

Keeping `libs/` free of Plasma code means each library can move to its own `frivol-io/blood-*`
repository without changes (see [the design notes](design.md#generic-blood-libraries)).

## Outside `pkg/`

| Path | What lives there |
|---|---|
| `python/` | the `blood-plasma` Python package, its `ctypes` binding to `libplasma` and tests |
| `tests/` | sqllogictest files, golden files and test data. `tests/delta` and `tests/s3` are Blood packages that may use any layer; nothing depends on them |
| `bench/` | benchmark harness. `bench/tpch`, `bench/scaling`, `bench/clickbench`, `bench/h2o`, `bench/outofcore` and `bench/realworld` are Blood packages that may use any layer, and `bench/compare` runs the same suites on other engines from Python; nothing depends on them |
| `docs/` | this documentation |
| `skills/plasma/` | Agent Skill for Plasma users |
