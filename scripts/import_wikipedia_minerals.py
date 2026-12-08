"""Reproducible importer: English Wikipedia {{Infobox mineral}} + Macrostrat -> expanded ~150-taxon guide.

Fetches structured mineral infoboxes via the official English Wikipedia MediaWiki API
(CC BY-SA 4.0) and empirical rock-unit counts from Macrostrat (CC-BY 4.0), merges them
with the curated starter rocks in data/rocks.yaml, validates against the expanded
character vocabulary, compiles with modenexus, and benchmarks Python + Node.js speed.

Usage:
    python scripts/import_wikipedia_minerals.py
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Sequence, Tuple

import yaml

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from rockhounds.build import HARDNESS_BANDS, breadth, build, load, validate
from rockhounds.engine import Session

UA = "RockhoundsImporter/0.1 (https://github.com/alanoursland/rockhounds)"
OUT_DATA = os.path.join(REPO_ROOT, "data", "expanded")
OUT_DIST = os.path.join(REPO_ROOT, "web", "dist_expanded")
EVAL_JS = os.path.join(REPO_ROOT, "web", "circuit_eval.js")

# ~130 widely encountered field, rock-forming, ore, and collector minerals.
# Tuple: (canonical_key, wikipedia_title, relative_encounter_prior)
MINERAL_LIST: List[Tuple[str, str, float]] = [
    # Rock-forming silicates (high encounter prior)
    ("quartz", "Quartz", 8.0),
    ("orthoclase", "Orthoclase", 4.5),
    ("plagioclase", "Plagioclase", 4.5),
    ("microcline", "Microcline", 3.0),
    ("albite", "Albite", 3.0),
    ("muscovite", "Muscovite", 3.5),
    ("biotite", "Biotite", 3.5),
    ("hornblende", "Hornblende", 3.5),
    ("augite", "Augite", 3.0),
    ("olivine", "Olivine", 2.0),
    ("epidote", "Epidote", 2.0),
    ("chlorite", "Chlorite", 2.5),
    ("talc", "Talc", 2.0),
    ("serpentine", "Antigorite", 2.0),
    ("kaolinite", "Kaolinite", 2.5),
    ("garnet", "Almandine", 2.0),
    ("kyanite", "Kyanite", 1.2),
    ("staurolite", "Staurolite", 1.2),
    ("andalusite", "Andalusite", 1.0),
    ("sillimanite", "Sillimanite", 1.0),
    ("actinolite", "Actinolite", 1.2),
    ("tremolite", "Tremolite", 1.2),
    ("diopside", "Diopside", 1.2),
    ("wollastonite", "Wollastonite", 1.0),
    ("zircon", "Zircon", 1.0),
    ("titanite", "Titanite", 1.0),
    ("nepheline", "Nepheline", 1.0),
    ("leucite", "Leucite", 0.8),
    ("sodalite", "Sodalite", 1.0),
    ("labradorite", "Labradorite", 1.5),
    ("amazonite", "Amazonite", 1.0),
    ("moonstone", "Moonstone_(gemstone)", 0.8),
    ("tourmaline", "Schorl", 1.5),
    ("beryl", "Beryl", 1.0),
    ("topaz", "Topaz", 1.0),
    ("cordierite", "Cordierite", 0.8),
    ("prehnite", "Prehnite", 1.0),
    ("zeolite_stilbite", "Stilbite", 1.0),
    ("natrolite", "Natrolite", 0.8),
    ("apophyllite", "Fluorapophyllite-(K)", 0.8),
    ("chrysocolla", "Chrysocolla", 1.2),
    ("rhodonite", "Rhodonite", 1.0),
    ("spodumene", "Spodumene", 0.8),
    ("lepidolite", "Lepidolite", 1.0),
    ("glauconite", "Glauconite", 1.2),
    ("jadeite", "Jadeite", 0.6),
    ("nephrite", "Nephrite", 0.8),
    ("vesuvianite", "Vesuvianite", 0.8),
    ("chrysoprase", "Chrysoprase", 0.6),
    ("chalcedony", "Chalcedony", 2.5),
    ("opal", "Opal", 1.0),
    # Carbonates, sulfates, halides, phosphates
    ("calcite", "Calcite", 5.0),
    ("dolomite", "Dolomite_(mineral)", 4.0),
    ("aragonite", "Aragonite", 2.0),
    ("siderite", "Siderite", 1.5),
    ("magnesite", "Magnesite", 1.2),
    ("rhodochrosite", "Rhodochrosite", 0.8),
    ("malachite", "Malachite", 1.5),
    ("azurite", "Azurite", 1.2),
    ("smithsonite", "Smithsonite", 0.8),
    ("cerussite", "Cerussite", 0.8),
    ("gypsum", "Gypsum", 3.5),
    ("anhydrite", "Anhydrite", 1.5),
    ("barite", "Baryte", 2.0),
    ("celestine", "Celestine_(mineral)", 1.0),
    ("halite", "Halite", 2.0),
    ("fluorite", "Fluorite", 1.8),
    ("sylvite", "Sylvite", 0.8),
    ("apatite", "Apatite", 1.8),
    ("turquoise", "Turquoise", 0.8),
    ("wavellite", "Wavellite", 0.7),
    ("pyromorphite", "Pyromorphite", 0.6),
    ("vivianite", "Vivianite", 0.7),
    ("monazite", "Monazite", 0.6),
    ("borax", "Borax", 0.8),
    ("ulexite", "Ulexite", 0.6),
    # Oxides & hydroxides
    ("hematite", "Hematite", 3.0),
    ("magnetite", "Magnetite", 2.5),
    ("goethite", "Goethite", 2.5),
    ("limonite", "Limonite", 2.5),
    ("ilmenite", "Ilmenite", 1.5),
    ("chromite", "Chromite", 1.0),
    ("rutile", "Rutile", 1.2),
    ("cassiterite", "Cassiterite", 1.0),
    ("corundum", "Corundum", 1.0),
    ("spinel", "Spinel", 0.8),
    ("pyrolusite", "Pyrolusite", 1.2),
    ("psilomelane", "Romanechite", 0.8),
    ("cuprite", "Cuprite", 0.8),
    ("uraninite", "Uraninite", 0.4),
    ("bauxite_gibbsite", "Gibbsite", 1.2),
    ("brucite", "Brucite", 0.8),
    ("zincite", "Zincite", 0.5),
    # Sulfides & sulfosalts
    ("pyrite", "Pyrite", 3.0),
    ("marcasite", "Marcasite", 1.2),
    ("pyrrhotite", "Pyrrhotite", 1.2),
    ("chalcopyrite", "Chalcopyrite", 2.0),
    ("bornite", "Bornite", 1.2),
    ("galena", "Galena", 1.5),
    ("sphalerite", "Sphalerite", 1.8),
    ("molybdenite", "Molybdenite", 1.0),
    ("stibnite", "Stibnite", 0.8),
    ("cinnabar", "Cinnabar", 0.8),
    ("realgar", "Realgar", 0.6),
    ("orpiment", "Orpiment", 0.6),
    ("arsenopyrite", "Arsenopyrite", 1.0),
    ("cobaltite", "Cobaltite", 0.5),
    ("covellite", "Covellite", 0.7),
    ("chalcocite", "Chalcocite", 0.8),
    ("pentlandite", "Pentlandite", 0.6),
    ("tetrahedrite", "Tetrahedrite", 0.7),
    # Tungstates, molybdates, vanadates, native elements
    ("scheelite", "Scheelite", 0.8),
    ("wolframite", "Wolframite", 0.7),
    ("wulfenite", "Wulfenite", 0.7),
    ("vanadinite", "Vanadinite", 0.7),
    ("crocoite", "Crocoite", 0.5),
    ("native_copper", "Native_copper", 1.0),
    ("native_gold", "Gold", 0.5),
    ("native_silver", "Silver", 0.5),
    ("native_sulfur", "Sulfur", 1.2),
    ("graphite", "Graphite", 1.8),
    ("diamond", "Diamond", 0.4),
    # Additional popular varieties / collectors' favorites
    ("amethyst", "Amethyst", 1.5),
    ("citrine", "Citrine", 0.8),
    ("smoky_quartz", "Smoky_quartz", 1.2),
    ("rose_quartz", "Rose_quartz", 1.5),
    ("tigers_eye", "Tiger's_eye", 0.8),
    ("lapis_lazuli_lazurite", "Lazurite", 0.7),
    ("peridot", "Peridot", 0.8),
    ("pyrope", "Pyrope", 0.8),
    ("grossular", "Grossular", 0.8),
    ("spessartine", "Spessartine", 0.6),
]


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_wikipedia_infoboxes(titles: Sequence[str]) -> Dict[str, dict]:
    """Fetch section-0 wikitext in batches of 40 and parse {{Infobox mineral}}."""
    out: Dict[str, dict] = {}
    batch_size = 40
    for i in range(0, len(titles), batch_size):
        chunk = titles[i : i + batch_size]
        params = {
            "action": "query",
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "rvsection": "0",
            "format": "json",
            "redirects": "1",
            "titles": "|".join(chunk),
        }
        url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)
        data = fetch_json(url)
        # Track redirects & normalization so we can map back to requested title
        norm_map = {n["from"]: n["to"] for n in data.get("query", {}).get("normalized", [])}
        redir_map = {r["from"]: r["to"] for r in data.get("query", {}).get("redirects", [])}
        pages_by_title = {}
        for p in data.get("query", {}).get("pages", {}).values():
            if "revisions" in p:
                pages_by_title[p["title"]] = p["revisions"][0]["slots"]["main"]["*"]

        for req_title in chunk:
            t = norm_map.get(req_title, req_title)
            t = redir_map.get(t, t)
            wt = pages_by_title.get(t)
            if wt:
                ib = parse_infobox(wt)
                if ib:
                    out[req_title] = ib
    return out


def clean_wiki(text: str) -> str:
    """Strip MediaWiki templates, refs, and links to plain text."""
    s = re.sub(r"<ref[^>]*>.*?</ref>", " ", text, flags=re.DOTALL)
    s = re.sub(r"<ref[^/>]*/>", " ", s)
    s = re.sub(r"<!--.*?-->", " ", s, flags=re.DOTALL)
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\{\{[^}]*\}\}", " ", s)
    s = re.sub(r"'''?", "", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_infobox(wikitext: str) -> dict:
    m = re.search(r"\{\{[Ii]nfobox\s+mineral\b(.*?)\n\}\}", wikitext, re.DOTALL)
    if not m:
        return {}
    fields = {}
    for line in m.group(1).splitlines():
        fm = re.match(r"^\s*\|\s*([a-zA-Z0-9_ ]+?)\s*=\s*(.+)$", line)
        if fm:
            k = fm.group(1).strip().lower()
            v = clean_wiki(fm.group(2))
            if v:
                fields[k] = v
    return fields


def parse_mohs(text: str) -> Optional[List[str]]:
    if not text:
        return None
    nums = [float(x) for x in re.findall(r"\b(\d+(?:\.\d+)?)\b", text)]
    nums = [x for x in nums if 0.5 <= x <= 10.0]
    if not nums:
        return None
    lo, hi = min(nums), max(nums)
    # Boundaries: [1.0, 2.5, 3.5, 5.5, 10.0]
    # Use a small tolerance (0.1) so exact boundary minerals like halite/gold (2.5)
    # span both adjacent scratch bands (fingernail ~2.5).
    tol = 0.1
    intervals = [
        ("very_soft", 0.0, 2.5),
        ("soft", 2.5, 3.5),
        ("medium", 3.5, 5.5),
        ("hard", 5.5, 10.5),
    ]
    bands = []
    for name, a, b in intervals:
        if (hi + tol) >= a and (lo - tol) <= b:
            if lo < hi and (hi <= a - tol or lo >= b + tol):
                continue
            bands.append(name)
    return bands or None


def parse_gravity_to_heft(text: str) -> Optional[List[str]]:
    if not text:
        return None
    nums = [float(x) for x in re.findall(r"\b(\d+(?:\.\d+)?)\b", text)]
    nums = [x for x in nums if 0.8 <= x <= 22.0]
    if not nums:
        return None
    lo, hi = min(nums), max(nums)
    out = []
    if lo < 2.35:
        out.append("light_for_size")
    if hi >= 2.25 and lo <= 3.6:
        out.append("average")
    if hi > 3.45:
        out.append("heavy_for_size")
    return out or None


def parse_color(text: str) -> Optional[List[str]]:
    if not text:
        return None
    t = text.lower()
    mapping = [
        ("white_or_clear", r"\b(white|colorless|colourless|clear|ivory|milky|cream)\b"),
        ("grey", r"\b(gr[ae]y|ash|slate|smoky|lead)\b"),
        ("black", r"\b(black|dark|ebony|charcoal)\b"),
        ("red_or_brown", r"\b(red|brown|rust|crimson|scarlet|orange|copper|bronze|mahogany|cinnamon|chestnut|amber|maroon)\b"),
        ("yellow_or_tan", r"\b(yellow|tan|buff|straw|ochre|lemon|honey|cream|beige)\b"),
        ("green", r"\b(green|emerald|olive|apple|mint|chartreuse|pistachio)\b"),
        ("blue", r"\b(blue|azure|indigo|cyan|turquoise|sky|cobalt|navy)\b"),
        ("pink", r"\b(pink|rose|peach|salmon|magenta|flesh)\b"),
        ("purple", r"\b(purple|violet|lilac|lavender|plum|amethyst)\b"),
        ("silver_metallic", r"\b(silver|tin-white|steel|metallic grey|lead-gr[ae]y)\b"),
        ("gold_metallic", r"\b(brass|gold|golden|pyrite-yellow)\b"),
        ("many_colours", r"\b(iridescent|variegated|banded|multicolor|multi-color|play of color|peacock|tarnish)\b"),
    ]
    found = [key for key, pat in mapping if re.search(pat, t)]
    return found or None


def parse_luster(text: str) -> Optional[List[str]]:
    if not text:
        return None
    t = text.lower()
    mapping = [
        ("metallic", r"\b(metallic|submetallic|sub-metallic)\b"),
        ("glassy", r"\b(vitreous|glassy|adamantine|subadamantine|splendent|brilliant)\b"),
        ("dull_earthy", r"\b(dull|earthy|chalky|matte)\b"),
        ("pearly_silky", r"\b(pearly|silky|satin|fibrous)\b"),
        ("waxy_greasy", r"\b(waxy|greasy|resinous|pitchy|oily)\b"),
    ]
    found = [key for key, pat in mapping if re.search(pat, t)]
    return found or None


def parse_diaphaneity(text: str) -> Optional[List[str]]:
    if not text:
        return None
    t = text.lower()
    out = []
    if re.search(r"\btransparent\b", t):
        out.append("transparent")
    if re.search(r"\b(translucent|subtranslucent|sub-translucent)\b", t):
        out.append("translucent")
    if re.search(r"\bopaque\b", t):
        out.append("opaque")
    return out or None


def parse_streak(text: str) -> Optional[List[str]]:
    if not text:
        return None
    t = text.lower()
    mapping = [
        ("white_or_clear", r"\b(white|colorless|colourless|none|pale)\b"),
        ("black_or_grey", r"\b(black|gr[ae]y|lead|charcoal|dark)\b"),
        ("red_or_brown", r"\b(red|brown|cherry|rust|chocolate|orange|ochre)\b"),
        ("yellow", r"\b(yellow|ochre|lemon|gold|brass)\b"),
        ("green_or_blue", r"\b(green|blue|turquoise|azure)\b"),
    ]
    found = [key for key, pat in mapping if re.search(pat, t)]
    return found or None


def parse_broken_edge(cleavage: str, fracture: str) -> Optional[List[str]]:
    c = (cleavage or "").lower()
    f = (fracture or "").lower()
    out = []
    if re.search(r"\b(perfect|good|distinct|cubic|octahedral|rhombohedral|prismatic)\b", c) and not re.search(r"\b(none|absent)\b", c):
        out.append("flat_shiny_faces")
    if re.search(r"\b(basal|micaceous|sheets|foliated|platy)\b", c):
        out.append("splits_into_sheets")
    if re.search(r"\b(conchoidal|subconchoidal|shell)\b", f):
        out.append("curved_shell_shaped")
    if re.search(r"\b(uneven|irregular|hackly|splintery|rough|stepped)\b", f):
        out.append("rough_blocky")
    if re.search(r"\b(earthy|crumbly|friable|granular|powdery)\b", f):
        out.append("crumbles_to_grains")
    return out or None


def parse_habit(text: str) -> Optional[List[str]]:
    if not text:
        return None
    t = text.lower()
    mapping = [
        ("cubic_blocky", r"\b(cubic|cube|octahedral|dodecahedral|rhombohedral|blocky|equant|pyritohedral|tabular)\b"),
        ("prismatic_points", r"\b(prismatic|hexagonal|columnar|pyramidal|crystal|euhedral|bipyramidal|scalenohedral)\b"),
        ("needles_fibrous", r"\b(acicular|fibrous|needle|radiating|bladed|capillary|asbestiform)\b"),
        ("plates_sheets", r"\b(platy|micaceous|foliated|lamellar|scaly|books|flaky|rosette)\b"),
        ("rounded_botryoidal", r"\b(botryoidal|reniform|mammillary|globular|nodular|stalactitic|concretionary|oolitic|crust|druse|drusy)\b"),
        ("massive_granular", r"\b(massive|granular|compact|earthy|amorphous|cryptocrystalline|vein|disseminated)\b"),
    ]
    found = [key for key, pat in mapping if re.search(pat, t)]
    return found or None


def parse_tenacity(text: str) -> Optional[List[str]]:
    if not text:
        return None
    t = text.lower()
    mapping = [
        ("brittle", r"\b(brittle|friable|crumbly)\b"),
        ("elastic_flexible", r"\b(elastic|flexible)\b"),
        ("malleable_ductile", r"\b(malleable|ductile)\b"),
        ("sectile", r"\b(sectile)\b"),
    ]
    found = [key for key, pat in mapping if re.search(pat, t)]
    return found or None


def fetch_macrostrat_priors() -> Dict[str, int]:
    """Fetch empirical geologic unit counts (t_units) for rocks from Macrostrat (CC-BY 4.0)."""
    data = fetch_json("https://macrostrat.org/api/v2/defs/lithologies?all")
    counts = {}
    for row in data.get("success", {}).get("data", []):
        name = (row.get("name") or "").strip().lower().replace(" ", "_")
        counts[name] = int(row.get("t_units") or 0)
    return counts


def build_expanded_characters(base_chars: dict) -> dict:
    chars = json.loads(json.dumps(base_chars))
    # Add blue to main_colour (needed for azurite, sodalite, kyanite, turquoise, etc.)
    if "blue" not in chars["main_colour"]["values"]:
        chars["main_colour"]["values"]["blue"] = "Blue or turquoise"

    # Add 4 traits driven directly by Wikipedia {{Infobox mineral}}
    chars["transparency"] = {
        "prompt": "Hold a thin edge up to the light. Does light pass through it?",
        "cost": 1,
        "values": {
            "transparent": "Transparent (you can see through it)",
            "translucent": "Translucent (glows at thin edges, cloudy)",
            "opaque": "Opaque (blocks light completely)",
        },
    }
    chars["crystal_shape"] = {
        "prompt": "Do you see a recognizable crystal shape or growth pattern?",
        "cost": 1,
        "values": {
            "cubic_blocky": "Cubes, octahedra, or blocky flat-sided crystals",
            "prismatic_points": "Elongated prisms, columns, or pointed crystals",
            "needles_fibrous": "Needles, blades, or fibrous strands",
            "plates_sheets": "Flat plates, scales, or book-like sheets",
            "rounded_botryoidal": "Rounded grape-like, kidney-shaped, or crusty bumps",
            "massive_granular": "Massive or granular chunk, no obvious crystal form",
        },
    }
    chars["tenacity"] = {
        "prompt": "How does it behave when scratched, bent, or tapped?",
        "cost": 2,
        "values": {
            "brittle": "Brittle (chips or shatters cleanly)",
            "elastic_flexible": "Flexible or springy thin sheets/fibres",
            "malleable_ductile": "Dents or bends like soft metal without breaking",
            "sectile": "Can be shaved with a knife blade",
        },
    }
    chars["streak"] = {
        "prompt": "If you rub it on unglazed porcelain (back of a tile), what colour powder does it leave?",
        "cost": 3,
        "values": {
            "white_or_clear": "White or colourless",
            "black_or_grey": "Black or dark grey",
            "red_or_brown": "Red, rust, or brown",
            "yellow": "Yellow or ochre",
            "green_or_blue": "Green or blue",
        },
    }
    return chars


def benchmark_js(circuit_path: str, ui_path: str) -> dict:
    driver = r"""
