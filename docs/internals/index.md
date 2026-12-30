# Internals

How Plasma works inside. Start here before changing the engine.

```{toctree}
:maxdepth: 1

layout
design
columnar
kernels
execution
pipeline-graph
interop
expressions
binder
sql-lowering
logical-plan
optimizer
fuzzing
```

## Query lifecycle

1. **Front ends.** SQL text (`pkg/frontend/sql`) or DataFrame expressions (Python API via
   `pkg/bindings/capi` and `pkg/frontend/dataframe`) build a logical plan (`pkg/planner/plan`). The binder resolves names and types ([design](design.md#one-plan-lazy-first)).
2. **Optimizer.** `pkg/planner/optimizer` rewrites the logical plan: projection and predicate pushdown,
   constant folding, later decorrelation and cost-based join ordering.
3. **Physical planning.** `pkg/exec/operators` turns the plan into pipelines, cut at pipeline breakers
   (hash build, sort, aggregate).
4. **Execution.** `pkg/exec/scheduler`'s worker threads pull morsels from sources and push batches through each pipeline
   ([design](design.md#vectorized-morsel-driven-execution)). Breakers reserve memory from
   `pkg/core/memory` and spill when over budget ([design](design.md#streaming-and-spilling)).
5. **Results.** Batches leave through sinks: files, or the Arrow C Data Interface to Python
   ([design](design.md#python-through-a-stable-c-api)).

## Package map

See [Code layout](layout.md) for every package, what it does, and the dependency rules.
