EXPLAIN SELECT o_orderkey FROM orders WHERE extract(year FROM o_orderdate) = 1995 AND o_orderkey <= 600000
