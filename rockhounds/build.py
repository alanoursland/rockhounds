"""Authoring pipeline: character matrix -> compiled d-DNNF circuit + app asset.

This is the offline half of the offline/online split. It runs once on a
developer machine or in CI; the web app and CLI ship the two files it writes
and never compile anything at runtime.

    python -m rockhounds.build [--out web/dist]

Writes:
    <out>/rocks.circuit.json   the compiled weighted FD circuit
    <out>/rocks.ui.json        prompts, answer labels, question costs, and rock profiles
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import time
from typing import Dict, List, Optional, Sequence

import yaml

import modenexus as mn

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(REPO_ROOT, "data")
DEFAULT_OUT = os.path.join(REPO_ROOT, "web", "dist")

# hardness band -> half-open Mohs interval, matching characters.yaml boundaries
HARDNESS_BANDS = ["very_soft", "soft", "medium", "hard"]


def load(name: str, data_dir: str = DATA) -> dict:
    with open(os.path.join(data_dir, name), "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def extract_review_notes(rocks_yaml_path: str) -> Dict[str, List[str]]:
    """Parse `# check` review notes per top-level rock entry from rocks.yaml."""
    notes: Dict[str, List[str]] = {}
    if not os.path.exists(rocks_yaml_path):
        return notes
    current: Optional[str] = None
    with open(rocks_yaml_path, "r", encoding="utf-8") as fh:
        for line in fh:
            top_match = re.match(r"^([a-z0-9_]+):\s*(?:#.*)?$", line)
            if top_match:
                current = top_match.group(1)
                continue
            if current and "# check" in line:
                # Extract the comment portion for display
                parts = line.split("#", 1)
                note = parts[1].replace("# check", "").strip(" \t\r\n#-")
                if not note:
                    note = "Flagged for geological review"
                notes.setdefault(current, []).append(note)
    return notes


def contiguous_runs(indices: Sequence[int]) -> List[tuple]:
    """[0,1,2,4] -> [(0,2), (4,4)]"""
    out = []
    for i in sorted(set(indices)):
        if out and i == out[-1][1] + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return [tuple(r) for r in out]


def hardness_atom(var, boundaries: Sequence[float], bands: Sequence[str]):
    """An atom for 'hardness falls in any of these bands'.

    Bands are contiguous in practice, but a non-contiguous set is legal and
    becomes a disjunction of interval atoms.
    """
    idx = [HARDNESS_BANDS.index(b) for b in bands]
    parts = []
    for lo_i, hi_i in contiguous_runs(idx):
        parts.append(var.between(boundaries[lo_i], boundaries[hi_i + 1]))
    atom = parts[0]
    for p in parts[1:]:
        atom = atom | p
    return atom


def validate(characters: dict, rocks: dict) -> None:
    """Catch matrix errors here rather than as a confusing compile failure.

    This is the part that makes an LLM-drafted or community-contributed matrix
    safe to accept: every value is checked against the declared vocabulary
    before anything compiles.
    """
    problems = []
    for name, spec in rocks.items():
        if "prior" not in spec:
            problems.append(f"{name}: missing prior")
        for char, allowed in spec.items():
            if char == "prior":
                continue
            if char not in characters:
                problems.append(f"{name}: unknown character {char!r}")
                continue
            cspec = characters[char]
            if cspec.get("kind") == "quantized":
                bad = [v for v in allowed if v not in HARDNESS_BANDS]
                if bad:
                    problems.append(f"{name}.{char}: unknown bands {bad}")
            else:
                vocab = set(cspec["values"])
                bad = [v for v in allowed if v not in vocab]
                if bad:
                    problems.append(f"{name}.{char}: unknown values {bad}")
            if not allowed:
                problems.append(f"{name}.{char}: empty value list rules the rock out entirely")
    # a character no rock constrains is dead weight in the circuit
    for char in characters:
        if not any(char in spec for spec in rocks.values()):
            problems.append(f"character {char!r} is never constrained by any rock")
    if problems:
        raise SystemExit("matrix validation failed:\n  " + "\n  ".join(problems))


def breadth(characters: dict, spec: dict) -> float:
    """How many character-value combinations this entry permits.

    Constraints are value *sets*, and the model gives every permitted value the
    same weight, so an entry's mass on an unanswered character is proportional
    to how many values it allows. Left alone, that means a loosely written entry
    outranks a carefully written one for reasons that have nothing to do with
    the rock -- measured at up to 6x its declared prior on this matrix, with a
    300x spread across entries.

    The distortion is exactly this product, so dividing it out of the prior
    cancels it: with no observations the posterior then equals the declared
    prior, which is the contract the matrix author expects.
    """
    prod = 1.0
    for char, cspec in characters.items():
        total = len(HARDNESS_BANDS) if cspec.get("kind") == "quantized" else len(cspec["values"])
        allowed = spec.get(char)
        prod *= float(total if allowed is None else len(allowed))
    return prod


def build(characters: dict, rocks: dict):
    names = sorted(rocks)
    priors = [float(rocks[n]["prior"]) / breadth(characters, rocks[n]) for n in names]

    sm = mn.SystemModel()
    rock = sm.mode("rock", names, priors)

    vars_: Dict[str, object] = {}
    for char, spec in characters.items():
        if spec.get("kind") == "quantized":
            vars_[char] = sm.quantized(char, spec["boundaries"])
        else:
            vars_[char] = sm.finite(char, list(spec["values"]))

    constraints = 0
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
            constraints += 1

    t0 = time.perf_counter()
    compiled = sm.compile()
    elapsed = time.perf_counter() - t0
    return compiled, names, constraints, elapsed


def ui_asset(
    characters: dict,
    rocks: dict,
    review_notes: Optional[Dict[str, List[str]]] = None,
) -> dict:
    """Everything the front end needs that isn't in the circuit."""
    review_notes = review_notes or {}
    questions = {}
    for char, spec in characters.items():
        if spec.get("kind") == "quantized":
            options = [{"label": o["label"], "value": o["value"]} for o in spec["options"]]
        else:
            options = [{"label": lab, "value": val} for val, lab in spec["values"].items()]
        questions[char] = {
            "prompt": spec["prompt"],
            "cost": spec.get("cost", 1),
            "kind": spec.get("kind", "finite"),
            "options": options,
        }

    total = math.fsum(float(r["prior"]) for r in rocks.values())
    profiles = {}
    for name in sorted(rocks):
        spec = rocks[name]
        traits = {}
        for char in characters:
            if char in spec:
                traits[char] = list(spec[char])
        entry = {
            "prior": float(spec["prior"]),
            "traits": traits,
        }
        notes = review_notes.get(name)
        if notes:
            entry["review_notes"] = notes
        profiles[name] = entry

    return {
        "questions": questions,
        "taxa": sorted(rocks),
        "hardness_bands": HARDNESS_BANDS,
        # shipped so the app can verify the breadth correction survived the
        # round trip: with no observations the posterior must equal these
        "declared_priors": {n: float(r["prior"]) / total for n, r in sorted(rocks.items())},
        "profiles": profiles,
    }


