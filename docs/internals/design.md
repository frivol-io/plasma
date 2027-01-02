# Design

The design choices behind Plasma and the reasons for them. When you change one of these, update
this page in the same pull request.

(design-language)=
## Written in Blood

Plasma is written in [Blood](https://github.com/anomalyco/blood): compile-time ownership without a
garbage collector, an LLVM backend (`-O3`, LTO, PGO), `std.simd`, thread pools with work stealing,
io_uring/kqueue, mmap, built-in test, bench and profile tools, and C-ABI shared libraries.

Blood is pre-alpha: no backward compatibility before 1.0, no outside pull requests, unaudited TLS
and crypto, and no coverage tool yet. The compiler version is pinned in `workspace.blood`, upgraded
only in dedicated pull requests, and compiler bugs are reported upstream with a minimal reproduction.

(design-columnar)=
## Arrow-compatible columnar core

`pkg/core/columnar` follows the Arrow memory layout byte for byte, including string views, nested types,
`Map` and `Decimal256`, so data moves to and from pyarrow, pandas and other Arrow-based tools without
copying. Plasma owns this layer and its Parquet reader and writer because Blood's first-party
`arrow` and `parquet` packages lack parts of the specification and cannot take outside changes.
Operators may use internal encodings (dictionary, constant, run-end), but everything crossing the
C API is Arrow C Data Interface. Blood's codecs (zstd, gzip, deflate, snappy, lz4, brotli) are reused.

Plasma also owns its CSV reader (`pkg/formats/csv`) rather than building on Blood's first-party
`csv` package. Blood's `csv` is a byte-level scanner: it finds row and field boundaries and hands
back `FieldSpan { start, end, quoting }` slices through a callback API. Plasma's reader does that
scanning itself (`scan.blood`) and then parses each field straight into Arrow columnar builders
(`parse.blood`, `column.blood`) with no per-row allocation and no intermediate record type.
Adopting Blood's `csv` would mean rewriting the typed parsing layer onto its `FieldSink`/`RowSink`
callbacks — the same work again, behind an extra abstraction, with no gain. Should Blood's `csv`
grow typed columnar output, this decision can be revisited.

(design-plan)=
## One plan, lazy first

SQL (`pkg/frontend/sql`) and the DataFrame API (`pkg/frontend/dataframe`) both build the same
logical plan (`pkg/planner/plan`), which goes
through one optimizer and one executor, so every feature is built once. Queries are lazy:
operations build a plan, and `collect()` or a sink runs it. Eager use is `lazy().collect()`.

`pm.sql(...)` resolves table names automatically, so DataFrames need no registration. A name is
looked up in this order: tables passed explicitly (`pm.sql(q, orders=df)`), tables registered on
the session, the caller's local variables, then the caller's globals. The first match wins; a name
that matches nothing raises an error listing the places it looked.

The Python dataframe API does not go through SQL text: `LazyFrame` operations serialize their
expression trees to JSON and `plasma_frame` in `pkg/bindings/capi` binds them in
`pkg/frontend/dataframe` straight into the same logical plan, so dataframe queries get the same
optimizer and executor as SQL. `pm.DataFrame({...})` sends its columns as an NDJSON blob in the
same request, and `plasma_frame_sink` streams the result batches to a CSV or Parquet file, so
building, querying and writing a frame never needs Arrow on the Python side.

(design-execution)=
## Vectorized, morsel-driven execution

Operators work on batches of about 2,048 values per column. The physical plan is cut into
pipelines at pipeline breakers (hash build, sort, aggregate). Sources are split into morsels;
worker threads take morsels from a shared atomic cursor and push each one through the whole
pipeline, so the same code runs on one core or many and balances load by itself
(Leis et al., "Morsel-Driven Parallelism", SIGMOD 2014). There is no JIT compiler.

Multi-core is the default: Plasma runs one worker per core unless the caller asks for fewer.
The proof of concept is multi-core from the start, then adds streaming and out-of-core.

(design-memory)=
## Streaming and spilling

Pipelines hold only the morsels in flight, so scans, filters and projections stream data larger
than memory. A Parquet scan decodes one row group per unit inside its pipeline (see
[execution](execution.md#scans-of-parquet-files)). The driver reads the bytes of a few row groups from disk
before each round, so only the footer, the page indexes and the row groups of one round are in memory. A memory manager (`pkg/core/memory`) enforces a budget per query (`memory_limit`
or `PLASMA_MEMORY_LIMIT`). When neither is set, the budget defaults to 80% of the machine's memory: on Linux
`plasma.memory.total_memory` reads physical RAM from `/proc/meminfo` and the cgroup v2 `memory.max` of the
process's cgroup through `std.sys.Fs`, and takes the smaller of the two; platforms that do not report their
memory through the stdlib (macOS today, until Blood can report it,
[anomalyco/blood#10990](https://github.com/anomalyco/blood/issues/10990)) keep no default limit.
Hash join, hash aggregate, sort and window reserve memory from it and spill partitions to
temporary files on local disk when the budget runs out. A spill file holds the Arrow buffers of each batch as
they are in memory, and its schema stays in memory, so writing and reading need no conversion. Spill files
never leave the process, so they need no standard format; Arrow IPC can come with an Exchange that crosses
machines. Each file is a linear `SpillFile`: the compiler rejects code that could leave one behind, and
reading it back removes it. The runs of a sort outlive the pipeline that writes them, which a linear value
can't do without making every query result linear, so `SpillFile.keep` turns a file into a plain `SpillRun`
and the query removes the files of its runs when it ends, fails or is closed. Every one of these operators
has tests that force spilling with a tiny budget. Today the hash aggregate, the sort, the hash join,
the window (when each of its partitions fits), the inputs of a union and the result spill; the rows that
other sinks collect and the columns of eagerly decoded Parquet files are counted, and a query over its budget
fails with an error instead.

The rule is streaming first: an operator or API provides a `stream_*` form that yields morsels, and
a `read_*` form that collects them for callers that need the whole result. Spilling stays a fallback
for what cannot stream (a sort's runs, a hash table's partitions); when an operator spills too much
for its input shape, the fix is to make it stream, not to spill more. Distributed execution later
reuses the same stream: an Exchange ships morsels between processes as Arrow IPC.

Blood traits are pure, so the morsel workers can't write files. A worker that runs out of budget finishes its
morsel and stops the round; the driver thread spills, then resumes with the next morsel. See
[execution](execution.md#spilling-a-grouped-aggregate) and [spilling a sort](execution.md#spilling-a-sort).
The manager, the spill files and the reservation protocol are mapped in [memory and spilling](memory.md).

(design-python)=
## Python through a stable C API

`pkg/bindings/capi` exports a C API (`libplasma` plus a generated `plasma.h`). The Python package
loads `libplasma` with `ctypes` instead of a compiled extension module: building a wheel needs only
Blood, not a C compiler, and the wheel (`py3-none-<platform>`) works on every supported Python
version, CPython 3.11+ including the free-threaded no-GIL builds (3.13t, 3.14t). `ctypes` releases the
GIL during each call (a free-threaded build has none to release), so calls from several Python
threads run concurrently, and the C API is built for that: every thread registers with
`blood_thread_enter` once, trap records are per thread, and a result handle is claimed by one thread
at a time, so the binding needs no lock. A call that traps raises
`plasma._native.EngineError`. Data crosses as Arrow C Data Interface. The same C API will serve ADBC, R, Node and
Java bindings. Tier-1 platforms: Linux x86_64 and arm64, macOS arm64; tier-2 (macOS x64, Windows x64)
are cross-compiled / best-effort — see [Supported platforms](platforms.md).

Exports cross as Arrow C Data Interface and share plasma's buffers: the release callback drops the
box that keeps the exported value alive, so the consumer reads plasma's memory directly. Imports
still copy, because Blood can't yet view foreign memory as slices
([#179](https://github.com/frivol-io/plasma/issues/179), anomalyco/blood#9104). Values that live
between calls, such as an open result, sit in a `std.hot` box behind a `u64` handle
([#222](https://github.com/frivol-io/plasma/issues/222)). See [interop](interop.md).

SQL parameters (`$n`, and `?` for ADBC callers) are lexed but the binder gives them no values, so the
C API resolves them at its own boundary instead of growing a parameter path through the planner:
`plasma.capi` rewrites each placeholder into the SQL literal of the bound value, walking the lexer's
tokens so quoted text is never rewritten, and runs the statement once per bound row (a bound stream
drives an `INSERT ... VALUES (?, ...)` whole). That keeps one code path — a query with substituted
literals — for every caller, at the cost of re-planning per bound row. See
[interop](interop.md#statements-with-bound-parameters-and-ingest).

(design-release-builds)=
## Release builds

Everything that is measured or shipped is built with `--release --lto full`: the benchmark runners
(`bench/tpch`, `bench/clickbench`, `bench/h2o`, `bench/scaling`, `bench/outofcore`, `bench/realworld`), `just build-capi` and the wheel.
Full link-time optimization lets LLVM inline across packages, so a kernel in `plasma.kernels` and the
array accessors of `plasma.columnar` it calls compile as one function; it ran TPC-H Q1, Q6, Q9 and
Q18 at scale factor 10 about 10–15% faster. The per-value accessors (`Array.len`, `Array.is_valid`,
`Buffer.len`, `BitmapView.get`, `PrimitiveView.is_valid`, `ViewArray.value`, `BitmapBuilder.push`
and their siblings) are also marked `@inline(always)`, so they inline in builds without LTO too.
An editable install (`uv sync`) and the tests build `libplasma` without these flags, because a full
LTO link takes much longer and the tests check results, not speed.

(design-sql)=
## SQL dialect

Plasma targets the SQL:2016 query language: all joins, correlated subqueries (decorrelated by the
optimizer), recursive CTEs, window functions with full frames, GROUPING SETS/ROLLUP/CUBE, set
operations, and the standard types and functions. Statements: CTAS, INSERT, COPY, views, and
UPDATE/DELETE/MERGE on Delta and Iceberg tables. Not planned: multi-statement transactions, users
and grants, stored procedures, triggers, MATCH_RECOGNIZE, temporal tables. Where the standard leaves
behaviour open, Plasma follows PostgreSQL. Conformance is measured with sqllogictest.

An `interval` is stored as one Arrow `Duration`, a single integer in its unit, so it holds days to
seconds but not years or months, whose length in days varies; `INTERVAL '2' MONTH` is refused with
an error that says so. Reading and writing interval text the way PostgreSQL does lives in
`plasma.types` (`interval.blood`), shared by `INTERVAL '...'` literals, casts and plan printing,
so all three read and write the same text.

(design-tls)=
## Remote storage and TLS

S3, GCS, Azure and HTTPS send requests through the `objstore.Transport` seam in
`pkg/libs/objstore/transport.blood`: one buffered HTTP request/response exchange, with a
`TransportError.Tls` variant for handshake and certificate-verification failures. Which TLS
library sits behind the seam is a config choice, the `tls: TlsBackend` field of `S3Config`,
`HttpConfig` and `AzureConfig`:

- `.Blood` (the default) provides `objstore.HttpTransport` (`http_transport.blood`), which runs
  over an `http.Client` such as `http.Client.Live` — Blood's own TLS and crypto, which Blood's
  maintainers say are **unaudited and not for production**.
- `.AwsLc` provides `awslc.Transport` from `pkg/libs/awslc`, whose handshakes and certificate
  verification run on AWS-LC through Blood FFI (`tls.awslc`, pinned prebuilt aws-lc archives that
  cover every supported platform incl. macOS x64 and Windows x64, see
  [Supported platforms](platforms.md); FFI is provided at the root with `tls.awslc.Sys, tls.awslc.Live`). The
  transport speaks HTTP/1.1 with one connection per request and full verification against a
  configured CA root set (`awslc.Config.roots`: system roots, PEM bytes or DER certificates).
  `pkg/libs/awslc` also wraps the whole store — `awslc.S3`, `awslc.Azure`, `awslc.Http` select on
  the config's `tls` field and provide the matching transport under the inner `objstore` layer.

Because remote storage carries the not-for-production warning in the README, `SECURITY.md` and
these docs, and because the aws-lc path itself has not been audited end to end, **the warning
stays for both backends** until an audit lands. Once queries can read remote files, Plasma will
also print it, once, when it opens its first remote connection. The warning goes away when
Blood's TLS passes an audit or the aws-lc path is audited as a whole. The aws-lc tests in
`pkg/libs/awslc/awslc_tests.blood` pin the verification behaviour: against a local test server, a
self-signed certificate fails without the CA configured and succeeds with it, and a hostname
mismatch or an expired certificate fails.

Remote reads are latency-bound, so `objstore` never issues one request per small range read.
`objstore.get_ranges` (in `ranges.blood`) plans all ranges of one object first
(`objstore.coalesce_ranges`): ranges that overlap or end within `REMOTE_GAP` bytes of the next one
are covered by a single request, and every request is split into pieces of at most `REMOTE_CHUNK`
bytes. The requests then run on forked tasks (`std.tasks`) in a sliding window of
`min(concurrency, depth + 1)`: while the bytes of the current request are assembled, the next
`REMOTE_DEPTH` chunks are already in flight, which is what keeps a scan of many row groups close
to local throughput. Every request takes a permit of the store-wide `objstore.RangeLimiter`
(`REMOTE_IN_FLIGHT` by default), so readers running in parallel on one store together never
exceed that many requests in flight. The planning is pure and unit-tested; the request pattern is
tested against a fake in-memory backend that records every `get_range`.

(design-libraries)=
## Generic Blood libraries

`pkg/libs/` holds libraries useful to any Blood program: `thrift` (Parquet metadata, plus the
RPC message layer and `Transport` service a Thrift client like the Iceberg Hive catalog needs),
`avro` (Iceberg manifests), `objstore` (remote storage) and `awslc` (the aws-lc TLS transport for
`objstore`, see above). They must not depend on any `plasma.*` package, and each moves to its
own `frivol-io/blood-*` repository once its API settles.
Table formats (Delta Lake, Iceberg) live in `pkg/formats/` with the file formats, because they
build on Plasma's Parquet and JSON readers.

(design-explain)=
## Plan inspection

`EXPLAIN [ANALYZE]` and `df.explain(analyze=True)` show the logical, optimized and physical plans,
and for ANALYZE the rows, time, memory and spill of every operator, as text and JSON. The text form
prints the physical plan as an indented tree (`tree` in `pkg/exec/explain/tree.blood`): one subtree per
pipeline, rooted at its sink, with the pipeline line saying the estimated rows of its input, the
morsels they are cut into, and the `[breaker]` mark on sinks that must see all their rows. In SQL the
parser reads `EXPLAIN ANALYZE` as `Statement.ExplainAnalyze`, lowering gives `StatementPlan.Explain`
with `analyze: true`, and `plasma.exec.explain.analyze` runs the physical plan with
`execute_with_counts` and renders the plans plus the `Execution` and `Operators` parts. Operators
report to [`Metrics`](execution.md#metrics) and the JSON plan has a versioned schema, so visual plans,
live progress and a profiler can be added later without changing operators. The hash aggregate also reports
what each of its workers holds — rows, groups, scattered chunks, bytes and reservations
(`AggWorkerCounts` in `pkg/exec/operators/aggregate_sink.blood`, rendered by
`plasma.exec.explain.aggregate_workers`) — which is how memory that a limit does not count per
core stays observable; see [spilling a grouped aggregate](execution.md#spilling-a-grouped-aggregate).

(design-distributed)=
## Distributed execution later

Multi-node execution is out of scope for now, but nothing blocks it: logical plans and their
expression trees serialize to versioned JSON ([plan JSON](plan-json.md)), so a fragment can be sent
to another process and rebuilt there, and the supported subset also exports to Substrait
([substrait](substrait.md)) for interchange with other engines, and physical plans split into serializable fragments, and
the executor has an Exchange (repartition) operator. Batches would cross the network as Arrow IPC.

(design-ai)=
## Agents

`plasma mcp` (from `blood-plasma[mcp]`) is an MCP server with tools to run SQL, list and describe
sources, sample rows and explain queries. It is read-only by default, with row and byte limits and
a path allowlist; `--allow-write` opts in. `skills/plasma/` is an Agent Skill for Plasma users,
with examples run in CI. `AGENTS.md` gives contributors and their coding agents the same rules.
