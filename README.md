# Rockhounds

**Try it live (works offline once loaded):** [alanoursland.github.io/rockhounds](https://alanoursland.github.io/rockhounds/)

Rockhounds is a zero-backend, offline-first field guide for identifying common rocks and minerals outdoors using only what you have in your pockets: eyes, hands, a fingernail, a coin, a steel key, glass, and a phone compass.

It is also a complete reference application for [`modenexus`](https://github.com/alanoursland/modenexus), showing how a declarative domain model can be compiled offline once into a 7.75 KB probabilistic circuit and evaluated directly in a browser or CLI in tens of microseconds, with no server, no solver runtime, and no approximation.

## What the App Does

- **Recovers from misread traits:** Outdoor lighting makes lustre and colour easy to misjudge. Instead of eliminating a rock permanently like a dichotomous key, every observation carries a confidence level (`certain`, `sure`, `probably`, `guessing`) and enters as soft likelihood evidence. Only physical scratch tests and `certain` answers clamp strictly.
- **Asks easy questions first:** Unanswered traits are ranked by expected information gain per unit of effort (`VOI / cost`), so zero-effort visual questions come before pocket scratch tests or checking a compass.
- **Flags contradictions directly:** Alongside the hedged posterior ranking, the engine checks whether any rock in the catalog matches every observation strictly. When none do, it tells you that an observation is likely off or the specimen is outside the starter list.
- **Explains its reasoning:** Shows which unanswered test best separates the top two candidates (`discriminators`) and which single answer change would flip the top match (`counterfactuals`).
- **Runs completely offline:** Installable as a Progressive Web App (PWA) for backcountry use with zero cell coverage, zero ads, and zero tracking.

## Under the Hood: Compiling a Domain Model with `modenexus`

Instead of hand-coding decision trees or shipping a probabilistic inference server, Rockhounds splits the work into two stages:

1. **Offline compile (Python + `modenexus`):** [rockhounds/build.py](rockhounds/build.py) validates `data/rocks.yaml` against `data/characters.yaml`, applies combinatorial breadth normalization to preserve declared priors, and compiles the character matrix into a smooth finite-domain d-DNNF circuit:

```python
import modenexus as mn

sm = mn.SystemModel()
rock = sm.mode("rock", names, breadth_normalized_priors)
hardness = sm.quantized("hardness", [1.0, 2.5, 3.5, 5.5, 10.0])
shine = sm.finite("shine", ["metallic", "glassy", "dull_earthy", "pearly_silky", "waxy_greasy"])

for name, spec in rocks.items():
    sm.add((rock == name) >> shine.in_(spec["shine"]))
    ...

compiled = sm.compile()
compiled.save("web/dist/rocks.circuit.json")
```

2. **Online evaluate (Browser JS or Python):** [web/circuit_eval.js](web/circuit_eval.js) loads the static JSON circuit and computes all 38 exact posteriors simultaneously with a two-pass log-space differential sweep (zero external dependencies). A Node.js-vs-Python parity suite ([tests/test_web_parity.py](tests/test_web_parity.py)) verifies that browser posteriors, VOI rankings, discriminators, strict survivors, and counterfactuals match Python `modenexus` to `1e-10`.

| Metric | Measured Value (`modenexus 0.3.0`) |
|---|---:|
| Knowledge base | 38 taxa, 10 field traits, 339 constraints |
| Offline compile time | 18.9 ms |
| Compiled circuit | 200 nodes, 664 edges, 89 weight slots |
| Shipped circuit JSON | 7.75 KB (`+ 18.4 KB` UI labels & rock profiles) |
| Browser posterior update (2-pass sweep) | 0.021 ms |
| Browser full VOI (all remaining questions) | 0.77 ms |
| Zero-evidence prior recovery error | $4.2 \times 10^{-17}$ |

Nothing in this architecture is specific to geology. The same offline-compile / static-circuit pattern applies to any finite-domain identification or diagnostic problem (botanical and mycological keys, equipment fault triage, field checklists) where exact uncertainty, active questioning, and offline reliability matter.

## Quickstart

```bash
python -m venv .venv
# Activate .venv, then install dependencies:
pip install "modenexus>=0.3.0" "pyyaml>=6.0" "pytest>=7.0"

# 1. Compile YAML matrix -> web/dist/rocks.{circuit,ui}.json
python -m rockhounds.build

# 2. Run the scripted CLI demo (pink granite with a wrong hedged lustre guess)
python -m rockhounds.identify --demo

# 3. Run the interactive CLI (with information gain trace)
python -m rockhounds.identify --trace

# 4. Run all 54 Python + Node.js browser parity tests
python -m pytest -q

# 5. Preview the offline PWA locally
python -m http.server --directory web 8000
```

## Repository Layout

```text
rockhounds/
├── data/
│   ├── characters.yaml        # 10 field-testable traits, Mohs scratch bands, effort costs
│   └── rocks.yaml             # 38-taxon character matrix and relative encounter priors
├── rockhounds/                # Offline modenexus compiler & Python reference engine
│   ├── build.py               # YAML validator, breadth-prior normalizer, d-DNNF compiler
│   ├── engine.py              # Soft evidence, cost-weighted VOI, discriminators, counterfactuals
│   └── identify.py            # Interactive CLI & scripted demo
├── web/                       # Zero-backend static GitHub Pages app & offline PWA
│   ├── index.html
│   ├── styles.css
│   ├── circuit_eval.js        # 2-pass log-space differential evaluator (parity-tested to 1e-10)
│   ├── app.js                 # Guided VOI UI, jump-to-trait pills, catalog browser
│   ├── manifest.webmanifest   # Installable PWA manifest
│   ├── sw.js                  # Offline service worker
│   └── dist/                  # Compiled rocks.circuit.json & rocks.ui.json
├── tests/
│   ├── test_rockhound.py      # Field scenarios, breadth-prior invariant, soft recovery, validation
│   └── test_web_parity.py     # Cross-checks web/circuit_eval.js in Node.js against Python
├── paper/                     # Reproducible technical report & Zenodo deposit metadata
│   ├── paper.md               # Analysis of breadth-induced prior distortion & circuit benchmarks
│   ├── paper.bib              # References with full venue names and DOIs
│   ├── make_tables.py         # Regenerates every number and table in paper.md
│   └── .zenodo.json           # Zenodo metadata
└── .github/workflows/
    └── pages.yml              # Compiles circuit, runs Python + JS parity tests, deploys Pages
```

## Technical Report

[paper/paper.md](paper/paper.md) documents the compilation pipeline, benchmarks, and a modeling pitfall discovered while building this matrix: in set-based character encodings with unit leaf weights, unnormalized zero-evidence posteriors are skewed by each taxon's combinatorial breadth (a 329x spread between `sandstone` and `galena`/`obsidian` on this matrix), which compile-time breadth normalization cancels exactly. All numbers in the report are reproduced by running `python paper/make_tables.py`.

## Contributing Domain Corrections

The starter [data/rocks.yaml](data/rocks.yaml) matrix covers 38 common rocks and minerals assembled from standard field-guide traits for initial evaluation; entries needing closer review by practicing geologists and collectors are marked `# check` and highlighted in the app's catalog browser. Corrections to trait ranges, missing diagnostic minerals, and regional packs are welcome via GitHub Issues and Pull Requests, and every PR is automatically vocabulary-checked and parity-tested in CI.

## License

MIT License. Powered by [`modenexus`](https://github.com/alanoursland/modenexus) ([PyPI](https://pypi.org/project/modenexus/)).
