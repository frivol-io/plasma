# Internals

How Plasma works inside. Start here before changing the engine.

```{toctree}
:maxdepth: 1

design
```

## Query lifecycle

1. **Front ends.** SQL text (`pkg/sql`) or DataFrame expressions (Python API via `pkg/capi`) build a
   logical plan (`pkg/plan`). The binder resolves names and types ([design](design.md#one-plan-lazy-first)).
2. **Optimizer.** `pkg/optimizer` rewrites the logical plan: projection and predicate pushdown,
   constant folding, later decorrelation and cost-based join ordering.
3. **Physical planning.** `pkg/exec` turns the plan into pipelines, cut at pipeline breakers
   (hash build, sort, aggregate).
4. **Execution.** Worker threads pull morsels from sources and push batches through each pipeline
   ([design](design.md#vectorized-morsel-driven-execution)). Breakers reserve memory from
   `pkg/memory` and spill when over budget ([design](design.md#streaming-and-spilling)).
5. **Results.** Batches leave through sinks: files, or the Arrow C Data Interface to Python
   ([design](design.md#python-through-a-stable-c-api)).

## Package map

See the repository map in [`AGENTS.md`](https://github.com/frivol-io/plasma/blob/main/AGENTS.md#repository-map).
