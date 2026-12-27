EXPLAIN SELECT c.city, count(*) AS sales
FROM sales AS s JOIN customers AS c ON s.customer_id = c.id
WHERE s.price > 10 + 5
GROUP BY c.city
ORDER BY sales DESC
LIMIT 3;
