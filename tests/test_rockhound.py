"""Does it actually identify rocks, and does it survive a wrong answer?

Scenarios are written as a field user would answer them, not as the matrix
stores them -- each one is a plausible set of observations from someone holding
the specimen outdoors.
"""
from __future__ import annotations

import copy
import json
import math
import os

import pytest

from rockhounds.build import load as load_yaml, validate
from rockhounds.engine import CONFIDENCE, DEFAULT_DIST, Session

DIST = DEFAULT_DIST


@pytest.fixture(scope="module")
def loaded():
    if not os.path.exists(os.path.join(DIST, "rocks.circuit.json")):
        pytest.skip("run `python -m rockhounds.build` first")
    return Session.load(DIST)


def fresh(loaded):
    return loaded.fork([])


def play(loaded, observations, confidence="sure"):
    s = fresh(loaded)
    for q, label in observations:
        s.answer(q, label, confidence)
    return s


# --------------------------------------------------------------------------
# it identifies things
# --------------------------------------------------------------------------

SCENARIOS = [
    ("granite", [
        ("appearance", "Speckled -- you can see separate grains of different colours"),
        ("main_colour", "Pink"),
        ("hardness", "Nothing marks it, and it scratches glass"),
        ("shine", "Glassy or sparkly, like quartz"),
    ]),
    ("obsidian", [
        ("appearance", "Smooth and glassy, like a broken bottle"),
        ("main_colour", "Black or very dark"),
        ("broken_edge", "Smooth curved scoops, like broken glass"),
        ("feel", "Smooth"),
    ]),
    ("limestone", [
        ("appearance", "All one material, no separate grains or crystals visible"),
        ("main_colour", "Grey"),
        ("hardness", "A coin scratches it, fingernail doesn't"),
        ("shine", "Dull, like a house brick"),
        ("heft", "About what you'd expect"),
    ]),
    ("pyrite", [
        ("main_colour", "Brassy gold, like metal"),
        ("shine", "Like polished metal"),
        ("heft", "Surprisingly heavy"),
        ("hardness", "Nothing marks it, and it scratches glass"),
    ]),
    ("quartz", [
        ("appearance", "All one material, no separate grains or crystals visible"),
        ("main_colour", "White or colourless"),
        ("shine", "Glassy or sparkly, like quartz"),
        ("hardness", "Nothing marks it, and it scratches glass"),
        ("broken_edge", "Smooth curved scoops, like broken glass"),
    ]),
    ("pumice", [
        ("holes", "Full of bubbles, like a sponge"),
        ("heft", "Surprisingly light"),
        ("main_colour", "White or colourless"),
    ]),
    ("magnetite", [
        ("main_colour", "Black or very dark"),
        ("shine", "Like polished metal"),
        ("heft", "Surprisingly heavy"),
        ("magnetic", "The needle moves"),
    ]),
    ("soapstone", [
        ("feel", "Soapy or slippery"),
        ("hardness", "My fingernail scratches it"),
        ("main_colour", "Grey"),
        # without this, gypsum wins on prior and it is right to: a grey
        # fingernail-soft slippery rock really could be gypsum. The blocky
        # break is what separates them, and it is what VOI asks for next.
        ("broken_edge", "Rough and blocky, no pattern"),
    ]),
    ("sandstone", [
        ("appearance", "Made of sand-sized grains stuck together"),
        ("main_colour", "Yellow, cream or tan"),
        ("feel", "Gritty, grains come off on your hand"),
        ("shine", "Dull, like a house brick"),
    ]),
    ("slate", [
        ("appearance", "Layers, bands or stripes running through it"),
        ("broken_edge", "Peels or splits into thin flat sheets"),
        ("main_colour", "Grey"),
        ("hardness", "A steel key scratches it, a coin doesn't"),
        ("shine", "Dull, like a house brick"),
    ]),
    # the other side of the same discriminator: identical answers except that a
    # coin marks it, which should land on shale rather than slate
    ("shale", [
        ("appearance", "Layers, bands or stripes running through it"),
        ("broken_edge", "Peels or splits into thin flat sheets"),
        ("main_colour", "Grey"),
        ("hardness", "A coin scratches it, fingernail doesn't"),
        ("shine", "Dull, like a house brick"),
    ]),
]