def main(argv: Optional[Sequence[str]] = None) -> None:
    ap = argparse.ArgumentParser(description="Compile rockhounds YAML matrix to d-DNNF assets.")
    ap.add_argument("--data", default=DATA, help="Directory containing characters.yaml and rocks.yaml")
    ap.add_argument("--out", default=DEFAULT_OUT, help="Output directory for compiled JSON assets")
    args = ap.parse_args(argv)

    characters = load("characters.yaml", args.data)
    rocks = load("rocks.yaml", args.data)
    validate(characters, rocks)
    review_notes = extract_review_notes(os.path.join(args.data, "rocks.yaml"))

    compiled, names, constraints, elapsed = build(characters, rocks)
    stats = compiled.circuit.stats()

    os.makedirs(args.out, exist_ok=True)
    circuit_path = os.path.join(args.out, "rocks.circuit.json")
    ui_path = os.path.join(args.out, "rocks.ui.json")
    compiled.save(circuit_path)
    with open(ui_path, "w", encoding="utf-8") as fh:
        json.dump(ui_asset(characters, rocks, review_notes=review_notes), fh, separators=(",", ":"))

    print("taxa            : %d" % len(names))
    print("characters      : %d" % len(characters))
    print("constraints     : %d" % constraints)
    print("compile time    : %.3f s" % elapsed)
    print("circuit nodes   : %d  edges: %d" % (stats["nodes"], compiled.circuit.num_edges))
    print("weight slots    : %d" % compiled.circuit.num_weight_slots)
    print("circuit asset   : %s (%.1f KB)"
          % (circuit_path, os.path.getsize(circuit_path) / 1024))
    print("ui asset        : %s (%.1f KB)"
          % (ui_path, os.path.getsize(ui_path) / 1024))


if __name__ == "__main__":
    main()
