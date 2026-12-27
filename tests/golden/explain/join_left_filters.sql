EXPLAIN SELECT * FROM t LEFT JOIN u ON t.id = u.id AND t.x > 1 AND u.y > 2 WHERE t.x < 9 AND u.city = 'a';
