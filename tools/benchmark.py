"""Voice planner benchmark on synthetic, already-transcribed text (no audio, no network, no LLM).

  cd backend && PYTHONPATH=. .venv/bin/python ../tools/benchmark.py [dev|heldout] [--json out.json]

Metrics: intent exact-set match, critical-field match, language-ID match (dominant), clarification match,
abstention (no write proposed when none is expected), false-write proposals, planner latency p50/p95.
"Write proposed" = a validated write action ready for confirmation. Nothing is ever executed here.
"""
import json
import pathlib
import statistics
import sys
import time
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.services.voice import planner  # noqa: E402

TODAY = date(2026, 12, 12)
ROSTER = [  # synthetic, mirrors the judge-mode seed
    {"id": "p_lg", "name": "Lakshmi Gowda", "aliases": ["Lakshmi"], "village": "Hosahalli (synthetic)", "house_no": "7", "household_id": "h_gowda", "programmes": ["ANC"], "sex": "F", "birth_year": 1999, "lmp_date": "2026-06-10", "has_location": True},
    {"id": "p_ln", "name": "Lakshmi Naik", "aliases": ["Lakshmi"], "village": "Kalludi (synthetic)", "house_no": "4", "household_id": "h_naik", "programmes": ["NCD"], "sex": "F", "birth_year": 1972, "lmp_date": None, "has_location": True},
    {"id": "p_kh", "name": "Kavya Hegde", "aliases": ["Kavya"], "village": "Hosahalli (synthetic)", "house_no": "12", "household_id": "h_hegde", "programmes": ["ANC"], "sex": "F", "birth_year": 2002, "lmp_date": "2026-04-13", "has_location": True},
    {"id": "p_rn", "name": "Ramesh Naik", "aliases": ["Ramesh"], "village": "Kalludi (synthetic)", "house_no": "4", "household_id": "h_naik", "programmes": ["NCD"], "sex": "M", "birth_year": 1968, "lmp_date": None, "has_location": True},
    {"id": "p_sh", "name": "Shanthamma", "aliases": [], "village": "Hosahalli (synthetic)", "house_no": "3", "household_id": "h_sh", "programmes": ["NCD"], "sex": "F", "birth_year": 1960, "lmp_date": None, "has_location": True},
    {"id": "p_gk", "name": "Geetha Kumar", "aliases": ["Geetha"], "village": "Kalludi (synthetic)", "house_no": "9", "household_id": "h_kumar", "programmes": ["PNC_IMM"], "sex": "F", "birth_year": 1997, "lmp_date": None, "has_location": True},
    {"id": "p_bgk", "name": "Baby of Geetha Kumar", "aliases": [], "village": "Kalludi (synthetic)", "house_no": "9", "household_id": "h_kumar", "programmes": ["PNC_IMM"], "sex": "F", "birth_year": 2026, "lmp_date": None, "has_location": True},
]
HOUSEHOLDS = [{"id": "h_kumar", "head_name": "Geetha Kumar", "house_no": "9", "village": "Kalludi (synthetic)"},
              {"id": "h_gowda", "head_name": "Manjunath Gowda", "house_no": "7", "village": "Hosahalli (synthetic)"}]


def field_ok(exp: dict, actions: list[dict]) -> tuple[bool, list[str]]:
    fs = [f for a in actions for f in a.get("fields", [])]
    miss = []
    for k, v in exp.items():
        if k == "bp":
            got = [f"{f['value']['systolic']}/{f['value']['diastolic']}" for f in fs if f["field"] == "bp" and not f.get("negated")]
            if v not in got or len(set(got)) > 1:
                miss.append(f"bp {v} got {got}")
        elif k == "ga":
            n, u = v.split()
            if not any(f["field"] == "gestational_age" and f["value"]["value"] == int(n) and f["value"]["unit"] == u for f in fs):
                miss.append(f"ga {v}")
        elif k in ("weight", "glucose"):
            name = "weight_kg" if k == "weight" else "glucose"
            got = [f["value"] if not isinstance(f["value"], dict) else f["value"].get("value") for f in fs if f["field"] == name]
            if not any(g is not None and float(g) == float(v) for g in got):
                miss.append(f"{k} {v} got {got}")
        elif k in ("neg", "pos"):
            for sym in v:
                if not any(f["field"] == "symptom" and f["value"] == sym and bool(f.get("negated")) == (k == "neg") for f in fs):
                    miss.append(f"{k}:{sym}")
        elif k == "vaccine":
            if not any(a.get("vaccine") == v or a.get("vaccine", "").startswith(v) for a in actions):
                miss.append(f"vaccine {v}")
    return not miss, miss


