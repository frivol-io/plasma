SELECT t.id, u.city FROM t JOIN u ON t.id = u.id WHERE u.city IS NOT NULL
