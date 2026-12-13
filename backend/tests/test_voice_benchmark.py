"""Regression guard: the deterministic planner on the synthetic development benchmark (tools/benchmark.py).
The held-out set is NOT asserted here; it is run once and reported in docs/TEST_REPORT.md."""
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location("bench", pathlib.Path(__file__).resolve().parents[2] / "tools/benchmark.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_dev_benchmark_floor():
    s, rows = bench.run("dev")
    assert s["cases"] >= 120 and s["code_mixed"] >= 60
    assert s["false_write_proposals"] == 0
    assert s["abstention"][0] == 100.0
    assert s["all_checks_pass"][0] >= 95.0, [r for r in rows if not r["ok"]]


def test_baby_of_mother_resolves_to_child_record():
    from app.services.voice import planner

    for text in ("Was Penta given to Baby of Geetha Kumar?", "Geetha Kumar's baby Penta 1 given", "Geetha Kumar magu ge Penta 1 kottidini"):
        out = planner.plan(text, planner.PlanContext(role="asha", roster=bench.ROSTER, households=bench.HOUSEHOLDS, today=bench.TODAY))
        assert {a.get("patient_name") for a in out["actions"]} == {"Baby of Geetha Kumar"}, (text, out["actions"])