@pytest.mark.parametrize("expected,observations", SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_scenario_identifies_the_right_rock(loaded, expected, observations):
    s = play(loaded, observations)
    ranked = s.posterior()
    assert ranked, "no candidate survived the observations"
    top = ranked[0]
    assert top.name == expected, (
        f"got {top.name} ({top.posterior:.3f}); "
        f"top 3 = {[(c.name, round(c.posterior, 3)) for c in ranked[:3]]}"
    )


def test_no_evidence_posterior_equals_the_declared_priors(loaded):
    """The breadth correction in build.py, checked end to end.

    Without it, an entry's mass on unanswered characters scales with how many
    values it permits, so loosely written entries silently outrank carefully
    written ones -- measured at 6x versus 0.02x of declared prior on this
    matrix. This is the regression test for that.
    """
    with open(os.path.join(DIST, "rocks.ui.json"), encoding="utf-8") as fh:
        declared = json.load(fh)["declared_priors"]
    actual = {c.name: c.posterior for c in fresh(loaded).posterior()}
    assert set(actual) == set(declared)
    for name, want in declared.items():
        assert actual[name] == pytest.approx(want, abs=1e-12), name


@pytest.mark.parametrize("expected,observations", SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_posterior_is_a_distribution(loaded, expected, observations):
    ranked = play(loaded, observations).posterior()
    assert math.fsum(c.posterior for c in ranked) == pytest.approx(1.0, abs=1e-9)
    assert all(0.0 <= c.posterior <= 1.0 for c in ranked)


# --------------------------------------------------------------------------
# it survives a wrong answer -- the whole point of soft evidence
# --------------------------------------------------------------------------

WRONG_SHINE = ("shine", "Like polished metal")   # granite is never metallic

GRANITE_REST = [
    ("appearance", "Speckled -- you can see separate grains of different colours"),
    ("main_colour", "Pink"),
    ("hardness", "Nothing marks it, and it scratches glass"),
    ("broken_edge", "Rough and blocky, no pattern"),
]


def test_clamping_a_wrong_answer_eliminates_the_truth(loaded):
    """Baseline: this is what a dichotomous key does, and why it fails people.

    'certain' is the only confidence level that clamps, so it reproduces
    key-style behaviour -- and gets the answer wrong.
    """
    s = fresh(loaded)
    s.answer(*WRONG_SHINE, confidence="certain")
    for q, label in GRANITE_REST:
        s.answer(q, label, "certain")
    assert "granite" not in s.strict_survivors()
    ranked = s.posterior()
    assert not ranked or ranked[0].name != "granite"


def test_a_hedged_wrong_answer_still_recovers_granite(loaded):
    """Same wrong observation, marked as a guess: the truth must survive."""
    s = fresh(loaded)
    s.answer(*WRONG_SHINE, confidence="guessing")
    for q, label in GRANITE_REST:
        s.answer(q, label, "sure")
    ranked = s.posterior()
    assert ranked[0].name == "granite", (
        f"top 3 = {[(c.name, round(c.posterior, 3)) for c in ranked[:3]]}"
    )


def test_confidence_moves_the_posterior_monotonically(loaded):
    """More hedging on a wrong answer means more surviving mass on the truth."""
    got = []
    for conf in ("sure", "probably", "guessing"):
        s = fresh(loaded)
        s.answer(*WRONG_SHINE, confidence=conf)
        for q, label in GRANITE_REST:
            s.answer(q, label, "sure")
        post = {c.name: c.posterior for c in s.posterior()}
        got.append(post.get("granite", 0.0))
    assert got == sorted(got), f"granite posterior by confidence: {got}"


def test_soft_evidence_never_zeroes_a_candidate(loaded):
    s = fresh(loaded)
    s.answer(*WRONG_SHINE, confidence="guessing")
    assert all(c.posterior > 0.0 for c in s.posterior())


# --------------------------------------------------------------------------
# question selection
# --------------------------------------------------------------------------

def test_first_question_is_free_not_the_compass(loaded):
    """The compass test costs 4; something free must outrank it cold."""
    s = fresh(loaded)
    q = s.next_question()
    assert q is not None
    assert q.cost == 1, f"opened with {q.name} (cost {q.cost})"


def test_cost_weighting_changes_the_order(loaded):
    """magnetic is informative but expensive; it must rank higher on raw VOI
    than on VOI-per-cost."""
    s = fresh(loaded)
    ranked = s.value_of_information()
    by_raw = [n for n, _, _ in sorted(ranked, key=lambda t: -t[1])]
    by_cost = [n for n, _, _ in ranked]
    assert by_raw != by_cost
    assert by_cost.index("magnetic") >= by_raw.index("magnetic")


def test_questions_are_not_repeated(loaded):
    s = fresh(loaded)
    asked = []
    for _ in range(len(s.questions)):
        q = s.next_question()
        if q is None:
            break
        assert q.name not in asked
        asked.append(q.name)
        s.answer(q.name, q.options[0]["label"])
    assert len(asked) == len(set(asked))


def test_session_terminates(loaded):
    """The loop must stop, and stop before exhausting every question when the
    answer is already clear."""
    s = fresh(loaded)
    for _ in range(20):
        q = s.next_question()
        if q is None:
            break
        s.answer(q.name, q.options[0]["label"])
    assert s.next_question() is None
    assert len(s.answered()) <= len(s.questions)


def test_skipping_contributes_no_evidence(loaded):
    """A skip must not be asked again, and must not shift the posterior."""
    before = {c.name: c.posterior for c in fresh(loaded).posterior()}

    s = fresh(loaded)
    first = s.next_question()
    s.skip(first.name)
    after = {c.name: c.posterior for c in s.posterior()}

    assert after.keys() == before.keys()
    for name in before:
        assert after[name] == pytest.approx(before[name], abs=1e-12), name
    assert s.next_question().name != first.name
    assert first.name not in s.remaining()


def test_skipping_everything_terminates_without_error(loaded):
    s = fresh(loaded)
    for _ in range(len(s.questions) + 1):
        q = s.next_question()
        if q is None:
            break
        s.skip(q.name)
    assert s.next_question() is None
    assert s.posterior()
    assert s.contradicted() is False


def test_voi_is_non_negative_and_bounded(loaded):
    s = play(loaded, SCENARIOS[0][1][:2])
    base = s.posterior()
    h = -math.fsum(c.posterior * math.log(c.posterior) for c in base if c.posterior > 0)
    for name, voi, _ in s.value_of_information():
        assert voi >= -1e-9, f"{name}: {voi}"
        assert voi <= h + 1e-9, f"{name}: VOI {voi} exceeds entropy {h}"


# --------------------------------------------------------------------------
# explanation
# --------------------------------------------------------------------------

def test_counterfactual_names_a_real_alternative(loaded):
    s = play(loaded, SCENARIOS[0][1])          # granite
    flips = s.counterfactuals()
    assert flips, "no single answer change could alter the verdict"
    for question, alt_label, becomes in flips:
        assert question in s.questions
        assert alt_label in s.questions[question].labels()
        assert becomes != "granite"


def test_discriminators_are_unanswered_questions(loaded):
    s = play(loaded, SCENARIOS[0][1][:2])
    ranked = s.posterior()
    disc = s.discriminators(ranked[0].name, ranked[1].name)
    assert disc
    remaining = set(s.remaining())
    assert all(name in remaining for name, _ in disc)


# --------------------------------------------------------------------------
# contradictions
# --------------------------------------------------------------------------

def test_impossible_combination_is_reported_not_guessed(loaded):
    """No entry is brassy gold, fingernail-soft, light AND metallic. The app must
    be able to say 'nothing I know matches all of that' -- which is what
    strict_survivors is for. The soft posterior still ranks near-misses, on
    purpose, but contradicted() flags that they are all near-misses."""
    s = fresh(loaded)
    s.answer("main_colour", "Brassy gold, like metal")
    s.answer("hardness", "My fingernail scratches it")
    s.answer("heft", "Surprisingly light")
    s.answer("shine", "Like polished metal")

    assert s.strict_survivors() == []
    assert s.contradicted() is True
    # and it still offers the closest guesses rather than a blank screen
    assert s.posterior()


def test_a_consistent_specimen_is_not_flagged_as_contradicted(loaded):
    for _, observations in SCENARIOS:
        s = play(loaded, observations)
        assert s.contradicted() is False, observations
        assert s.strict_survivors()


# --------------------------------------------------------------------------
# build-time vocabulary validation
# --------------------------------------------------------------------------

def test_validator_rejects_matrix_errors():
    chars = load_yaml("characters.yaml")
    rocks = load_yaml("rocks.yaml")

    # unknown character
    bad = copy.deepcopy(rocks)
    bad["granite"]["smell"] = ["earthy"]
    with pytest.raises(SystemExit, match="unknown character 'smell'"):
        validate(chars, bad)

    # unknown categorical label
    bad = copy.deepcopy(rocks)
    bad["granite"]["shine"] = ["neon"]
    with pytest.raises(SystemExit, match="unknown values"):
        validate(chars, bad)

    # unknown hardness band
    bad = copy.deepcopy(rocks)
    bad["granite"]["hardness"] = ["diamond_hard"]
    with pytest.raises(SystemExit, match="unknown bands"):
        validate(chars, bad)

    # empty allowed list
    bad = copy.deepcopy(rocks)
    bad["granite"]["shine"] = []
    with pytest.raises(SystemExit, match="empty value list"):
        validate(chars, bad)

    # missing prior
    bad = copy.deepcopy(rocks)
    del bad["granite"]["prior"]
    with pytest.raises(SystemExit, match="missing prior"):
        validate(chars, bad)

    # dead unconstrained character
    bad_chars = copy.deepcopy(chars)
    bad_chars["unused_trait"] = {"prompt": "Unused?", "values": {"a": "A", "b": "B"}}
    with pytest.raises(SystemExit, match="never constrained"):
        validate(bad_chars, rocks)
