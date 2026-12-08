"""Reproducibly compute all empirical metrics and tables for paper/paper.md.

Reads data/characters.yaml, data/rocks.yaml, and web/dist/rocks.{circuit,ui}.json,
measures Python and Node.js evaluation latencies, compares unnormalized vs.
breadth-normalized zero-evidence posteriors, compares clamped vs. hedged granite
recovery under a wrong lustre report, and compares raw VOI vs. cost-weighted VOI.

Run from the repository root:
    python paper/make_tables.py
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import modenexus as mn

from rockhounds.build import HARDNESS_BANDS, breadth, build, hardness_atom, load, validate
from rockhounds.engine import DEFAULT_DIST, Session

CIRCUIT_PATH = os.path.join(DEFAULT_DIST, "rocks.circuit.json")
UI_PATH = os.path.join(DEFAULT_DIST, "rocks.ui.json")
EVAL_JS = os.path.join(REPO_ROOT, "web", "circuit_eval.js")


def build_unnormalized(characters: dict, rocks: dict):
    """Compile the identical character matrix WITHOUT breadth prior normalization."""
    names = sorted(rocks)
    priors = [float(rocks[n]["prior"]) for n in names]

    sm = mn.SystemModel()
    rock = sm.mode("rock", names, priors)

    vars_ = {}
    for char, spec in characters.items():
        if spec.get("kind") == "quantized":
            vars_[char] = sm.quantized(char, spec["boundaries"])
        else:
            vars_[char] = sm.finite(char, list(spec["values"]))

    for name in names:
        spec = rocks[name]
        is_this = rock == name
        for char, allowed in spec.items():
            if char == "prior":
                continue
            var = vars_[char]
            if characters[char].get("kind") == "quantized":
                atom = hardness_atom(var, characters[char]["boundaries"], allowed)
            else:
                atom = var.in_(list(allowed))
            sm.add(is_this >> atom)

    return sm.compile()


def measure_js_timings() -> dict:
    driver = r"""
const fs = require("fs");
const { performance } = require("perf_hooks");
const { CompiledCircuit, Session } = require(process.argv[1]);
const circuitJson = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const uiJson = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));

const circuit = new CompiledCircuit(circuitJson);
const session = new Session(circuit, uiJson);

// Warm up V8 JIT
for (let i = 0; i < 50; i++) {
  session.posterior();
  session.valueOfInformation();
}

const N_POST = 1000;
const t0 = performance.now();
for (let i = 0; i < N_POST; i++) session.posterior();
const postMs = (performance.now() - t0) / N_POST;

const N_VOI = 200;
const t1 = performance.now();
for (let i = 0; i < N_VOI; i++) session.valueOfInformation();
const voiMs = (performance.now() - t1) / N_VOI;

