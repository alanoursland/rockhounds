---
title: "Compiled Finite-Domain Circuits for Offline Field Identification and Breadth-Induced Prior Distortion in Set-Based Character Matrices"
author:
  - name: "Alan Oursland"
    affiliation: "Independent Researcher, USA"
    orcid: "0009-0006-4976-3801"
    email: "alan.oursland@gmail.com"
date: "2026-12-07"
bibliography: paper.bib
---

# Abstract

Interactive field identification guides for rocks, plants, and fungi operate under two practical constraints: users frequently misread visual characters outdoors, and field sites often lack network connectivity. This report describes `rockhounds`, an offline field rock and mineral identifier compiled from a declarative YAML character matrix into a finite-domain smooth deterministic decomposable negation normal form (d-DNNF) circuit using `modenexus` 0.3.0. On a 38-taxon, 10-character matrix, compilation takes 18.9 ms and produces a 200-node, 664-edge circuit serialized to 7.75 KB of JSON (26.14 KB together with the user-interface metadata and full taxon profiles). Evaluating all 38 exact posteriors via a two-pass log-space differential sweep in JavaScript takes 0.021 ms, and cost-weighted value of information (VOI) across all remaining questions takes 0.767 ms.

During implementation, we identified a structural artifact of compiling set-based character matrices into unit-weighted d-DNNFs: the zero-observation model count of each taxon scales with its combinatorial breadth (the product of its permitted value counts across all characters). On the 38-taxon matrix, leaving this breadth unnormalized inflates broadly specified taxa (`sandstone` at 6.35x its declared prior) and suppresses narrowly specified taxa (`galena` and `obsidian` at 0.02x), creating a 329.1x distortion spread. Dividing each taxon's base prior by its combinatorial breadth at compile time cancels this effect exactly, recovering all declared priors to within $4.2 \times 10^{-17}$. We also document soft-evidence confidence hedging, strict contradiction detection, cost-weighted question ordering, single-answer counterfactual explanations, and cross-language differential parity verification between Python and Node.js.

# 1. Introduction and Motivation

Field identification guides face two recurring failure modes. Traditional dichotomous keys force users through a fixed decision tree of binary questions. If a user misreads a single character (for example, mistaking glassy sparkle in bright sunlight for metallic lustre), the key permanently eliminates the correct taxon with no mechanism to recover or signal that the branch is inconsistent. Conversely, modern cloud-based photo classifiers require cellular connectivity and rely solely on surface imagery, ignoring tactile and physical field tests such as heft in the hand, fracture geometry, or Mohs scratch hardness against a fingernail, coin, steel key, or piece of glass.

Multi-access (polyclave) keys such as DELTA [@dallwitz1980delta] and related computer-aided taxonomic systems [@pankhurst1978] allow users to enter characters in arbitrary order, and Bayesian formulations allow uncertain observations to be weighed rather than treated as infallible facts. However, shipping an offline probabilistic identifier that supports exact posterior updates, active question selection under effort costs, contradiction detection, and counterfactual explanations normally requires writing and maintaining a custom inference engine.

Knowledge compilation offers an alternative architecture [@darwiche2001; @darwiche2002map; @chavira2008]. A declarative character matrix is compiled offline once into a smooth, deterministic, decomposable finite-domain circuit. At runtime, the application loads the serialized circuit and answers all inference queries through linear passes over a static directed acyclic graph. This report documents a complete offline-compile / online-evaluate pipeline built with `modenexus` [@oursland2026modenexus], analyzes a prior-distortion bug inherent to set-based character encodings, and reports empirical performance and verification results for both Python and browser JavaScript runtimes.

# 2. Compiling Character Matrices to Smooth Finite-Domain d-DNNFs

The knowledge base consists of two YAML files under `data/`: `characters.yaml` defines 10 field-answerable traits, their prompts, answer vocabularies, and effort costs (`1` for visual or tactile inspection, `2` for pocket scratch tests, `4` for holding a phone compass next to the specimen); `rocks.yaml` defines 38 common rocks and minerals with relative field-encounter priors and permitted value sets. Every character obeys a strict field constraint: it must be answerable outdoors using only eyes, hands, a fingernail, a coin, a steel key, glass, and a phone compass, with no streak plate, acid, or scale.

Before compilation, `rockhounds/build.py` validates every entry in `rocks.yaml` against `characters.yaml`. Unknown character names, unknown categorical labels, unknown hardness bands, empty value lists, missing priors, and characters unconstrained by any taxon terminate the build with named error messages. This check allows community pull requests and LLM-assisted drafts to be validated automatically in continuous integration without silently introducing malformed constraints.

