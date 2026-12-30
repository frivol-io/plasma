# Threads

Plasma uses all CPU cores for every query. To use fewer, set `PLASMA_MAX_THREADS` before you start Python:

```sh
export PLASMA_MAX_THREADS=4
```

- The limit is for each query, and for each file that Plasma writes.
- The value must be a whole number above 0. Anything else gives an error when a query starts.
- Leave it empty to use all cores.
- Fewer threads make a query slower, but give the same results.

[Morsel executor](../internals/morsels.md) explains how Plasma divides the work over the cores.
