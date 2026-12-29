# Pipelines as a graph

This note looks at whether pipelines should become nodes of a graph that pass morsels over bounded channels,
instead of the phases that [execution](execution.md) describes. It is the result of a spike (#456). Nothing here
is built yet.

## How queries run now

The driver runs one pipeline at a time, in plan order. Inside a pipeline, workers take units (row groups, chunks,
merge partitions) from a shared counter in rounds, and every round ends when its slowest unit ends. A breaker
(hash table, aggregate, sort, window) finishes after the last round: `build_join` builds the hash table,
partitions of an aggregate merge, sorted runs merge. The next pipeline starts after that.

So a worker waits in three places:

- **Between pipelines.** A pipeline that does not depend on the one running still waits for it.
- **At the end of a round.** Workers that finish their units wait for the slowest one.
- **While a breaker finishes.** Parts of the finish run on fewer workers than there are.

## What a graph would gain on TPC-H

A graph lets independent pipelines run at the same time. The pipelines of the 22 TPC-H queries
(SF10, the plans after the optimizer, counted from the `after` lists of the pipeline outline):

| | Pipelines | Longest chain of pipelines that wait for each other |
|---|---|---|
| All 22 queries | 147 | 120 |
| Q2 | 11 | 10 |
| Q7 | 8 | 5 |
| Q9 | 8 | 5 |
| Q21 | 10 | 8 |
| Q22 | 8 | 8 |

Even with unlimited cores, a graph could overlap at most 27 of the 147 pipeline steps. These are mostly hash
tables of small tables (`nation`, `region`, `supplier`), which take a few milliseconds. The long steps, the scans
of `lineitem` and `orders`, are on the chain in every query. Running pipelines side by side would therefore
gain little on TPC-H.

Inside pipelines the cores are already busy. Sampling SF10 Q1, Q9 and Q18 on 10 cores, the threads that were
not waiting added up to 10 cores on average. The pool has more threads than cores, so a profile shows many
samples waiting even when no core is idle. What is left is the work per row: in Q1, decoding Parquet takes about
22% of the time, decimal arithmetic 20% and string views 19%.

## Recommendation

Keep the phases. The items below remove waiting where it shows up, such as on fewer cores or on slow storage,
but on TPC-H the work per row matters more:

1. **One round per pipeline where memory allows.** Workers then take units until none are left, so a slow unit
   only delays its own worker. Row groups already run this way. Chunks, merge partitions and spilled runs still
   go in rounds of `GROUPS_PER_WORKER * workers` units, because each round reserves the memory it loads.
2. **Read ahead.** A worker reads its next row group while it decodes the current one (#453), so reading leaves
   the critical path.
3. **Finish breakers on all workers.** Each step of a finish that runs on fewer workers is a place to look
   with a profile.
4. **Start the next pipeline's scan during a finish.** While a hash table is built, the probe pipeline can
   already read its first row groups. This overlaps the two steps of the chain that a graph cannot.

A graph becomes worth its cost when work arrives that is not one chain: several queries at once, exchanges
between machines, or sources that block, such as object storage. At that point:

- **Nodes.** Each pipeline becomes a node. Its source reads from the channels of the pipelines it depends on, or from
  a scan.
- **Channels.** Edges become bounded channels (`std.sync.Channel.new(cap)`): `send` blocks when the consumer falls
  behind, which bounds memory without the reservations of each round.
- **Breakers** stay barriers: a hash table or an aggregate still needs all of its input before it gives a row, so
  they are nodes that drain their input channels and then send.
- **Scheduling.** Workers take the next morsel from any node that has input, with work-stealing
  (`std.tasks.par_map_dynamic`) or a shared queue. `std.tasks` has the scoped forks, cancellation and
  channels this needs.
- **Memory.** Instead of reserving per round, each channel holds at most `cap` morsels, and the memory manager
  counts what the channels and breakers hold.