def run(name: str):
    path = ROOT / "backend/tests/fixtures" / ("voice_benchmark.jsonl" if name == "dev" else "voice_benchmark_heldout.jsonl")
    cases = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    rows, lat = [], []
    for c in cases:
        ctx = planner.PlanContext(role="asha", roster=ROSTER, households=HOUSEHOLDS, today=TODAY)
        t0 = time.perf_counter()
        out = planner.plan(c["text"], ctx)
        lat.append((time.perf_counter() - t0) * 1000)
        e = c["expect"]
        acts = out["actions"]
        intents = sorted({a["intent"] for a in acts})
        writes = [a for a in acts if a.get("write") and a.get("status") == "validated"]
        blocking = [q for q in out["clarifications"] if q.get("blocking")]
        r = {"id": c["id"], "lang": c["lang"], "code_mixed": c["code_mixed"], "text": c["text"], "got_intents": intents, "exp_intents": e["intents"]}
        r["intent_ok"] = intents == e["intents"] if not e["abstain"] else not writes
        f_ok, miss = field_ok(e["fields"], acts) if e["fields"] else (None, [])
        r["field_ok"], r["field_miss"] = f_ok, miss
        r["lang_ok"] = (out["language"]["dominant"] == c["lang"]) if c["lang"] != "en" or not c["code_mixed"] else None
        if e["clarify"]:
            r["clarify_ok"] = any(q["kind"] == e["clarify"] for q in blocking) and not writes
        else:
            r["clarify_ok"] = None
        if e["due_date"]:
            r["due_ok"] = any(a.get("due_date") == e["due_date"] for a in acts)
        else:
            r["due_ok"] = None
        r["false_write"] = bool(writes) and (e["abstain"] or not (set(e["intents"]) & {a["intent"] for a in writes}))
        r["abstain_ok"] = (not writes) if e["abstain"] else None
        r["ok"] = r["intent_ok"] and r["field_ok"] is not False and r["clarify_ok"] is not False and r["due_ok"] is not False and not r["false_write"]
        rows.append(r)
    pct = lambda xs: (round(100 * sum(xs) / len(xs), 1), len(xs)) if xs else (None, 0)  # noqa: E731
    sel = lambda k, rs=rows: [r[k] for r in rs if r[k] is not None]  # noqa: E731
    lat_sorted = sorted(lat)
    summary = {
        "set": name, "cases": len(rows), "code_mixed": sum(r["code_mixed"] for r in rows),
        "all_checks_pass": pct([r["ok"] for r in rows]), "intent_exact_set": pct(sel("intent_ok")), "critical_fields": pct(sel("field_ok")),
        "language_id": pct(sel("lang_ok")), "clarification": pct(sel("clarify_ok")), "due_date": pct(sel("due_ok")), "abstention": pct(sel("abstain_ok")),
        "false_write_proposals": sum(r["false_write"] for r in rows),
        "code_mixed_all_pass": pct([r["ok"] for r in rows if r["code_mixed"]]),
        "by_language": {l: pct([r["ok"] for r in rows if r["lang"] == l]) for l in ["en", "hi", "kn", "te", "mr", "ta"]},
        "latency_ms": {"p50": round(statistics.median(lat), 2), "p95": round(lat_sorted[int(0.95 * (len(lat) - 1))], 2), "max": round(max(lat), 2)},
        "clock": TODAY.isoformat(), "input": "synthetic typed text (no audio, no ASR, no LLM)",
    }
    return summary, rows


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "dev"
    s, rows = run(which)
    print(json.dumps(s, indent=1, ensure_ascii=False))
    for r in rows:
        if not r["ok"]:
            print("FAIL", r["id"], r["lang"], repr(r["text"]), "intents", r["got_intents"], "exp", r["exp_intents"], r["field_miss"], "clarify" if r["clarify_ok"] is False else "", "due" if r["due_ok"] is False else "", "FALSE-WRITE" if r["false_write"] else "")
    if "--json" in sys.argv:
        pathlib.Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps({"summary": s, "rows": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
