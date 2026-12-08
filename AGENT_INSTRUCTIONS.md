# Agent Instructions: `rockhounds` Replication, GitHub Pages App, and Zenodo Technical Note

This document provides complete context and build specifications for an agent session opened in `E:\Projects\rockhounds`.

Your goal is to build three tightly verified deliverables in this repository:

1. **Python Offline Compiler & Reference Engine (`rockhounds/` + `data/` + `tests/`):** Replicate and package the working prototype from `E:\Projects\modenexus_stress\rockhound` against `modenexus >= 0.3.0`.
2. **Offline-First Static Web App on GitHub Pages (`web/` + `.github/workflows/pages.yml`):** A clean, fast, zero-backend, ad-free Progressive Web App (PWA) for rock enthusiasts that runs the compiled ~15 KB circuit directly in the browser offline.
3. **Zenodo Technical Note (`paper/`):** A concise, reproducible 4–6 page technical report (plus `.zenodo.json` metadata) suitable for immediate deposit on Zenodo and citation from the `modenexus` JOSS paper.

---

## 0. Local Reference Paths & Environment

- **Existing working prototype (read directly!):** `E:\Projects\modenexus_stress\rockhound\`
  - `README.md` — prototype metrics, design rationale, and the 300x breadth-distortion discovery
  - `data\characters.yaml` — 10 field-answerable traits (`hardness`, `appearance`, `main_colour`, `shine`, `heft`, `broken_edge`, `holes`, `feel`, `found_where`, `magnetic`) with prompts and effort costs (`1`, `2`, `4`)
  - `data\rocks.yaml` — 38 rocks and minerals with allowed value sets and base priors
  - `build.py` — vocabulary validation, quantized Mohs interval encoding, combinatorial breadth normalization, and `modenexus.SystemModel` compilation to `dist/rocks.circuit.json` + `dist/rocks.ui.json`
  - `engine.py` — `Session` engine implementing soft confidence likelihoods, `strict_survivors()` contradiction check, cost-weighted Value of Information (`voi / cost`), pairwise `discriminators()`, and single-answer `counterfactuals()`
  - `identify.py` — interactive CLI (`--demo`, `--trace`)
  - `test_rockhound.py` — 38 passing pytest checks across 11 realistic field scenarios and behavioral invariants
- **Upstream `modenexus` library (`v0.3.0`, published on PyPI):** `E:\Projects\modenexus`
  - Formal mathematical and invariant contracts: `E:\Projects\modenexus\CONTRACTS.md`
- **Working Python 3.11 interpreter on this machine:** `C:\Users\alano\anaconda3\python.exe` (note: bare `python.exe` on `PATH` is the disabled Windows Store stub; install or use `modenexus==0.3.0` / `-e E:\Projects\modenexus`).
- **Node.js:** Available on host for running headless JS-vs-Python parity tests.

---

## 1. Deliverable 1: Replicate & Package the Core Pipeline (`data/`, `rockhounds/`, `tests/`)

1. **Port and preserve all guarantees from `E:\Projects\modenexus_stress\rockhound`:**
   - Copy `data/characters.yaml` and `data/rocks.yaml`, keeping the strict field constraint: *every character must be answerable outdoors using only eyes, hands, a fingernail, a coin, a steel key, and glass/phone screen (no acid, no streak plate, no lab scale)*.
   - Package `build.py`, `engine.py`, and `identify.py` cleanly (add a `pyproject.toml` depending on `modenexus>=0.3.0` and `pyyaml>=6.0`, with `[project.optional-dependencies] dev = ["pytest>=7.0"]`).
2. **Preserve the four core mathematical behaviors (and their tests in `tests/test_rockhound.py`):**
   - **Strict build-time vocabulary validation:** Reject unknown character names, unknown categorical labels, unknown hardness bands, empty allowed lists, missing priors, or dead unconstrained characters with clear error messages (making community/LLM YAML PRs safe to validate in CI).
   - **Combinatorial breadth prior normalization:** Because constraints are allowed value sets $V_{r,c} \subseteq V_c$ and leaf weights default to `1.0`, an unnormalized entry's zero-observation circuit weight is proportional to $\pi(r) \prod_c |V_{r,c}|$ (a ~300x distortion between `sandstone` at `6.1x` declared prior and `obsidian` at `0.02x`). Dividing `prior` by `breadth(characters, spec)` at compile time guarantees that the zero-evidence posterior matches `declared_priors` to `<= 1e-12`. Keep `test_no_evidence_posterior_equals_the_declared_priors`.
   - **Soft reports vs. hard clamps:** Keep `CONFIDENCE = {"certain": 1.00, "sure": 0.95, "probably": 0.80, "guessing": 0.55}` where `< 1.0` injects soft likelihoods `{chosen: keep, other: (1 - keep) / (k - 1)}` and only `certain` (or numeric scratch-test bands if clamped, or allow optional soft scratch uncertainty if verified) clamps hard. Keep `test_clamping_a_wrong_answer_eliminates_the_truth` vs. `test_a_hedged_wrong_answer_still_recovers_granite`.
   - **Contradiction detection, cost-weighted VOI, discriminators, and counterfactuals:** Keep `strict_survivors()`, `contradicted()`, `value_of_information()` (computed under active soft evidence!), `discriminators(top, runner_up)`, and `counterfactuals()`.

---

## 2. Deliverable 2: Static GitHub Pages Web App & Offline PWA (`web/`)

Build a genuinely useful, fast, zero-backend web app for rock enthusiasts that ships on GitHub Pages (`web/`) with **zero external runtime dependencies, zero ads, and zero analytics trackers**.

### 2.1 Exact `rocks.circuit.json` Schema & Browser JS Evaluator (`web/circuit_eval.js`)

`CompiledSystem.save()` writes `"format": "modenexus.compiled_system.v1"` with flat topological arrays (`0 .. num_nodes - 1`, children always `< parent`):

- **`kinds[i]`**:
  - `0` = `FALSE` (log-value `-Infinity`)
  - `1` = `TRUE` (log-value `0.0`)
  - `2` = `LIT` (leaf literal; `slot = lits[i]`, log-value `log_weights[slot]`)
  - `3` = `AND` (decomposable product; log-value $\sum_{c \in \text{children}[i]} v[c]$)
  - `4` = `OR` (deterministic smooth sum; log-value $\operatorname{logsumexp}_{c \in \text{children}[i]} v[c]$)
- **`spec_sizes`**: array of domain sizes per `fd_var` (`0 .. num_fd_vars - 1`). Prefix sums of `spec_sizes` give the starting index in `weights` for each `fd_var`:
  - `offset[v] = sum(spec_sizes[0 .. v-1])`
  - Value index `k` of `fd_var = v` maps to weight slot `offset[v] + k`.
- **`weights`**: base linear weights (`num_weight_slots = 89`), where `fd_var = 0` (`"rock"`) holds the breadth-corrected taxon priors and `fd_var = 1..10` hold `1.0`.
- **`vars`**: list of `{name, fd_var, values, boundaries}`. For quantized variables (`boundaries != null`, e.g. `hardness` with `[1.0, 2.5, 3.5, 5.5, 10.0]`), a numeric test value `x` maps to bucket index `k` where `boundaries[k] <= x < boundaries[k+1]` (with the last bucket inclusive of the upper endpoint if needed, matching `modenexus`).

**Important implementation tip for fast browser evaluation:**
- On a 201-node circuit, either:
  - **Darwiche's differential pass (1 forward log-space pass + 1 top-down log-derivative pass)** computes all 38 exact unnormalized rock masses simultaneously in **2 passes (~0.05 ms)**, OR
  - Clamping each rock slot (or reading the root `OR`/mode structure) takes 38 passes (~0.5 ms).
  - Implementing the 2-pass log-space forward + top-down derivative sweep over `FDCircuit` is ~60 lines of JS and makes even a future 500-mineral guide instantaneous on old phones!
- **Mandatory cross-language parity test (`tests/test_web_parity.py`):**
  - Run `node` from pytest against `web/circuit_eval.js` on `dist/rocks.circuit.json` + `dist/rocks.ui.json`.
  - Verify that zero-evidence posteriors, all 11 `SCENARIOS` posteriors, hedged wrong-answer posteriors, `strict_survivors()`, `value_of_information()` rankings, `discriminators()`, and `counterfactuals()` match Python `engine.Session` within `1e-10`.

### 2.2 Enthusiast-Focused Mobile/Desktop UI (`web/index.html`, `web/styles.css`, `web/app.js`)

Design the UI for someone actually holding a rock outdoors or at a workbench:

1. **Sunlight-readable, tactile field aesthetic:** Clean geological/field-notebook styling (high-contrast typography, light mode default for bright sunlight + dark mode toggle, thumb-friendly tap targets, zero layout shift, instant `<50 ms` load).
2. **Two effortless ways to enter observations:**
   - **Guided Best Next Question card (top):** Shows the highest `VOI / cost` unanswered question, an effort badge (`Quick look`, `Pocket scratch test`, `Magnet/compass test`), plain-English options, a 4-level confidence pill bar (`Certain`, `Pretty sure`, `Probably`, `Guessing`), and a `Can't tell / Skip` button.
   - **Jump to Any Trait drawer/pills:** If a rockhound immediately notices *"It's brassy gold"* or *"Full of sponge-like bubbles"* or *"Found on a beach"*, let them tap any of the 10 traits directly in any order and edit or remove past answers at any time.