For compilation, `modenexus.SystemModel` creates one mode variable $\text{rock}$ over the 38 taxa, nine categorical finite-domain variables (`appearance`, `main_colour`, `shine`, `heft`, `broken_edge`, `holes`, `feel`, `found_where`, `magnetic`), and one quantized continuous variable (`hardness`) partitioned at Mohs boundaries $[1.0, 2.5, 3.5, 5.5, 10.0]$ corresponding to fingernail, coin, steel key, and glass scratch tests. For each taxon $r$ and each constrained character $c$ with permitted value set $V_{r,c} \subseteq V_c$, the compiler adds the implication

$$(\text{rock} = r) \Rightarrow \bigwedge_{c} (X_c \in V_{r,c}).$$

For `hardness`, contiguous runs of permitted bands compile to interval atoms `var.between(lo, hi)`. Compiling all 339 implications produces a smooth finite-domain d-DNNF serialized in `modenexus.compiled_system.v1` JSON format.

The browser runtime (`web/circuit_eval.js`) evaluates this JSON circuit directly with zero external dependencies using Darwiche's differential algorithm [@darwiche2003]. One bottom-up log-space forward pass computes the log partition function $\log Z$ at every node, and one top-down log-space pass computes $\log (\partial Z / \partial f_i)$ for every node $i$. Because every valid model assigns exactly one value to $\text{rock}$, multiplying the literal weight $w(\text{rock}=r)$ by its accumulated derivative yields the exact unnormalized joint mass $P(\text{rock}=r, e)$ for all 38 taxa simultaneously in two linear sweeps. Table 1 summarizes the measured artifact sizes and latencies produced by `paper/make_tables.py` on `modenexus` 0.3.0.

| Metric | Value |
|---|---:|
| Taxa / characters / constraints | 38 / 10 / 339 |
| Offline compile time (median of 5 runs) | 18.87 ms |
| Compiled circuit size | 200 nodes, 664 edges, 89 weight slots |
| Shipped JSON payload (`rocks.circuit.json` + `rocks.ui.json`) | 7.75 KB + 18.39 KB (26.14 KB total) |
| Python cold load / posterior refresh / full VOI | 0.75 ms / 2.33 ms / 92.09 ms |
| Node.js 2-pass differential posterior / full VOI | 0.021 ms / 0.767 ms |
| Max zero-evidence prior error (after normalization) | $4.16 \times 10^{-17}$ |

# 3. Breadth-Induced Prior Distortion in Set-Based Matrices

## 3.1 Analytical Derivation

In a weighted model counting formulation [@darwiche2004weighted; @chavira2008; @kimmig2017] of the implication system above, each literal $(X_c = v)$ carries default weight $1$, and each taxon literal $(\text{rock} = r)$ carries weight $w(r)$. Because the compiled circuit is smooth, deterministic, and decomposable, the unconditioned weighted model count contributed by taxon $r$ with no observations ($e = \varnothing$) factors across all $m$ characters:

$$W(r) = w(r) \prod_{c=1}^{m} |V_{r,c}| = w(r) \, B(r),$$

where $|V_{r,c}| = |V_c|$ whenever taxon $r$ leaves character $c$ unconstrained, and $B(r) = \prod_{c=1}^{m} |V_{r,c}|$ is the combinatorial breadth of taxon $r$.

If the matrix author assigns the declared prior $\pi(r)$ directly to $w(r)$, the zero-observation posterior becomes

