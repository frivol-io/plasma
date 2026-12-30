SELECT name, count(DISTINCT id) AS ids, sum(price) FILTER (WHERE ok) AS total FROM t GROUP BY name HAVING count(*) > 1
