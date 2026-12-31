EXPLAIN SELECT t.name, u.city FROM t JOIN u ON t.id = u.id AND t.x < u.y;
