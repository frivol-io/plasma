SELECT ok, count(*), sum(price), count(DISTINCT name) FROM t GROUP BY ok
