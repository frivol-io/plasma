# Threads

Plasma runs every query on all CPU cores by default. Each core runs a worker thread that takes the
next slice of rows (a morsel) from a shared queue, so busy and idle cores balance by themselves.

To use fewer threads, set `PLASMA_MAX_THREADS` before starting Python:

```sh
export PLASMA_MAX_THREADS=4
```

It caps the number of worker threads for every query and every file that Plasma writes. Unset or empty means all cores. Any value
other than a whole number above 0 is an error when a query starts, with a message that says what to
set. One thread gives the same results as many. Only the speed changes.
