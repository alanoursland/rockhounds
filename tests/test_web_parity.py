"""Cross-language differential parity tests: Python engine vs. browser JS evaluator.

Runs Node.js directly against `web/circuit_eval.js` on `web/dist/rocks.circuit.json`
and `web/dist/rocks.ui.json`, and checks that zero-evidence posteriors, all 11
field scenarios, hedged wrong-answer recovery, strict_survivors(), VOI rankings,
discriminators(), and counterfactuals() agree with Python `rockhounds.engine.Session`
within 1e-10.
"""
from __future__ import annotations

import json
import os
import subprocess

import pytest

from rockhounds.engine import DEFAULT_DIST, Session
from tests.test_rockhound import GRANITE_REST, SCENARIOS, WRONG_SHINE

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVAL_JS = os.path.join(REPO_ROOT, "web", "circuit_eval.js")
CIRCUIT_JSON = os.path.join(DEFAULT_DIST, "rocks.circuit.json")
UI_JSON = os.path.join(DEFAULT_DIST, "rocks.ui.json")

NODE_DRIVER = r"""
const fs = require("fs");
const path = process.argv[1];
const circuitPath = process.argv[2];
const uiPath = process.argv[3];
const { CompiledCircuit, Session } = require(path);

const circuit = new CompiledCircuit(JSON.parse(fs.readFileSync(circuitPath, "utf8")));
const ui = JSON.parse(fs.readFileSync(uiPath, "utf8"));

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const results = {};

for (const job of input.jobs) {
  const s = new Session(circuit, ui);
  for (const ans of job.answers) {
    if (ans.skip) {
      s.skip(ans.question);
    } else {
      s.answer(ans.question, ans.label, ans.confidence);
    }
  }
  const post = s.posterior();
  const entry = {
    posterior: Object.fromEntries(post.map((c) => [c.name, c.posterior])),
    strict_survivors: s.strictSurvivors(),
    contradicted: s.contradicted(),
  };
  if (job.voi) {
    entry.voi = s.valueOfInformation();
  }
  if (job.discriminators && post.length >= 2) {
    entry.discriminators = s.discriminators(post[0].name, post[1].name);
  }
  if (job.counterfactuals) {
    entry.counterfactuals = s.counterfactuals();
  }
  results[job.id] = entry;
}

process.stdout.write(JSON.stringify(results));
"""


def run_node_jobs(jobs: list[dict]) -> dict:
    proc = subprocess.run(
        ["node", "-e", NODE_DRIVER, EVAL_JS, CIRCUIT_JSON, UI_JSON],
        input=json.dumps({"jobs": jobs}),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"node exited {proc.returncode}:\n{proc.stderr}")
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def parity_bundle():
    if not os.path.exists(CIRCUIT_JSON):
        pytest.skip("run `python -m rockhounds.build` first")

    py_base = Session.load(DEFAULT_DIST)
    jobs = [
        {"id": "zero_evidence", "answers": [], "voi": True, "discriminators": True, "counterfactuals": False},
        {
            "id": "hedged_wrong_granite",
            "answers": (
                [{"question": WRONG_SHINE[0], "label": WRONG_SHINE[1], "confidence": "guessing"}]
                + [{"question": q, "label": lab, "confidence": "sure"} for q, lab in GRANITE_REST]
            ),
            "voi": True,
            "discriminators": True,
            "counterfactuals": True,
        },
        {
            "id": "clamped_wrong_granite",
            "answers": (
                [{"question": WRONG_SHINE[0], "label": WRONG_SHINE[1], "confidence": "certain"}]
                + [{"question": q, "label": lab, "confidence": "certain"} for q, lab in GRANITE_REST]
            ),
            "voi": False,
            "discriminators": False,
            "counterfactuals": False,
        },
        {
            "id": "contradicted_impossible",
            "answers": [
                {"question": "main_colour", "label": "Brassy gold, like metal", "confidence": "sure"},
                {"question": "hardness", "label": "My fingernail scratches it", "confidence": "sure"},
                {"question": "heft", "label": "Surprisingly light", "confidence": "sure"},
                {"question": "shine", "label": "Like polished metal", "confidence": "sure"},
            ],
            "voi": True,
            "discriminators": True,
            "counterfactuals": True,
        },
    ]

    for name, obs in SCENARIOS:
        jobs.append({
            "id": f"scenario_{name}",
            "answers": [{"question": q, "label": lab, "confidence": "sure"} for q, lab in obs],
            "voi": True,
            "discriminators": True,
            "counterfactuals": True,
        })

    js_results = run_node_jobs(jobs)
    return py_base, jobs, js_results


def _run_py(py_base: Session, job: dict) -> Session:
    s = py_base.fork([])
    for ans in job["answers"]:
        if ans.get("skip"):
            s.skip(ans["question"])
        else:
            s.answer(ans["question"], ans["label"], ans["confidence"])
    return s