const fs = require("fs");
const { performance } = require("perf_hooks");
const { CompiledCircuit, Session } = require(process.argv[1]);
const circuitJson = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const uiJson = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));

const circuit = new CompiledCircuit(circuitJson);
const session = new Session(circuit, uiJson);

// Warm up
for (let i = 0; i < 20; i++) {
  session.posterior();
  session.valueOfInformation();
}

const N_POST = 500;
const t0 = performance.now();
for (let i = 0; i < N_POST; i++) session.posterior();
const postMs = (performance.now() - t0) / N_POST;

const N_VOI = 50;
const t1 = performance.now();
for (let i = 0; i < N_VOI; i++) session.valueOfInformation();
const voiMs = (performance.now() - t1) / N_VOI;

const zeroPost = Object.fromEntries(session.posterior().map((c) => [c.name, c.posterior]));
const topVoi = session.valueOfInformation().slice(0, 5);

process.stdout.write(JSON.stringify({ post_ms: postMs, voi_ms: voiMs, zero_post: zeroPost, top_voi: topVoi }));
"""
    proc = subprocess.run(
        ["node", "-e", driver, EVAL_JS, circuit_path, ui_path],
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(proc.stdout)


def main() -> None:
    base_chars = load("characters.yaml")
    base_rocks = load("rocks.yaml")
    expanded_chars = build_expanded_characters(base_chars)

    print(f"Fetching {len(MINERAL_LIST)} Wikipedia mineral infoboxes...")
    titles = [t for _, t, _ in MINERAL_LIST]
    infoboxes = fetch_wikipedia_infoboxes(titles)
    print(f"Parsed {{Infobox mineral}} on {len(infoboxes)} / {len(MINERAL_LIST)} articles.")

    print("Fetching Macrostrat lithology unit counts...")
    macro_counts = fetch_macrostrat_priors()

    # Keep the 22 curated rocks (igneous, sedimentary, metamorphic) + agate_or_jasper from base_rocks
    # and calibrate rock priors smoothly using log1p(Macrostrat t_units) where available
    rock_keys = [
        "granite", "basalt", "gabbro", "rhyolite", "andesite", "obsidian", "pumice", "scoria",
        "sandstone", "shale", "limestone", "conglomerate", "breccia", "chert", "coal",
        "quartzite", "marble", "slate", "schist", "gneiss", "serpentinite", "soapstone",
        "agate_or_jasper",
    ]
    expanded_taxa: Dict[str, dict] = {}
    for rk in rock_keys:
        spec = json.loads(json.dumps(base_rocks[rk]))
        # Use Macrostrat t_units to anchor rock encounter priors if present
        tu = macro_counts.get(rk, 0)
        if tu > 0:
            spec["prior"] = round(max(1.5, math.log1p(tu) * 1.15), 2)
        # Rocks are opaque in hand sample (except thin obsidian/chert/agate)
        if rk in ("obsidian", "chert", "agate_or_jasper"):
            spec["transparency"] = ["translucent", "opaque"]
        else:
            spec["transparency"] = ["opaque"]
        expanded_taxa[rk] = spec

    # Parse Wikipedia minerals
    parse_stats = {k: 0 for k in ["hardness", "heft", "main_colour", "shine", "broken_edge", "transparency", "crystal_shape", "tenacity", "streak"]}
    skipped = []

    for key, title, prior in MINERAL_LIST:
        ib = infoboxes.get(title)
        if not ib:
            skipped.append((key, title, "no Infobox mineral"))
            continue

        entry: Dict[str, object] = {"prior": prior}
        h = parse_mohs(ib.get("mohs", ""))
        heft = parse_gravity_to_heft(ib.get("gravity", ""))
        col = parse_color(ib.get("color", ""))
        shine = parse_luster(ib.get("luster", ""))
        edge = parse_broken_edge(ib.get("cleavage", ""), ib.get("fracture", ""))
        trans = parse_diaphaneity(ib.get("diaphaneity", ""))
        habit = parse_habit(ib.get("habit", ""))
        ten = parse_tenacity(ib.get("tenacity", ""))
        streak = parse_streak(ib.get("streak", ""))

        # Require at least 4 parsed traits so every entry is genuinely identifiable
        parsed_fields = {
            "hardness": h,
            "heft": heft,
            "main_colour": col,
            "shine": shine,
            "broken_edge": edge,
            "transparency": trans,
            "crystal_shape": habit,
            "tenacity": ten,
            "streak": streak,
        }
        non_empty = {k: v for k, v in parsed_fields.items() if v}
        if len(non_empty) < 4:
            skipped.append((key, title, f"only {len(non_empty)} traits parsed"))
            continue

        for k, v in non_empty.items():
            entry[k] = v
            parse_stats[k] += 1

        # Give imported minerals realistic `appearance` sets so rocks do not get an
        # unearned likelihood boost when the user answers `appearance`.
        app = ["one_solid_material", "crystals_in_finer_rock"]
        if shine and "glassy" in shine:
            app.append("glassy_smooth")
        if (edge and "splits_into_sheets" in edge) or (habit and "plates_sheets" in habit):
            app.append("layered_striped")
        entry["appearance"] = app

        # Minerals typically lack volcanic bubbles
        entry["holes"] = ["none"]
        if key in ("magnetite", "pyrrhotite"):
            entry["magnetic"] = ["yes"]
        elif key not in ("ilmenite", "hematite", "chromite"):
            entry["magnetic"] = ["no"]

        expanded_taxa[key] = entry

    # Hand-curated fallbacks for high-profile minerals whose Wikipedia pages use
    # {{Infobox element}} or {{Infobox mineral group}} instead of {{Infobox mineral}}.
    FALLBACK_MINERALS = {
        "native_gold": {
            "prior": 0.6,
            "hardness": ["very_soft", "soft"],
            "appearance": ["one_solid_material", "crystals_in_finer_rock"],
            "main_colour": ["gold_metallic"],
            "shine": ["metallic"],
            "heft": ["heavy_for_size"],
            "broken_edge": ["rough_blocky"],
            "holes": ["none"],
            "transparency": ["opaque"],
            "crystal_shape": ["massive_granular", "cubic_blocky"],
            "tenacity": ["malleable_ductile"],
            "streak": ["yellow"],
            "magnetic": ["no"],
        },
        "native_silver": {
            "prior": 0.5,
            "hardness": ["very_soft", "soft"],
            "appearance": ["one_solid_material", "crystals_in_finer_rock"],
            "main_colour": ["silver_metallic", "grey"],
            "shine": ["metallic"],
            "heft": ["heavy_for_size"],
            "broken_edge": ["rough_blocky"],
            "holes": ["none"],
            "transparency": ["opaque"],
            "crystal_shape": ["massive_granular", "needles_fibrous", "cubic_blocky"],
            "tenacity": ["malleable_ductile"],
            "streak": ["white_or_clear", "black_or_grey"],
            "magnetic": ["no"],
        },
        "biotite": {
            "prior": 3.5,
            "hardness": ["very_soft", "soft"],
            "appearance": ["layered_striped", "one_solid_material", "crystals_in_finer_rock"],
            "main_colour": ["black", "red_or_brown", "green"],
            "shine": ["pearly_silky", "glassy"],
            "heft": ["average"],
            "broken_edge": ["splits_into_sheets"],
            "holes": ["none"],
            "transparency": ["translucent", "opaque"],
            "crystal_shape": ["plates_sheets"],
            "tenacity": ["elastic_flexible"],
            "streak": ["white_or_clear"],
            "magnetic": ["no"],
        },
        "chlorite": {
            "prior": 2.5,
            "hardness": ["very_soft", "soft"],
            "appearance": ["layered_striped", "one_solid_material"],
            "main_colour": ["green", "black"],
            "shine": ["pearly_silky", "dull_earthy", "glassy"],
            "heft": ["average"],
            "broken_edge": ["splits_into_sheets"],
            "holes": ["none"],
            "transparency": ["translucent", "opaque"],
            "crystal_shape": ["plates_sheets", "massive_granular"],
            "tenacity": ["elastic_flexible"],
            "streak": ["white_or_clear", "green_or_blue"],
            "magnetic": ["no"],
        },
        "aragonite": {
            "prior": 2.0,
            "hardness": ["soft", "medium"],
            "appearance": ["one_solid_material", "crystals_in_finer_rock", "glassy_smooth"],
            "main_colour": ["white_or_clear", "yellow_or_tan", "grey", "red_or_brown", "blue"],
            "shine": ["glassy", "waxy_greasy"],
            "heft": ["average"],
            "broken_edge": ["curved_shell_shaped", "flat_shiny_faces"],
            "holes": ["none"],
            "transparency": ["transparent", "translucent"],
            "crystal_shape": ["prismatic_points", "needles_fibrous", "rounded_botryoidal"],
            "tenacity": ["brittle"],
            "streak": ["white_or_clear"],
            "magnetic": ["no"],
        },
    }
    for fkey, fspec in FALLBACK_MINERALS.items():
        if fkey not in expanded_taxa:
            expanded_taxa[fkey] = fspec

    print(f"\nExpanded catalog: {len(expanded_taxa)} taxa ({len(rock_keys)} rocks + {len(expanded_taxa) - len(rock_keys)} Wikipedia minerals)")
    print(f"Skipped: {len(skipped)}")
    if skipped:
        for s in skipped[:10]:
            print("  skipped:", s)

    n_min = len(expanded_taxa) - len(rock_keys)
    print("\nWikipedia mineral trait parse rates:")
    for k, cnt in parse_stats.items():
        print(f"  {k:15s}: {cnt:3d} / {n_min} ({100.0 * cnt / max(1, n_min):.1f}%)")

    # Validate & write YAML
    validate(expanded_chars, expanded_taxa)
    os.makedirs(OUT_DATA, exist_ok=True)
    with open(os.path.join(OUT_DATA, "characters.yaml"), "w", encoding="utf-8") as fh:
        yaml.safe_dump(expanded_chars, fh, sort_keys=False, allow_unicode=True)
    with open(os.path.join(OUT_DATA, "rocks.yaml"), "w", encoding="utf-8") as fh:
        yaml.safe_dump(expanded_taxa, fh, sort_keys=False, allow_unicode=True)

    # Compile with modenexus
    compiled, names, constraints, elapsed = build(expanded_chars, expanded_taxa)
    stats = compiled.circuit.stats()

    os.makedirs(OUT_DIST, exist_ok=True)
    circuit_path = os.path.join(OUT_DIST, "rocks.circuit.json")
    ui_path = os.path.join(OUT_DIST, "rocks.ui.json")
    compiled.save(circuit_path)

    from rockhounds.build import ui_asset
    with open(ui_path, "w", encoding="utf-8") as fh:
        json.dump(ui_asset(expanded_chars, expanded_taxa), fh, separators=(",", ":"))

    # Verify zero-evidence prior recovery & Python vs JS parity
    py_session = Session.load(OUT_DIST)
    t_py0 = time.perf_counter()
    py_post_list = py_session.posterior()
    py_post_ms = (time.perf_counter() - t_py0) * 1000.0
    t_py1 = time.perf_counter()
    py_voi = py_session.value_of_information()
    py_voi_ms = (time.perf_counter() - t_py1) * 1000.0

    with open(ui_path, "r", encoding="utf-8") as fh:
        declared = json.load(fh)["declared_priors"]

    py_post = {c.name: c.posterior for c in py_post_list}
    max_prior_err = max(abs(py_post[k] - declared[k]) for k in declared)

    js_bench = benchmark_js(circuit_path, ui_path)
    max_js_parity_err = max(abs(js_bench["zero_post"][k] - py_post[k]) for k in py_post)

    print("\n=== EXPANDED GUIDE BENCHMARK ===")
    print(f"taxa            : {len(names)}")
    print(f"characters      : {len(expanded_chars)}")
    print(f"constraints     : {constraints}")
    print(f"compile time    : {elapsed * 1000.0:.2f} ms")
    print(f"circuit nodes   : {stats['nodes']}  edges: {compiled.circuit.num_edges}  weight slots: {compiled.circuit.num_weight_slots}")
    print(f"circuit JSON    : {os.path.getsize(circuit_path) / 1024:.2f} KB")
    print(f"ui JSON         : {os.path.getsize(ui_path) / 1024:.2f} KB")
    print(f"Python posterior: {py_post_ms:.2f} ms   VOI: {py_voi_ms:.1f} ms")
    print(f"Node.js 2-pass  : {js_bench['post_ms']:.4f} ms   VOI: {js_bench['voi_ms']:.3f} ms")
    print(f"max prior err   : {max_prior_err:.3e} (target <= 1e-12)")
    print(f"JS vs Py parity : {max_js_parity_err:.3e} (target <= 1e-10)")
    print("Top 5 cold-start questions (VOI / cost):")
    for q in js_bench["top_voi"]:
        print(f"  {q['question']:15s}: VOI={q['voi']:.4f} nats, VOI/cost={q['voiPerCost']:.4f}")


if __name__ == "__main__":
    main()