3. **Live Candidate Ranking & Transparency:**
   - Top matches with calibrated percentage bars that update smoothly after every answer.
   - Expandable **"Why & How to Verify"** card on top candidates showing:
     - **To separate #1 from #2:** top `discriminators(top, runner_up)` traits to check next.
     - **Sensitivity (What would change this verdict):** `counterfactuals()` showing single answers whose change flips the top match.
     - **Rock profile:** allowed traits from `rocks.ui.json` (extend `ui_asset()` in `build.py` to export each rock's human-readable allowed trait summary and any `# check` review notes so users can compare their specimen side-by-side!).
   - **Honest Contradiction Banner:** When `strict_survivors()` is empty, display a clear, non-scary notice explaining that no rock in the 38-entry catalog matches *every* observation strictly—highlighting which hedged or uncertain answer to double-check, or noting the specimen may be outside the starter 38-taxon list.
4. **Catalog Browser & Community Feedback Hook:**
   - A lightweight **"Browse 38 Rocks & Minerals"** tab/drawer so enthusiasts can inspect the guide, run the built-in **"Demo (Pink Granite with a Wrong Lustre Guess)"** walkthrough in one click, and click **"Suggest a trait correction / add a rock"** linking straight to GitHub Issues.
5. **Offline PWA + GitHub Pages CI (`.github/workflows/pages.yml`):**
   - Include `manifest.webmanifest` and `sw.js` caching the static assets + `rocks.circuit.json` / `rocks.ui.json` so mobile users can "Add to Home Screen" before heading out of cell coverage.
   - Add `.github/workflows/pages.yml` (using current Node 24 actions `actions/checkout@v7`, `actions/setup-python@v7`, `actions/upload-pages-artifact`, `actions/deploy-pages`) that builds `dist/`, runs `pytest` (including JS parity tests), and deploys the static site to GitHub Pages.

---

## 3. Deliverable 3: Zenodo Technical Report (`paper/`)

Draft a self-contained, reproducible 4–6 page technical report in `paper/paper.md` + `paper/paper.bib` + `paper/.zenodo.json` (plus a script `paper/make_tables.py` that computes every number in the paper directly from `dist/rocks.circuit.json` and `data/*.yaml`).

### 3.1 Authorship, Metadata, and Tone Rules (STRICT)

- **Author:** `Alan Oursland` (`Independent Researcher, USA`, ORCID `0009-0006-4976-3801`, email `alan.oursland@gmail.com`).
  - **Do NOT list any AI model as a co-author** in `paper.md` YAML frontmatter or `.zenodo.json` `creators`.
  - Include a dedicated `# AI Usage and Verification Disclosure` section inside the paper body transparently crediting the AI models used (Claude Fable 5 for the initial `rockhound` prototype in `modenexus_stress`, and the specific model running your session for the web engine and technical note) and detailing how vocabulary validation, exact $10^{-12}$ prior-recovery invariants, and cross-language differential parity tests verified all outputs.
- **Prose style constraints (Alan's explicit standard):**
  - Write in **plain, direct, natural technical prose**.
  - **Zero AI-cringe phrasing:** Avoid punchy three-word slogans (*"One circuit, many queries"*), promotional adjective stacks (*"honest provenance"*, *"seamless neurosymbolic bridge"*), theatrical transitions (*"Crucially,"*, *"Complementarily,"*), and avoid em-dashes (`—`). Read every paragraph out loud; if a sentence sounds like LLM marketing copy, rewrite it plainly.
- **Bibliography rules:** Spell out all conference and journal venue names in full; include DOIs for every entry that has one (including `modenexus` / related references from `E:\Projects\modenexus\joss\paper.bib` such as Darwiche 2001/2002/2003, Chavira & Darwiche 2008).

### 3.2 Technical Content Outline for `paper/paper.md`

1. **Title (plain, descriptive):** e.g., *Compiled Finite-Domain Circuits for Offline Field Identification and Breadth-Induced Prior Distortion in Set-Based Character Matrices*
2. **Introduction & Motivation:**
   - Field identification keys (rocks, plants, fungi) face two classic failure modes: traditional dichotomous keys fail catastrophically on a single misread character, while cloud vision apps require connectivity and ignore tactile/destructive field tests (heft, Mohs scratch hardness, cleavage).
   - Multi-access (polyclave) keys such as DELTA and Lucid allow arbitrary character order, and Bayesian formulation handles uncertain observations, but shipping an offline reasoner with exact posteriors, active question selection, and counterfactual explanations normally implies custom solver code.
3. **Compiling Character Matrices to Smooth Finite-Domain d-DNNFs:**
   - How categorical characters (`appearance`, `shine`, ...) and quantized interval measurements (`hardness` Mohs scratch thresholds) map into `modenexus` `SystemModel` implications $(\text{taxon} = r) \Rightarrow \bigwedge_c (X_c \in V_{r,c})$.
   - Concrete artifact metrics generated by `make_tables.py` on `modenexus 0.3.0`: compile time (~12 ms), circuit size (nodes, edges, weight slots), JSON payload size (~15.6 KB total), and browser/Python sweep latency (<2 ms posterior refresh, ~75 ms or faster 2-pass differential VOI across all remaining questions).
4. **Breadth-Induced Prior Distortion in Set-Based Matrices (Core Theoretical & Empirical Result):**
   - **Proposition / Derivation:** In a smooth finite-domain d-DNNF encoding $(\text{taxon} = r) \Rightarrow \bigwedge_{c=1}^m (X_c \in V_{r,c})$ where leaf literals $X_c = v$ carry unit weight $1$, the unconditioned weighted model count of branch $r$ is:
     $$W(r) = w(r) \prod_{c=1}^m |V_{r,c}|$$
     where $|V_{r,c}| = |V_c|$ when taxon $r$ leaves character $c$ unconstrained.
   - Consequently, assigning raw taxon prior $\pi(r)$ to $w(r)$ skews the zero-observation posterior $P(\text{taxon}=r \mid \varnothing)$ by each taxon's combinatorial breadth $B(r) = \prod_{c=1}^m |V_{r,c}|$, rewarding broadly or loosely specified entries over tightly diagnostic ones.
   - **Empirical measurement on the 38-taxon matrix:** Include a table comparing declared prior $\pi(r)$, combinatorial breadth $B(r)$, unnormalized zero-evidence posterior, distortion ratio (highlighting extremes such as `sandstone` at ~6.1x vs. `obsidian` at ~0.02x, a >300x spread), and breadth-corrected weight $w(r) = \pi(r) / B(r)$ restoring $|P(\text{taxon}=r \mid \varnothing) - \pi(r)| < 10^{-12}$.
   - Note clearly the modeling distinction between *breadth-corrected set constraints* (uniform conditional distribution $1/|V_{r,c}|$ over permitted values of each character) and full per-taxon conditional probability tables $P(X_c = v \mid \text{taxon}=r)$.
5. **Fault-Tolerant Field Session Mechanics:**
   - Hedged soft observations vs. hard clamps (table/trace comparing granite recovery under a wrong lustre report when hedged vs. clamped), `strict_survivors()` contradiction detection, effort-cost-weighted VOI question ordering (`VOI` vs. `VOI / cost` order comparison showing visual traits preceding Mohs scratch and compass tests), and single-answer counterfactual explanations.
6. **Limitations, AI Disclosure, and Reproducibility:**
   - Candidly note that the 38-taxon YAML matrix is demonstration data awaiting expert geological review, independence of character noise conditioned on taxon, and greedy one-step VOI vs. multi-step policy trees (`plan_belief`).

---

## 4. Definition of Done Checklist

- [ ] `C:\Users\alano\anaconda3\python.exe -m rockhounds.build` (or `python build.py`) compiles `data/*.yaml` cleanly with `modenexus 0.3.0` and outputs `web/dist/rocks.circuit.json` and `web/dist/rocks.ui.json`.
- [ ] `C:\Users\alano\anaconda3\python.exe -m pytest -q` passes all Python field scenario tests, the `1e-12` zero-evidence breadth-prior guard, and the Node.js <-> Python `1e-10` browser evaluator parity suite.
- [ ] Opening `web/` via a local static HTTP server delivers a responsive, offline-capable, sunlight-readable rock identifier with guided VOI questions, jump-to-any-trait controls, confidence hedging, contradiction warnings, counterfactuals, one-click demo mode, and catalog browsing.
- [ ] `.github/workflows/pages.yml` builds, tests, and deploys the static site cleanly to GitHub Pages.
- [ ] `paper/make_tables.py` regenerates all empirical numbers in `paper/paper.md`, and `paper/.zenodo.json` has valid Zenodo metadata with sole author `Alan Oursland` (`0009-0006-4976-3801`).
