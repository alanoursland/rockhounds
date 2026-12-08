# Rockhounds: Offline Probabilistic Field Rock & Mineral Identifier

**Rockhounds** is a fast, zero-backend, offline-capable field guide for identifying common rocks and minerals outdoors using only observations you can make in the field: visual texture, color, luster, heft in your hand, fracture/cleavage, and simple scratch tests with a fingernail, coin, steel key, or glass.

Under the hood, a human-readable YAML character matrix (`data/characters.yaml` and `data/rocks.yaml`) is compiled offline once by [`modenexus`](https://github.com/alanoursland/modenexus) into a ~15 KB finite-domain smooth d-DNNF circuit. The web app and CLI evaluate that tiny circuit directly in microseconds with no server, no cell signal, and no tracking scripts.

## Why a Compiled Probabilistic Circuit Instead of a Dichotomous Key or Photo App?

- **Survives misread traits (hedged answers):** Lustre and color are easy to misread in outdoor lighting. Traditional dichotomous keys eliminate the right rock permanently after one wrong branch. Here, answers carry a confidence level (`certain`, `sure`, `probably`, `guessing`) and enter as soft likelihood weights rather than hard clamps, while true physical scratch tests (`certain`) clamp strictly.
- **Asks easy look-at-it questions first (cost-weighted VOI):** Questions are ranked by expected information gain *per unit of effort*, so zero-effort visual questions come before pocketknife scratch tests or pulling out a compass.
- **Flags contradictions honestly:** Alongside the hedged probabilistic ranking, the engine checks whether *any* rock in the database matches every answer strictly. When none do, it tells you directly that either an observation was misread or your specimen is outside the starter catalog.
- **Explains its reasoning:** Reports which single answer change would flip the top match (counterfactuals) and which unanswered test best separates the top two candidates (discriminators).
- **Works 100% offline in 15 KB:** Ships as a static GitHub Pages site and installable Progressive Web App (PWA) for backcountry use without cell coverage.

## Repository Roadmap & Layout

> **Note for AI/Agent session bootstrap:** Full replication, architecture, JSON schema, web UI, parity testing, and Zenodo technical-report specifications live in [`AGENT_INSTRUCTIONS.md`](AGENT_INSTRUCTIONS.md).

```text
rockhounds/
├── data/
│   ├── characters.yaml        # Field-testable traits, Mohs scratch bands, effort costs
│   └── rocks.yaml             # Rock & mineral character matrix + base priors
├── rockhounds/                # Offline modenexus compiler & Python reference engine
│   ├── build.py               # YAML validator, breadth-prior normalizer, circuit builder
│   ├── engine.py              # Soft evidence, cost-weighted VOI, counterfactuals
│   └── identify.py            # Interactive CLI & scripted demo
├── web/                       # Zero-backend static GitHub Pages app & offline PWA
│   ├── index.html
│   ├── styles.css
│   ├── circuit_eval.js        # Browser d-DNNF evaluator matching Python to 1e-10
│   ├── app.js                 # Field identification UI, jump-to-trait, catalog browser
│   ├── manifest.webmanifest   # Installable offline mobile PWA manifest
│   ├── sw.js                  # Service worker caching HTML/CSS/JS + 15 KB JSON assets
│   └── dist/                  # Generated rocks.circuit.json & rocks.ui.json
├── tests/
│   ├── test_rockhound.py      # Field scenarios, breadth-prior invariant, soft recovery
│   └── test_web_parity.py     # Cross-checks JS evaluator against Python engine
├── paper/                     # Reproducible Zenodo technical note & metadata
│   ├── paper.md               # Technical report manuscript
│   ├── paper.bib              # Bibliography (full venue names + DOIs)
│   ├── make_tables.py         # Generates empirical distortion & timing tables
│   └── .zenodo.json           # Zenodo deposit metadata
└── .github/workflows/
    └── pages.yml              # Compiles circuit, runs Python+JS parity tests, deploys Pages
```

## Contributing Domain Corrections

The starter `data/rocks.yaml` matrix covers 38 common rocks and minerals assembled from standard field-guide traits for initial evaluation; entries needing closer review by practicing geologists and collectors are marked `# check`. Corrections to trait ranges, missing diagnostic polymorphs, and regional rock packs are very welcome via GitHub Issues and Pull Requests.

## License

MIT License. Built with [`modenexus`](https://pypi.org/project/modenexus/).
