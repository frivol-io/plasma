EXPLAIN SELECT x, count(*), sum(id) FILTER (WHERE id > 0) FROM t GROUP BY x HAVING count(*) > 1;
