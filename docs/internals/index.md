# Internals

How Plasma works inside. Start here before changing the engine: [Code layout](layout.md) says where
every package lives and the dependency rules, [Design](design.md) says why it is built that way, and
the pages below follow one query from SQL text to result batches.

## How to read this book

The toctree below is in reading order. The first two pages orient you, then one query goes through
the engine front to back, and the focused chapters after [Execution](execution.md) each go deep on
one piece of the executor.

1. [Code layout](layout.md) and [Design](design.md). Where the code is, and the choices behind it —
   update the design page in the same pull request when you change one of them.
2. [Columnar layout](columnar.md) and [Compute kernels](kernels.md). The arrays everything is made
   of, and the vectorized functions that run on them.
3. The plan, front to back: [Expressions](expressions.md), [Binder](binder.md),
   [Lowering SQL](sql-lowering.md), [Logical plan](logical-plan.md), [Plan JSON](plan-json.md),
   [Substrait](substrait.md), [Optimizer](optimizer.md). SQL text or DataFrame calls become a bound,
   optimized logical plan.
4. Running it: [Execution](execution.md), then the focused chapters — the [morsel executor](morsels.md),
   [memory and spilling](memory.md), [hash joins](hash-joins.md), [grouped aggregation](group-by.md)
   and [format readers](format-readers.md).
5. Around the engine: [Pipelines as a graph](pipeline-graph.md) (the planned next step),
   [C API](c-api.md) (how other languages call the engine), [Interop](interop.md) (how that works inside),
   [Multi-node execution](distributed.md) (a design spike, nothing built yet), [Fuzzing](fuzzing.md) and
   [Differential testing](differential-testing.md) (running the same queries on other engines).
6. Shipping it: [Release process](release.md) (wheels, tags and PyPI).

```{toctree}
:maxdepth: 1

layout
design
columnar
kernels
expressions
binder
sql-lowering
logical-plan
plan-json
substrait
optimizer
execution
morsels
memory
hash-joins
group-by
format-readers
pipeline-graph
distributed
c-api
interop
fuzzing
differential-testing
release
platforms
```

## The path of a query

1. **Front ends.** SQL text (`pkg/frontend/sql`) or DataFrame expressions (Python API via
   `pkg/bindings/capi` and `pkg/frontend/dataframe`) build a logical plan (`pkg/planner/plan`). The binder resolves names and types ([design](design.md#one-plan-lazy-first)).
2. **Optimizer.** `pkg/planner/optimizer` rewrites the logical plan: projection and predicate pushdown,
   constant folding, later decorrelation and cost-based join ordering.
3. **Physical planning.** `pkg/exec/operators` turns the plan into pipelines, cut at pipeline breakers
   (hash build, sort, aggregate).
4. **Execution.** `pkg/exec/scheduler`'s worker threads pull morsels from sources and push batches through each pipeline
   ([morsel executor](morsels.md), [design](design.md#vectorized-morsel-driven-execution)). Breakers reserve memory from
   `pkg/core/memory` and spill when over budget ([memory and spilling](memory.md),
   [design](design.md#streaming-and-spilling)).
5. **Results.** Batches leave through sinks: files, or the Arrow C Data Interface to Python
   ([design](design.md#python-through-a-stable-c-api)).

## Where to change what

| To change … | Read first | Code lives in |
|---|---|---|
| Any operator: scan, filter, project, limit, join, aggregate, sort, window, union | [Execution](execution.md), [Morsel executor](morsels.md#the-operator-map) | `pkg/exec/operators` |
| How rows are split across cores | [Morsel executor](morsels.md) | `pkg/exec/scheduler` |
| A vectorized compute kernel (arithmetic, comparison, hash, cast, sort, take) | [Compute kernels](kernels.md) | `pkg/core/kernels` |
| The array and batch layout | [Columnar layout](columnar.md) | `pkg/core/columnar` |
| Memory budgets, reservations, spill files | [Memory and spilling](memory.md) | `pkg/core/memory` |
| Hash join internals | [Hash joins](hash-joins.md) | `pkg/core/kernels/join.blood`, `pkg/exec/operators/join*.blood` |
| Grouped aggregation internals | [Grouped aggregation](group-by.md) | `pkg/core/kernels/groups.blood`, `aggregate*.blood`, `pkg/exec/operators/aggregate_sink.blood` |
| A file format reader or writer | [Format readers](format-readers.md) | `pkg/formats/`, `pkg/libs/` |
| Name and type resolution | [Binder](binder.md) | `pkg/planner/plan` |
| SQL parsing and lowering | [Lowering SQL](sql-lowering.md) | `pkg/frontend/sql` |
| Plan rewrites | [Optimizer](optimizer.md) | `pkg/planner/optimizer` |
| The C API (`libplasma`, `plasma.h`) | [C API](c-api.md), [Interop](interop.md) | `pkg/bindings/capi` |
| EXPLAIN output and metrics | [Execution](execution.md#physical-plan) | `pkg/exec/explain` |

## Package map

See [Code layout](layout.md) for every package, what it does, and the dependency rules.
