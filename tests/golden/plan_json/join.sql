SELECT t.id, u.city FROM t JOIN u ON t.id = u.id WHERE EXISTS (SELECT 1 FROM u WHERE u.id = t.id)
