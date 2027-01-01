# EXPLAIN as JSON

For tools that read plans, `EXPLAIN` can return JSON:

```sql
EXPLAIN (FORMAT JSON) SELECT id FROM t WHERE x > 20
EXPLAIN (ANALYZE, FORMAT JSON) SELECT id FROM t WHERE x > 20
```

From Python, use `LazyFrame.explain(format="json")`:

```{doctest}
>>> import json
>>> import plasma as pm
>>> lf = pm.DataFrame({"qty": [2, 5, 3]}).lazy().filter(pm.col("qty") > 2)
>>> doc = json.loads(lf.explain(analyze=True, format="json"))
>>> doc["version"]
2
>>> print(doc["parts"][0]["title"])
Logical plan
>>> print(doc["parts"][0]["text"])
Filter t.qty > CAST(2 AS bigint)
  Scan frame_src (qty)
>>> doc["execution"]["rows"]
2
>>> [pipeline] = doc["execution"]["pipelines"]
>>> for step in pipeline["operators"]:
...     print(step["rows"], step["operator"][:20])
3 Scan frame_src (qty)
2 Filter t.qty > CAST(
2 Result
```

## Fields

| Field | Meaning |
|---|---|
| `version` | The version of the format, now 2 |
| `parts` | The logical, optimized and physical plan, each with a `title` and a `text`. A part called `Note` says when the optimizer stopped early |
| `execution` | What the run produced. Only there with `ANALYZE` |
| `execution.rows` | The number of rows in the result |
| `execution.spilled_bytes` | The bytes written to temporary files |
| `execution.scans` | What each scan of a Parquet file read and skipped |
| `execution.pipelines` | What each pipeline did, and the rows and time of its steps, from the source to the last step. Times are in nanoseconds |

If Plasma cannot plan the query, the `text` of the part that failed starts with `Error:`. The query then does
not run, and `execution` is left out.

Check `version` before you read the rest: it goes up when the fields change. The plans inside `text` are meant
for people, and their wording can change in any release.

## Schema

This is the [JSON Schema](https://json-schema.org) of version 2. Plasma's tests check its output against it.

```{literalinclude} explain-v2.schema.json
:language: json
```
