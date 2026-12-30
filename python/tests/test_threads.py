import threading

import pyarrow as pa
import pytest

import plasma as pm
from plasma import _native

THREADS = 8
ROWS = 100_000


def run_in_threads(work) -> None:
    errors = []

    def target(i: int) -> None:
        try:
            work(i)
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=target, args=(i,)) for i in range(THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []


def test_concurrent_queries_each_return_their_own_rows() -> None:
    results = [None] * THREADS

    def work(i: int) -> None:
        table = pa.table({"x": range(ROWS)})
        results[i] = pm.sql(f"SELECT {i} AS tag, count(*) AS n, sum(x) AS total FROM t", t=table).to_arrow().to_pydict()

    run_in_threads(work)
    for i, out in enumerate(results):
        assert out == {"tag": [i], "n": [ROWS], "total": [ROWS * (ROWS - 1) // 2]}


def test_concurrent_streams_each_hand_out_their_own_batches() -> None:
    results = [None] * THREADS

    def work(i: int) -> None:
        table = pa.table({"x": range(ROWS)})
        reader = pm.sql(f"SELECT {i} AS tag, x FROM t ORDER BY x", t=table).to_reader()
        results[i] = [(batch.column("tag").to_pylist(), batch.column("x").to_pylist()) for batch in reader]

    run_in_threads(work)
    for i, seen in enumerate(results):
        assert sum(len(xs) for _, xs in seen) == ROWS
        assert all(tag == i for tags, _ in seen for tag in tags)
        assert [x for _, xs in seen for x in xs] == list(range(ROWS))


def test_a_failing_query_in_one_thread_leaves_the_others_alone() -> None:
    ok = [None] * THREADS

    def work(i: int) -> None:
        if i % 2:
            with pytest.raises(pm.SqlError, match="syntax error"):
                pm.sql(f"SELEC {i}")
        else:
            ok[i] = pm.sql(f"SELECT {i} AS tag").to_arrow().to_pydict()

    run_in_threads(work)
    for i in range(0, THREADS, 2):
        assert ok[i] == {"tag": [i]}


def test_every_thread_registers_with_the_runtime() -> None:
    seen = []

    def work(i: int) -> None:
        _native.call("plasma_abi_version")
        seen.append(bool(getattr(_native._thread, "entered", False)))

    run_in_threads(work)
    assert seen == [True] * THREADS