$$P_{\text{unnorm}}(\text{rock} = r \mid \varnothing) = \frac{\pi(r) \, B(r)}{\sum_{r'} \pi(r') \, B(r')}.$$

Every taxon's prior is silently multiplied by $B(r)$ relative to the population average breadth. A taxon with many permitted colours, textures, or unconstrained traits receives orders of magnitude more prior mass than a tightly diagnostic mineral, even before the user answers a single question.

Setting the compiled mode weight to

$$w(r) = \frac{\pi(r)}{B(r)}$$

cancels $B(r)$ identically, so $W(r) = \pi(r)$ and $P(\text{rock} = r \mid \varnothing) = \pi(r) / \sum_{r'} \pi(r')$ with zero approximation error up to floating-point precision.

## 3.2 Empirical Measurement on the 38-Taxon Matrix

Compiling `data/rocks.yaml` without breadth normalization reveals a 329.1x distortion spread between the most inflated taxon (`sandstone`, breadth 4,608, inflated 6.35x from 7.15% to 45.46% of total prior mass) and the most suppressed taxa (`galena`, breadth 14, and `obsidian`, breadth 16, each suppressed to 0.02x of their declared prior). Table 2 lists the five most inflated and five most suppressed entries alongside their breadth-normalized zero-evidence posteriors.

| Taxon | Declared prior $\pi(r)$ | Breadth $B(r)$ | Unnormalized $P(r \mid \varnothing)$ | Distortion ratio | Normalized $P(r \mid \varnothing)$ |
|---|---:|---:|---:|---:|---:|
| `sandstone` | 0.0715 | 4,608 | 0.4546 | 6.35x | 0.0715 |
| `serpentinite` | 0.0159 | 4,032 | 0.0884 | 5.56x | 0.0159 |
| `schist` | 0.0318 | 1,344 | 0.0589 | 1.85x | 0.0318 |
| `conglomerate` | 0.0238 | 1,152 | 0.0379 | 1.59x | 0.0238 |
| `basalt` | 0.0795 | 768 | 0.0842 | 1.06x | 0.0795 |
| `feldspar` | 0.0318 | 42 | 0.0018 | 0.06x | 0.0318 |
| `amethyst` | 0.0079 | 28 | 0.0003 | 0.04x | 0.0079 |
| `rose_quartz` | 0.0119 | 28 | 0.0005 | 0.04x | 0.0119 |
| `obsidian` | 0.0159 | 16 | 0.0004 | 0.02x | 0.0159 |
| `galena` | 0.0040 | 14 | 0.0001 | 0.02x | 0.0040 |

With breadth normalization applied in `rockhounds/build.py`, the maximum absolute deviation between the zero-evidence circuit posterior and the declared prior across all 38 taxa drops to $4.16 \times 10^{-17}$, enforced in the test suite by `test_no_evidence_posterior_equals_the_declared_priors` at tolerance $10^{-12}$.

## 3.3 Modeling Semantics

Dividing by $B(r)$ gives the set-based encoding a clean probabilistic interpretation: conditioned on taxon $r$, each character $X_c$ is distributed uniformly over its permitted set $V_{r,c}$, with $P(X_c = v \mid \text{rock}=r) = 1 / |V_{r,c}|$ for $v \in V_{r,c}$ and $0$ otherwise. This is still distinct from full per-taxon conditional probability tables (for instance, a granite that is usually grey and occasionally pink assigns equal conditional likelihood to both colours). Representing non-uniform per-taxon character distributions would require taxon-specific literal weights rather than one shared weight slot per $(c, v)$ pair. Breadth normalization ensures that a set-based matrix behaves consistently as a uniform-over-permitted-values model without unearned prior distortion.

# 4. Fault-Tolerant Field Session Mechanics

## 4.1 Hedged Soft Evidence and Strict Contradiction Detection

Field observations are reports rather than infallible facts. Each categorical answer carries a user-selected confidence level $p \in \{1.00, 0.95, 0.80, 0.55\}$ corresponding to `certain`, `sure`, `probably`, and `guessing`. Only `certain` (and physical Mohs scratch-test bands) clamps the variable hard by zeroing all other literal weights. Any confidence level below $1.00$ injects a soft likelihood vector assigning weight $p$ to the chosen value and $(1 - p) / (|V_c| - 1)$ to each remaining value in $V_c$.

Table 3 compares the two regimes on a pink granite specimen where the user correctly reports speckled appearance, pink colour, glass-scratching hardness, and rough blocky fracture, but erroneously reports metallic lustre (`shine = metallic`, which granite never permits).

| Lustre confidence | $P(\text{granite})$ | Top match | Top $P$ | Strict contradiction |
|---|---:|---|---:|---|
| `certain` | 0.0000 | `(none)` | 0.0000 | True |
| `sure` | 0.5445 | `granite` | 0.5445 | True |
| `probably` | 0.5464 | `granite` | 0.5464 | True |
| `guessing` | 0.5467 | `granite` | 0.5467 | True |

When clamped (`certain`), the single erroneous lustre report eliminates granite and leaves zero surviving candidates. Under every hedged level, granite recovers as the top match with posterior mass increasing monotonically as confidence in the wrong answer decreases. At the same time, `strict_survivors()` re-evaluates all answers as hard clamps and detects that no taxon in the 38-entry catalog satisfies every observation strictly (`contradicted() == True`). Exposing this flag in the interface informs the user that either a hedged reading should be double-checked or the specimen lies outside the starter catalog.

## 4.2 Cost-Weighted Question Selection and Explanations

At each step, the session ranks unanswered questions by expected entropy reduction (value of information, VOI) per unit effort cost, computed under the active soft evidence:

$$\text{VOI}(c) = H(\text{rock} \mid e) - \sum_{v \in V_c} P(X_c = v \mid e) \, H(\text{rock} \mid e, X_c = v), \qquad \text{score}(c) = \frac{\text{VOI}(c)}{\text{cost}(c)}.$$

Table 4 compares raw VOI ranking against cost-weighted ranking at the start of a session. Without cost weighting, `hardness` (cost 2) ranks 5th ahead of `feel` and `heft`, and `magnetic` (cost 4) outranks `found_where`. Cost weighting places all zero-effort visual and tactile questions ahead of the pocket scratch test (rank 7) and moves the phone compass test last (rank 10).

| Character | Cost | Raw VOI (nats) | VOI / cost | Raw rank | Cost-weighted rank |
|---|---:|---:|---:|---:|---:|
| `appearance` | 1 | 1.0536 | 1.0536 | 1 | 1 |
| `main_colour` | 1 | 1.0419 | 1.0419 | 2 | 2 |
| `broken_edge` | 1 | 0.9649 | 0.9649 | 3 | 3 |
| `shine` | 1 | 0.8047 | 0.8047 | 4 | 4 |
| `feel` | 1 | 0.5883 | 0.5883 | 6 | 5 |
| `heft` | 1 | 0.4787 | 0.4787 | 7 | 6 |
| `hardness` | 2 | 0.7828 | 0.3914 | 5 | 7 |
| `holes` | 1 | 0.3426 | 0.3426 | 8 | 8 |
| `found_where` | 1 | 0.1517 | 0.1517 | 10 | 9 |
| `magnetic` | 4 | 0.2238 | 0.0559 | 9 | 10 |

To make rankings inspectable rather than opaque, the engine provides two explanation queries over the same circuit: `discriminators(top, runner_up)` ranks unanswered characters by the maximum posterior gap they can induce between the top two candidates, and `counterfactuals()` tests each answered question in turn to report single-answer changes that would flip the leading taxon.

# 5. Limitations and Future Work

Three limitations apply to the current release:

1. **Demonstration matrix.** The 38-taxon matrix in `data/rocks.yaml` was assembled from standard field-guide descriptions to test the pipeline. Entries requiring closer review by practicing geologists are marked `# check` in the YAML source and surfaced in the web application's catalog browser.
2. **Conditional independence and uniform sets.** Character observation noise is modeled as conditionally independent given the taxon, and permitted values within each $(r, c)$ set carry uniform conditional probability after breadth normalization.
3. **Greedy question selection.** Selecting the highest `VOI / cost` question at each turn is a one-step myopic policy. Multi-step optimal policies could be compiled offline using belief-state planning (such as `plan_belief` in `modenexus`) for larger or more tightly coupled matrices.

# 6. AI Usage and Verification Disclosure

AI language models assisted in developing this software and technical report under the supervision of the sole author, Alan Oursland, who specified the architecture, verified all mathematical claims, and takes full responsibility for the published work. Specifically, Claude Fable 5 produced the initial `rockhound` prototype in `modenexus_stress` (including the discovery of the combinatorial breadth distortion on the 38-taxon matrix), and Gemini 4 Neon (Medium) assisted with packaging the `rockhounds` repository, implementing the two-pass differential JavaScript evaluator (`web/circuit_eval.js`), building the offline static Progressive Web App, writing `paper/make_tables.py`, and drafting this technical report.

All code and quantitative claims were verified mechanically rather than accepted by inspection:
- `rockhounds/build.py` validates every YAML character and value against `data/characters.yaml` before compilation, tested against six failure modes in `tests/test_rockhound.py`.
- `tests/test_rockhound.py` executes 39 pytest checks covering 11 realistic field identification scenarios, monotonic confidence hedging, contradiction detection, cost-weighted VOI ordering, and the $10^{-12}$ zero-evidence prior-recovery invariant.
- `tests/test_web_parity.py` executes Node.js directly against `web/circuit_eval.js` on the compiled JSON assets and verifies across 15 test cases (zero evidence, all 11 scenarios, hedged wrong-answer recovery, hard-clamped elimination, and strict contradiction) that posteriors, `strict_survivors()`, `value_of_information()`, `discriminators()`, and `counterfactuals()` agree with Python `rockhounds.engine.Session` within $10^{-10}$.
- `paper/make_tables.py` regenerates every numerical value in Tables 1 through 4 directly from the repository data and compiled circuit.

# References
