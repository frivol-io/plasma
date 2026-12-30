import json

import pytest

import plasma as pm

orders = {"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]}


def lazy_orders():
    return pm.DataFrame(orders).lazy().filter(pm.col("qty") > 2)


def test_explain_text_has_the_three_parts():
    text = lazy_orders().explain()
    assert text.startswith("Logical plan\n")
    assert "\nOptimized plan\n" in text
    assert "\nPhysical plan\n" in text
    assert "  Filter t.qty > CAST(2 AS bigint)\n" in text
    assert text.endswith("    Result\n")


def test_explain_matches_sql_explain_shape():
    # the same sections and the same lines the SQL EXPLAIN golden files show
    text = lazy_orders().explain()
    lines = text.splitlines()
    assert lines[0] == "Logical plan"
    assert lines[-1] == "    Result"
    sections = [line for line in lines if line and not line.startswith(" ")]
    assert sections == ["Logical plan", "Optimized plan", "Physical plan"]


def test_explain_json_is_versioned_and_has_the_same_parts():
    lf = lazy_orders()
    text = lf.explain()
    doc = json.loads(lf.explain(format="json"))
    assert doc["version"] == 1
    assert [p["title"] for p in doc["parts"]] == ["Logical plan", "Optimized plan", "Physical plan"]
    for part in doc["parts"]:
        for line in part["text"].split("\n"):
            assert line == "" or f"  {line}\n" in text or line in text


def test_explain_analyze_runs_the_query_and_reports_it():
    lf = lazy_orders()
    text = lf.explain()
    analyzed = lf.explain(analyze=True)
    assert analyzed.startswith(text)
    assert "\nExecution\n  Result rows: 2\n  Spilled bytes: 0\n" in analyzed
    doc = json.loads(lf.explain(analyze=True, format="json"))
    assert doc["version"] == 1
    assert doc["execution"]["rows"] == 2
    assert doc["execution"]["spilled_bytes"] == 0
    assert [p["title"] for p in doc["parts"]] == ["Logical plan", "Optimized plan", "Physical plan"]


def test_explain_does_not_use_up_the_frame():
    lf = lazy_orders()
    lf.explain()
    lf.explain(analyze=True)
    assert lf.collect().to_pylist() == [{"city": "Lima", "qty": 5}, {"city": "Oslo", "qty": 3}]


def test_explain_of_a_file_scan_shows_what_the_scan_read():
    import tempfile
    import os

    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
        _ = f.write("city,qty\nOslo,2\nLima,5\nOslo,3\n")
        path = f.name
    try:
        lf = pm.scan_csv(path).filter(pm.col("qty") > 2)
        analyzed = lf.explain(analyze=True)
        assert "Result rows: 2" in analyzed
        # a CSV file is read whole, so no scan of a file reports skips; a Parquet file does
        assert "Scan pipeline" not in analyzed
        out = path + ".parquet"
        pm.write_parquet(pm.read_csv(path), out)
        try:
            panalyzed = pm.scan_parquet(out).filter(pm.col("qty") > 2).explain(analyze=True)
            assert "Scan pipeline 1: values read " in panalyzed
            doc = json.loads(pm.scan_parquet(out).filter(pm.col("qty") > 2).explain(analyze=True, format="json"))
            assert doc["execution"]["scans"][0]["pipeline"] == 1
            assert doc["execution"]["scans"][0]["values_read"] > 0
        finally:
            os.unlink(out)
    finally:
        os.unlink(path)


def test_explain_rejects_a_bad_format():
    with pytest.raises(ValueError, match="'text' or 'json'"):
        lazy_orders().explain(format="yaml")


def test_explain_rejects_a_non_bool_analyze():
    with pytest.raises(TypeError, match="True or False"):
        lazy_orders().explain(analyze="yes")


def test_explain_of_an_unknown_column_is_a_sql_error():
    with pytest.raises(pm.SqlError, match="nope"):
        pm.DataFrame(orders).lazy().filter(pm.col("nope") > 1).explain()
