EXPLAIN WITH RECURSIVE reach(id) AS (SELECT id FROM t WHERE name = 'a' UNION SELECT u.y FROM u JOIN reach ON u.id = reach.id) SELECT reach.id FROM reach;
