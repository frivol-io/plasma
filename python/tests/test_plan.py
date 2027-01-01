import json
import os
from pathlib import Path

import pytest

import plasma as pm

GOLDEN = Path(__file__).resolve().parents[2] / "tests" / "golden" / "plan_view"


def golden_plan(**changes):
    return pm.Plan(json.loads((GOLDEN / "plan.json").read_text()) | changes)


def check(name, got):
    if os.environ.get("UPDATE_GOLDEN") and not os.environ.get("CI"):
        (GOLDEN / name).write_text(got)
    assert got == (GOLDEN / name).read_text()


def lazy_orders():
    return pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]}).lazy().filter(pm.col("qty") > 2)


def test_the_notebook_view_is_as_reviewed():
    html = golden_plan()._repr_html_()
    assert "<b>'" not in html
    check("plan.html", html + "\n")


def test_the_trace_is_as_reviewed(tmp_path):
    golden_plan().write_trace(tmp_path / "trace.json")
    check("trace.json", (tmp_path / "trace.json").read_text())


def test_steps_fill_their_pipeline_and_do_not_overlap(tmp_path):
    plan = lazy_orders().join(lazy_orders(), on="city").sort(pm.col("city")).plan(analyze=True)
    plan.write_trace(tmp_path / "trace.json")
    events = [e for e in json.loads((tmp_path / "trace.json").read_text())["traceEvents"] if e["ph"] == "X"]
    pipelines = [e for e in events if e["tid"] == 1]
    steps = [e for e in events if e["tid"] == 2]
    assert len(pipelines) == len(plan.data["execution"]["pipelines"]) > 1
    for track in (pipelines, steps):
        for a, b in zip(track, track[1:]):
            assert a["ts"] + a["dur"] == pytest.approx(b["ts"], abs=0.002)
    assert steps[-1]["ts"] + steps[-1]["dur"] == pytest.approx(pipelines[-1]["ts"] + pipelines[-1]["dur"], abs=0.002)


def test_a_plan_that_did_not_run_shows_the_physical_plan_and_has_no_trace(tmp_path):
    plan = lazy_orders().plan()
    html = plan._repr_html_()
    assert "<details open><summary>Physical plan</summary>" in html
    assert html.count("<details open>") == 1 and "<table" not in html
    with pytest.raises(ValueError, match=r"use plan\(analyze=True\)"):
        plan.write_trace(tmp_path / "trace.json")
    assert not (tmp_path / "trace.json").exists()


def test_a_query_that_plasma_refused_says_why(tmp_path):
    plan = pm.Plan({"version": 2, "parts": [{"title": "Physical plan", "text": "Error: no kernel for x"}]})
    assert "<details open>" in plan._repr_html_()
    with pytest.raises(ValueError, match="Physical plan: Error: no kernel for x"):
        plan.write_trace(tmp_path / "trace.json")


def test_planning_does_not_use_the_frame_up():
    lf = lazy_orders()
    assert repr(lf.plan()) == "Plan: not run"
    assert repr(lf.plan(analyze=True)).startswith("Plan: 2 rows in ")
    assert lf.collect().to_pylist() == [{"city": "Lima", "qty": 5}, {"city": "Oslo", "qty": 3}]
    with pytest.raises(TypeError, match="use True or False"):
        lf.plan(analyze="yes")
