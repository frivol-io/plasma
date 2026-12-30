SELECT CASE WHEN id > 5 THEN 'big' ELSE 'small' END AS size, CAST(id AS text), CAST(price AS float8) FROM t
