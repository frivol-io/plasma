EXPLAIN SELECT t.name FROM t, u, t AS v WHERE t.id = v.id AND u.id = v.x;
