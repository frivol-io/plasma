SELECT name, upper(name) AS big FROM t WHERE name LIKE 'a%' AND ok OR id IN (1, 2, 3) OR price BETWEEN 1 AND 9