def test_zero_evidence_parity(parity_bundle):
    py_base, jobs, js_results = parity_bundle
    job = next(j for j in jobs if j["id"] == "zero_evidence")
    py_s = _run_py(py_base, job)
    js_r = js_results["zero_evidence"]

    py_post = {c.name: c.posterior for c in py_s.posterior()}
    assert set(js_r["posterior"]) == set(py_post)
    for rock, val in py_post.items():
        assert js_r["posterior"][rock] == pytest.approx(val, abs=1e-10), rock

    py_voi = py_s.value_of_information()
    assert [r["question"] for r in js_r["voi"]] == [n for n, _, _ in py_voi]
    for js_item, (name, voi, vpc) in zip(js_r["voi"], py_voi):
        assert js_item["voi"] == pytest.approx(voi, abs=1e-10), name
        assert js_item["voiPerCost"] == pytest.approx(vpc, abs=1e-10), name


@pytest.mark.parametrize("name,_obs", SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_scenario_full_parity(parity_bundle, name, _obs):
    py_base, jobs, js_results = parity_bundle
    job_id = f"scenario_{name}"
    job = next(j for j in jobs if j["id"] == job_id)
    py_s = _run_py(py_base, job)
    js_r = js_results[job_id]

    py_post = {c.name: c.posterior for c in py_s.posterior()}
    assert set(js_r["posterior"]) == set(py_post)
    for rock, val in py_post.items():
        assert js_r["posterior"][rock] == pytest.approx(val, abs=1e-10), f"{name}/{rock}"

    assert set(js_r["strict_survivors"]) == set(py_s.strict_survivors())
    assert js_r["contradicted"] == py_s.contradicted()

    py_voi = py_s.value_of_information()
    assert len(js_r["voi"]) == len(py_voi)
    for js_item, (qname, voi, vpc) in zip(js_r["voi"], py_voi):
        assert js_item["question"] == qname
        assert js_item["voi"] == pytest.approx(voi, abs=1e-10)
        assert js_item["voiPerCost"] == pytest.approx(vpc, abs=1e-10)

    ranked = py_s.posterior()
    if len(ranked) >= 2:
        py_disc = py_s.discriminators(ranked[0].name, ranked[1].name)
        assert len(js_r["discriminators"]) == len(py_disc)
        for js_d, (qname, gap) in zip(js_r["discriminators"], py_disc):
            assert js_d["question"] == qname
            assert js_d["gap"] == pytest.approx(gap, abs=1e-10)

    py_cf = py_s.counterfactuals()
    js_cf = [(c["question"], c["alternative"], c["becomes"]) for c in js_r["counterfactuals"]]
    assert js_cf == py_cf


@pytest.mark.parametrize("job_id", ["hedged_wrong_granite", "clamped_wrong_granite", "contradicted_impossible"])
def test_edge_case_parity(parity_bundle, job_id):
    py_base, jobs, js_results = parity_bundle
    job = next(j for j in jobs if j["id"] == job_id)
    py_s = _run_py(py_base, job)
    js_r = js_results[job_id]

    py_post = {c.name: c.posterior for c in py_s.posterior()}
    assert set(js_r["posterior"]) == set(py_post)
    for rock, val in py_post.items():
        assert js_r["posterior"][rock] == pytest.approx(val, abs=1e-10), f"{job_id}/{rock}"

    assert set(js_r["strict_survivors"]) == set(py_s.strict_survivors())
    assert js_r["contradicted"] == py_s.contradicted()

    if job["counterfactuals"]:
        py_cf = py_s.counterfactuals()
        js_cf = [(c["question"], c["alternative"], c["becomes"]) for c in js_r["counterfactuals"]]
        assert js_cf == py_cf


def test_expanded_circuit_parity():
    expanded_dist = os.path.join(REPO_ROOT, "web", "dist_expanded")
    exp_circuit = os.path.join(expanded_dist, "rocks.circuit.json")
    exp_ui = os.path.join(expanded_dist, "rocks.ui.json")
    if not os.path.exists(exp_circuit):
        pytest.skip("expanded circuit not built")

    py_s = Session.load(expanded_dist)
    py_post = {c.name: c.posterior for c in py_s.posterior()}
    py_voi = py_s.value_of_information()

    with open(exp_ui, "r", encoding="utf-8") as fh:
        declared = json.load(fh)["declared_priors"]
    for rock, want in declared.items():
        assert py_post[rock] == pytest.approx(want, abs=1e-12), rock

    proc = subprocess.run(
        ["node", "-e", NODE_DRIVER, EVAL_JS, exp_circuit, exp_ui],
        input=json.dumps({"jobs": [{"id": "zero", "answers": [], "voi": True, "discriminators": False, "counterfactuals": False}]}),
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, proc.stderr
    js_r = json.loads(proc.stdout)["zero"]

    assert set(js_r["posterior"]) == set(py_post)
    for rock, val in py_post.items():
        assert js_r["posterior"][rock] == pytest.approx(val, abs=1e-10), rock

    assert [r["question"] for r in js_r["voi"]] == [n for n, _, _ in py_voi]
    for js_item, (qname, voi, vpc) in zip(js_r["voi"], py_voi):
        assert js_item["voi"] == pytest.approx(voi, abs=1e-10), qname
        assert js_item["voiPerCost"] == pytest.approx(vpc, abs=1e-10), qname
