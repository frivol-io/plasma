EXPLAIN SELECT count(*) FROM (SELECT id FROM t WHERE x = 3) AS a JOIN (SELECT id FROM t WHERE x = 3) AS b ON a.id = b.id;