process.stdout.write(JSON.stringify({ post_ms: postMs, voi_ms: voiMs }));
"""
    proc = subprocess.run(
        ["node", "-e", driver, EVAL_JS, CIRCUIT_PATH, UI_PATH],
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(proc.stdout)


def main() -> None:
    characters = load("characters.yaml")
    rocks = load("rocks.yaml")
    validate(characters, rocks)

    # 1. Compile metrics (average of 5 runs for stable timing)
    compile_times = []
    for _ in range(5):
        compiled, names, constraints, elapsed = build(characters, rocks)
        compile_times.append(elapsed)
    median_compile_ms = sorted(compile_times)[len(compile_times) // 2] * 1000.0
    stats = compiled.circuit.stats()

    # Load shipped assets and measure Python timings
    t_load0 = time.perf_counter()
    session = Session.load(DEFAULT_DIST)
    cold_load_ms = (time.perf_counter() - t_load0) * 1000.0

    # Warm up
    session.posterior()
    session.value_of_information()

    n_post = 50
    t0 = time.perf_counter()
    for _ in range(n_post):
        session.posterior()
    py_post_ms = (time.perf_counter() - t0) * 1000.0 / n_post

    n_voi = 10
    t1 = time.perf_counter()
    for _ in range(n_voi):
        session.value_of_information()
    py_voi_ms = (time.perf_counter() - t1) * 1000.0 / n_voi

    js_timings = measure_js_timings()

    circuit_bytes = os.path.getsize(CIRCUIT_PATH)
    ui_bytes = os.path.getsize(UI_PATH)

    # 2. Breadth-induced prior distortion
    unnorm = build_unnormalized(characters, rocks)
    lw_unnorm = unnorm.log_weights_for({})
    ranked_unnorm = unnorm.ranked_map(lw_unnorm, None)
    unnorm_mass = {m["rock"]: math.exp(-c) for c, m in ranked_unnorm}
    unnorm_total = math.fsum(unnorm_mass.values())
    unnorm_post = {k: v / unnorm_total for k, v in unnorm_mass.items()}

    with open(UI_PATH, "r", encoding="utf-8") as fh:
        declared = json.load(fh)["declared_priors"]

    norm_post = {c.name: c.posterior for c in session.posterior()}
    max_norm_err = max(abs(norm_post[k] - declared[k]) for k in declared)

    distortion_rows = []
    for name in sorted(rocks):
        b = breadth(characters, rocks[name])
        pi = declared[name]
        p_un = unnorm_post[name]
        ratio = p_un / pi
        distortion_rows.append((name, pi, b, p_un, ratio, norm_post[name]))
    distortion_rows.sort(key=lambda r: -r[4])

    spread = distortion_rows[0][4] / distortion_rows[-1][4]

    # 3. Hedged vs. clamped wrong lustre report on pink granite
    wrong_shine = ("shine", "Like polished metal")
    granite_rest = [
        ("appearance", "Speckled -- you can see separate grains of different colours"),
        ("main_colour", "Pink"),
        ("hardness", "Nothing marks it, and it scratches glass"),
        ("broken_edge", "Rough and blocky, no pattern"),
    ]
    hedge_rows = []
    for conf in ("certain", "sure", "probably", "guessing"):
        s = session.fork([])
        s.answer(*wrong_shine, confidence=conf)
        other_conf = "certain" if conf == "certain" else "sure"
        for q, lab in granite_rest:
            s.answer(q, lab, other_conf)
        ranked = s.posterior()
        post_map = {c.name: c.posterior for c in ranked}
        top_name = ranked[0].name if ranked else "(none)"
        top_p = ranked[0].posterior if ranked else 0.0
        hedge_rows.append((conf, post_map.get("granite", 0.0), top_name, top_p, s.contradicted()))

    # 4. Raw VOI vs. cost-weighted VOI ordering at zero evidence
    voi_all = session.value_of_information()
    by_raw = sorted(voi_all, key=lambda t: -t[1])
    raw_rank = {n: i + 1 for i, (n, _, _) in enumerate(by_raw)}
    cost_rank = {n: i + 1 for i, (n, _, _) in enumerate(voi_all)}

    summary = {
        "modenexus_version": mn.__version__,
        "taxa": len(names),
        "characters": len(characters),
        "constraints": constraints,
        "compile_ms": round(median_compile_ms, 2),
        "nodes": stats["nodes"],
        "edges": compiled.circuit.num_edges,
        "weight_slots": compiled.circuit.num_weight_slots,
        "circuit_kb": round(circuit_bytes / 1024.0, 2),
        "ui_kb": round(ui_bytes / 1024.0, 2),
        "total_kb": round((circuit_bytes + ui_bytes) / 1024.0, 2),
        "cold_load_ms": round(cold_load_ms, 2),
        "py_post_ms": round(py_post_ms, 3),
        "py_voi_ms": round(py_voi_ms, 2),
        "js_post_ms": round(js_timings["post_ms"], 4),
        "js_voi_ms": round(js_timings["voi_ms"], 3),
        "max_norm_err": max_norm_err,
        "distortion_spread": round(spread, 1),
    }

    print("=== ARTIFACT & LATENCY SUMMARY ===")
    print(json.dumps(summary, indent=2))

    print("\n=== TABLE: BREADTH DISTORTION (TOP 5 AND BOTTOM 5) ===")
    print("| Taxon | Declared prior pi(r) | Breadth B(r) | Unnormalized P(r | empty) | Distortion ratio | Normalized P(r | empty) |")
    print("|---|---:|---:|---:|---:|---:|")
    selected = distortion_rows[:5] + distortion_rows[-5:]
    for name, pi, b, p_un, ratio, p_norm in selected:
        print(f"| `{name}` | {pi:.4f} | {int(b):,} | {p_un:.4f} | {ratio:.2f}x | {p_norm:.4f} |")

    print("\n=== TABLE: HEDGED VS CLAMPED WRONG LUSTRE ON GRANITE ===")
    print("| Lustre confidence | P(granite) | Top match | Top P | Strict contradiction |")
    print("|---|---:|---|---:|---|")
    for conf, pg, top_n, top_p, contra in hedge_rows:
        print(f"| `{conf}` | {pg:.4f} | `{top_n}` | {top_p:.4f} | {contra} |")

    print("\n=== TABLE: RAW VOI VS COST-WEIGHTED VOI (ZERO EVIDENCE) ===")
    print("| Character | Cost | Raw VOI (nats) | VOI / cost | Raw rank | Cost-weighted rank |")
    print("|---|---:|---:|---:|---:|---:|")
    for name, voi, vpc in voi_all:
        cost = int(session.questions[name].cost)
        print(f"| `{name}` | {cost} | {voi:.4f} | {vpc:.4f} | {raw_rank[name]} | {cost_rank[name]} |")


if __name__ == "__main__":
    main()
