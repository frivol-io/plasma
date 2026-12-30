EXPLAIN ANALYZE SELECT id % 2 AS parity, count(*) AS n, sum(x) AS total FROM t GROUP BY id % 2;
