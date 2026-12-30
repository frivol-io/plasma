"""The generated half of the differential corpus: a fixed dataset and seeded queries over it.

Like the fuzz harnesses (docs/internals/fuzzing.md), everything is seeded with a fixed
constant so a failure reproduces exactly on every machine. The dataset is plain Python
rows; the harness registers it as Arrow tables in both engines, so both see identical
input data. The queries stick to SQL both Plasma and the reference engines accept —
dialect-specific constructs belong in ``corpus/*.test`` plus ``skip.list``, not here.

>>> len(dataset()["g"])
40
>>> len(dataset()["h"])
30
>>> queries() == queries()
True
>>> len(queries()) > 15
True
"""

from __future__ import annotations

import random

SEED = 18

SCHEMA = {
    "g": [("a", "int64"), ("b", "float64"), ("c", "string")],
    "h": [("id", "int64"), ("kid", "int64"), ("v", "float64")],
}

WORDS = ["alpha", "beta", "gamma", "delta", ""]


def dataset() -> dict[str, list[tuple]]:
    """The rows of the generated tables ``g`` and ``h``, deterministic from :data:`SEED`.

    >>> ds = dataset()
    >>> sorted(ds)
    ['g', 'h']
    >>> ds["g"][0][0] is None or isinstance(ds["g"][0][0], int)
    True
    """
    rng = random.Random(SEED)
    g = []
    for i in range(40):
        a = None if i % 13 == 0 else rng.randint(1, 20)
        b = None if i % 7 == 0 else round(rng.uniform(-10, 10), 3)
        c = None if i % 11 == 0 else rng.choice(WORDS)
        g.append((a, b, c))
    h = []
    for i in range(1, 31):
        kid = None if i == 17 else rng.randint(1, 20)
        h.append((i, kid, round(rng.uniform(-5, 5), 3)))
    return {"g": g, "h": h}


def queries() -> list[tuple[str, str]]:
    """The generated queries as ``(name, sql)`` pairs, deterministic from :data:`SEED`.

    >>> names = [name for name, _ in queries()]
    >>> len(names) == len(set(names))
    True
    """
    rng = random.Random(SEED + 1)
    t1 = round(rng.uniform(-5, 5), 1)
    t2 = round(rng.uniform(-5, 5), 1)
    m = rng.randint(2, 5)
    k = rng.randint(1, 3)
    n = rng.randint(3, 9)
    off = rng.randint(0, 4)

    def one(sql: str) -> str:
        return " ".join(sql.split())

    return [
        ("count_all", one("SELECT count(*) FROM g")),
        ("count_cols", one("SELECT count(a), count(b), count(c), count(*) FROM g")),
        ("agg_by_a", one("SELECT a, count(*), sum(b), avg(b), min(b), max(b) FROM g GROUP BY a")),
        ("filter_group", one(f"SELECT c, sum(a), count(*) FROM g WHERE b > {t1} GROUP BY c")),
        ("mod_group", one(f"SELECT a % {m} AS m, count(*) FROM g GROUP BY a % {m}")),
        ("having", one(f"SELECT a, count(*) AS n FROM g GROUP BY a HAVING count(*) > {k}")),
        ("distinct_c", one("SELECT DISTINCT c FROM g")),
        ("count_distinct", one("SELECT count(DISTINCT a), count(DISTINCT c) FROM g")),
        (
            "case_bucket",
            one(
                f"SELECT CASE WHEN b > {t1} THEN 'high' WHEN b IS NULL THEN 'null' ELSE 'low' END AS bucket, "
                f"count(*) FROM g GROUP BY CASE WHEN b > {t1} THEN 'high' WHEN b IS NULL THEN 'null' ELSE 'low' END"
            ),
        ),
        ("inner_join", one(f"SELECT g.a, h.v FROM g JOIN h ON h.kid = g.a WHERE h.v > {t2}")),
        ("left_join", one(f"SELECT g.a, h.id FROM g LEFT JOIN h ON h.kid = g.a AND h.v < {t1}")),
        ("join_agg", one("SELECT h.kid, count(*), sum(h.v), avg(g.b) FROM h JOIN g ON g.a = h.kid GROUP BY h.kid")),
        ("subquery", one(f"SELECT a, b FROM (SELECT a, b FROM g WHERE a > {m}) AS s WHERE b < {t2}")),
        ("union_all", one("SELECT a FROM g UNION ALL SELECT kid FROM h")),
        ("union", one("SELECT a FROM g UNION SELECT kid FROM h")),
        ("except", one("SELECT a FROM g EXCEPT SELECT kid FROM h")),
        ("intersect", one("SELECT a FROM g INTERSECT SELECT kid FROM h")),
        ("in_subquery", one(f"SELECT a FROM g WHERE a IN (SELECT kid FROM h WHERE v > {t2})")),
        ("exists_subquery", one(f"SELECT a FROM g WHERE EXISTS (SELECT 1 FROM h WHERE h.kid = g.a AND h.v > {t1})")),
        ("string_funcs", one("SELECT upper(c), lower(c), length(c), c || '!' FROM g")),
        ("math_funcs", one("SELECT abs(b), floor(b), ceil(b), sign(b), sqrt(abs(b)) FROM g")),
        ("null_rows", one("SELECT a, b, c FROM g WHERE b IS NULL OR c IS NULL")),
        ("coalesce", one("SELECT coalesce(c, 'none'), count(*) FROM g GROUP BY coalesce(c, 'none')")),
        ("limit_offset", one(f"SELECT a, b, c FROM g WHERE a IS NOT NULL AND b IS NOT NULL AND c IS NOT NULL ORDER BY a, b, c LIMIT {n} OFFSET {off}")),
        ("arith", one("SELECT a * 2 + 1, a - 3, a % 5 FROM g")),
        ("global_agg", one("SELECT sum(a), avg(a), min(a), max(a), sum(a * b) FROM g")),
        ("join_count", one("SELECT count(*) FROM g JOIN h ON g.a = h.kid")),
        ("window_row_number", one("SELECT id, kid, row_number() OVER (ORDER BY id) FROM h")),
        ("grouping_sets", one("SELECT a, c, count(*) FROM g GROUP BY GROUPING SETS ((a), (c), ())")),
    ]
