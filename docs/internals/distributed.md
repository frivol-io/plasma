(distributed)=
# Multi-node execution (design spike)

The result of the spike [#165](https://github.com/frivol-io/plasma/issues/165), part of the epic
[#161](https://github.com/frivol-io/plasma/issues/161). This page is a design proposal only: nothing
described here is built. It records what exists today, proposes an architecture for running one
query on several machines, weighs the alternatives, lists what is still unknown, and ends with a
phased plan whose first slice is small enough to ship and test.

## Current state

Everything multi-node needs is already a seam in the single-node engine:

- **Morsel scheduler, one process.** `pkg/exec/scheduler` cuts the rows of a source into morsels
  and worker threads take them from a shared atomic cursor, pushing each morsel through a whole
  pipeline ([the morsel executor](morsels.md)). The same code path runs on one core or on all of
  them, and the morsel is already the unit of scheduling, of load balancing and of ordering (each
  `Morsel` carries its index). A morsel is therefore also the natural unit of work distribution and
  of failure recovery across machines.
- **Pipelines cut at breakers.** `plan_pipelines` (`pkg/exec/operators/planner.blood`) turns a
  logical plan into pipelines of a source, operators and a sink, cut at the breakers — hash
  build, aggregate, sort, window ([execution](execution.md#physical-plan)). Pipelines are the
  natural fragments to ship: each one is a self-contained unit of work with a known input and
  output schema.
- **Exchange operator in progress.** [#74](https://github.com/frivol-io/plasma/issues/74) adds
  hash and round-robin repartitioning between pipelines inside one process. It is the local
  prototype of the network exchange: the partitioning logic (which row goes to which partition)
  is exactly what a distributed exchange must compute, and it is being written once, not twice.
- **Serializable plan fragments.** `Plan.to_json` / `Plan.from_json`
  (`pkg/planner/plan/serialize.blood`) round-trip every logical plan node and expression tree to
  versioned JSON and back ([plan JSON](plan-json.md), landed with
  [#41](https://github.com/frivol-io/plasma/issues/41)). A fragment can be sent to another process
  and rebuilt through the same constructors the binder uses, so a received plan cannot disagree with
  itself — schemas and types are recomputed, never trusted from the wire.
- **Substrait interchange.** `plasma.substrait.to_substrait` / `from_substrait`
  (`pkg/planner/substrait`) export the supported subset of a plan to Substrait 0.37 protobuf and
  import it back ([Substrait](substrait.md), landed with
  [#590](https://github.com/frivol-io/plasma/issues/590)). Plan JSON is the in-cluster format
  because it carries every node; Substrait is the format for speaking to another engine.
- **Object storage as transport.** `pkg/libs/objstore` already gives local, S3, GCS, Azure and
  plain HTTP storage behind one `objstore.Transport` seam, with coalesced range reads for remote
  objects ([remote storage and TLS](design.md#remote-storage-and-tls)). Remote Parquet scans
  already stream row groups over it. Caveat: Blood's TLS is unaudited, so remote storage — and
  therefore any exchange over it — carries the not-for-production warning until the TLS audit or
  a vetted backend lands (see [design](design.md#remote-storage-and-tls)).
- **Arrow everywhere.** Batches are Arrow-compatible columnar in memory and cross process
  boundaries as Arrow C Data Interface, so the network format for data is Arrow IPC (record
  batch streams) — already the plan in [design](design.md#distributed-execution-later). Spill files
  stay local and linear; Arrow IPC is what an Exchange that crosses machines would use.

## Proposed architecture

### Coordinator and workers

One **coordinator** and N **workers**, all running the same `libplasma`:

1. The client hands the coordinator a query (SQL text or a DataFrame plan). The coordinator
   binds and optimizes it exactly as a single-node run does — one plan, one optimizer
   ([design](design.md#one-plan-lazy-first)).
2. The coordinator's physical planner cuts the plan into pipeline fragments and inserts
   **Exchange** operators where data must move between machines: hash-partitioned for joins and
   grouped aggregates, range-partitioned for sorts, broadcast for small build sides, round-robin
   where order does not matter. The partitioning decisions reuse the exchange operator of #74.
3. The coordinator serializes each fragment to plan JSON (versioned, validated on read) and
   ships it to the workers together with the locations (objstore URIs) of its input partitions.
   Fragments that target a foreign engine go out as Substrait instead.
4. Each worker deserializes its fragment with `Plan.from_json`, runs it with the **existing
   morsel scheduler unchanged** — the same `run(job, settings, rows)` that today fills one
   machine's cores — and writes its output partitions as Arrow IPC objects through `objstore`.
5. The coordinator tracks morsel progress per fragment (see fault tolerance below), collects the
   final partition, and streams the result to the client through the usual sinks.

Because a worker runs the same scheduler code, single-node and multi-node execution cannot diverge:
a query that runs on one worker with one thread is the same code as a query on ten machines.

### Catalog-less metadata: plan JSON and Substrait, not a catalog

There is no shared catalog and there does not need to be one. A scan fragment carries what the
worker needs to read: the source name resolved by the coordinator, the output schema, and the
list of files (local paths or objstore URIs) with their row groups — the same information a
single-node scan node holds after binding. The worker re-binds the fragment locally, so types and
schemas are recomputed on the receiving side rather than trusted. Where a plan crosses engine
boundaries, the same tree goes out as Substrait ([substrait](substrait.md)); the unsupported
nodes (window, set operations, recursion, …) are refused loudly there and fall back to plan JSON
inside the cluster.

### Partitioned exchange over objstore and HTTP

- **The morsel is the unit of transfer.** A worker sends one morsel at a time, serialized as an
  Arrow IPC stream of record batches, split by the exchange operator into per-partition streams.
  Morsel-sized transfers (about 100k rows by default, `morsel_rows` in
  [the morsel executor](morsels.md)) keep memory bounded on both sides and make retries cheap.
- **Staged exchange first.** Each partition is written as one object per morsel under a
  run-scoped prefix (`runs/<query-id>/<fragment>/<partition>/<morsel>.arrows`), addressed through
  the `objstore` seam so the identical code stages to a local directory, S3, GCS, Azure or an HTTP
  endpoint. Consumers read with the coalesced range requests that remote scans already use.
  Staging costs a write plus a read, but it is resumable, debuggable (the intermediate data is
  inspectable), works through any store that can hold objects, and needs no long-lived
  connections.
- **Direct streaming later.** Once the staged path is proven, a direct variant can POST Arrow IPC
  chunks to the consuming worker over the same HTTP transport `objstore` uses, with backpressure
  from bounded channels — the channel idea already sketched in
  [pipelines as a graph](pipeline-graph.md). The wire format is the same; only the transport
  changes, so the staged path is not thrown away.

### Fault tolerance: re-execute morsels

- The coordinator keeps a table of morsels per fragment: pending, running (worker, attempt), done.
  A worker heartbeats with each morsel it takes; a missed heartbeat or a closed connection marks
  that worker's running morsels pending again and re-schedules them on another worker.
- Exchange writes are idempotent: every attempt writes to an attempt-unique object key, and the
  consumer reads only the keys the coordinator marks committed for the current attempt of a
  morsel. Re-execution therefore cannot produce duplicates, and a partial write from a dead
  worker is simply never referenced (and reaped with the run).
- At-least-once with dedup by morsel identity is enough for correctness because every operator
  above the exchange is deterministic in its partition: hash partitioning sends equal keys to the
  same partition on every attempt, so a re-run replaces, not appends. Aggregates and joins
  recombine the same groups, sorts merge the same runs.
- Pipeline breakers remain barriers per node: a hash table, aggregate or sort still needs all of
  its input partitions before it produces output, so a fragment that ends at a breaker is
  scheduled only after all its input morsels are done. This is the same rule the single-node
  driver already follows between pipelines.
- Query-scoped cleanup: when a query ends, fails or is cancelled, the coordinator deletes the
  run's objects — the same lifecycle spill files have today
  ([streaming and spilling](design.md#streaming-and-spilling)).

### Memory across nodes

Each node keeps its own memory manager and budget (`memory_limit` / `PLASMA_MEMORY_LIMIT`,
[memory and spilling](memory.md)); a coordinator cannot reserve memory on a worker it does not
own, so the coordinator *asks* in the fragment: per-fragment limits ship with the plan, and a
worker enforces them locally and spills to local disk as today. What crosses the network is
counted against the sending worker's reservation for the morsel being serialized and against the
receiving worker's reservation for the morsels buffered in its input channels — bounded by the
channel capacity in the streaming variant, or by "at most one in-flight morsel per partition" in
the staged variant. A node over budget spills locally; it never blocks the cluster.

## Alternatives considered

| Alternative | What it would mean for Plasma | Why not (for now) |
|---|---|---|
| Ray-style: task graph + central object store, workers pull tasks | Replace the morsel scheduler with Ray tasks and put every morsel in the object store | Adds a dependency outside Blood's first-party packages, which needs maintainer agreement first; the morsel cursor already gives load balancing without a central scheduler; Plasma's pipelines and breakers are coarser and more explicit than Ray tasks |
| DataFusion / Ballista: plans split at shuffle points into tasks with a scheduler service | Very close to the proposal above; Ballista is the nearest existing design | Worth studying when implementing, but adopting it would mean a Rust dependency and losing the one-code-path property that a worker runs the identical scheduler as a single node |
| DuckDB | DuckDB is deliberately single-node; it has no distributed execution to borrow | Nothing to compare against beyond its morsel-free vectorized model; its strength (one process, fast local scans) is what Plasma already has |
| Polars (streaming engine / Polars Cloud) | Polars' new streaming engine partitions data over morsel-like chunks on one node; Polars Cloud runs queries as a service with its own IR | Single-node partitioning validates the morsel model; the cloud service is a separate product with its own plan IR, not a library seam — Plasma keeps plan JSON in-cluster and Substrait for interop instead |
| Direct streaming exchange only (no staged objects) | Lower latency, no write+read of intermediates | Needs long-lived connections, backpressure and connection recovery from day one; staged exchange over objstore reuses tested range reads and gives resumability for free, so it goes first |
| Shared catalog (like a metastore) instead of plan-carried metadata | Workers resolve table names themselves | Adds a second system to run and secure; the coordinator already resolved everything, so the fragment carries the resolved scan metadata and the worker re-validates it on import |

## Open questions

- **Transport security.** All remote exchange goes over Blood's unaudited TLS until the audit or a
  vetted backend lands ([#113](https://github.com/frivol-io/plasma/issues/113)); until then the
  first slice stays on local paths or a trusted network, and the not-for-production warning stays.
- **Worker discovery.** How workers find the coordinator (static list, a registry object in the
  store, DNS) is undecided; the first slice takes an explicit list of endpoints.
- **Locality.** Today every worker reads any object over range requests. Placing scans on the
  node that holds the data (or scheduling fragments near their input partitions) is a later
  optimization; the staged exchange makes the cost visible first.
- **Ordering.** Single-node order is preserved by morsel indices. Across nodes, a global order
  needs a merge of ordered partitions (range partitioning gives it for free on sorts; hash
  partitioning does not give any). Whether distributed queries promise order at all — like
  `ORDER BY` only at the final merge — is a semantic decision to make before the first slice.
- **Substrait coverage.** The supported subset refuses window, set operations, recursion and
  more. Either those stay plan-JSON-only inside the cluster (fine), or the Substrait mapping grows
  before cross-engine execution is offered.
- **Concurrency of queries.** One coordinator per query is simplest; several queries sharing workers
  need per-query run prefixes (already in the design) and fair scheduling between them.
- **Failure of the coordinator.** Re-executing morsels covers workers; the coordinator itself is
  a single point of failure. A first slice can accept that (the client re-submits the query, and
  staged objects make re-runs cheap); a later slice checkpoints the morsel table in the store.

## Phased plan

1. **Phase 0 — hooks (landed).** Plan JSON round-trip (#41), Substrait import/export (#590),
   exchange operator (#74, in progress), objstore transports. Nothing else needed before the first
   multi-process run.
2. **Phase 1 — first shippable slice: two processes on one host.** A coordinator entry point that
   takes a plan, splits it at one exchange point, ships the fragments as plan JSON to worker
   processes (started locally, explicit endpoint list), and stages exchange partitions as Arrow
   IPC objects in a local `objstore` directory. One query shape end to end — for example a join
   or grouped aggregate whose two sides land on different workers — with morsel-level
   re-execution tested by killing a worker mid-run. Tests: Blood unit tests for fragment
   splitting and partition assignment, plus an integration test that runs the same query
   single-node and two-node and asserts identical results. No network, no auth, no streaming.
3. **Phase 2 — N workers over objstore.** Any number of workers, explicit endpoints, hash/range/
   broadcast partitioning across the whole plan, exchange over S3/GCS/Azure/HTTP behind the
   `objstore.Transport` seam, heartbeats and re-scheduling of morsels, run-scoped cleanup of
   objects. TLS warning in place until #113 lands.
4. **Phase 3 — streaming exchange and locality.** Direct Arrow IPC over HTTP with bounded
   channels and backpressure, scan placement near input partitions, coordinator checkpointing for
   its own failure, Substrait-growing for cross-engine fragments.

The first shippable slice is phase 1: it proves fragment shipping, the exchange over a real
(a local) store, and morsel re-execution, while reusing the single-node scheduler untouched, and it
is testable in CI without any infrastructure.
