EXPLAIN SELECT t.name, u.city FROM t, u WHERE t.id = u.id AND (t.x = 1 AND u.y = 2 OR t.x = 3 AND u.y = 4);
