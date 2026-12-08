"""Online half: the identification session.

Loads the compiled assets and runs the ask-observe-update loop. No compilation,
no network, no floating-point heroics -- every query is a sweep over a 201-node
circuit, which is microseconds.

Three things here are not stock:

* **Soft answers.** A field answer is not evidence, it is a *report*. "Pretty
  sure it's grey" becomes a likelihood row over values, injected through
  ``log_weights_for(..., mode_priors=...)`` rather than clamped as fact. A wrong
  confident answer is recoverable; a wrong clamp is not.
* **Cost-weighted questions.** Raw information gain would happily send someone
  to fetch their phone's compass before asking what colour the rock is. Ranking
  by gain-per-unit-cost keeps free look-at-it questions first.
* **Counterfactuals.** For every answer we can say which single different answer
  would change the verdict, which is what lets a user check our reasoning
  instead of trusting it.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import modenexus as mn

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DIST = os.path.join(REPO_ROOT, "web", "dist")

# How much of the answer's probability mass the user's stated confidence keeps.
#
# Note that even "sure" leaves a little mass elsewhere. That is deliberate: a
# single confident report should never make a rock *impossible*, because people
# misread lustre and colour constantly and an app that eliminates the right
# answer on one bad reading is a dichotomous key with extra steps. "certain" is
# offered for answers that really are facts (a scratch test you performed) and
# is the only level that clamps.
CONFIDENCE = {
    "certain": 1.00,
    "sure": 0.95,
    "probably": 0.80,
    "guessing": 0.55,
}


@dataclass
class Question:
    name: str
    prompt: str
    cost: float
    kind: str
    options: List[dict]

    def labels(self) -> List[str]:
        return [o["label"] for o in self.options]


@dataclass
class Answer:
    question: str
    label: str
    value: object
    confidence: str

    @property
    def soft(self) -> bool:
        return CONFIDENCE[self.confidence] < 1.0


@dataclass
class Candidate:
    name: str
    posterior: float


@dataclass
class Session:
    system: mn.CompiledSystem
    questions: Dict[str, Question]
    answers: List[Answer] = field(default_factory=list)
    taxa: List[str] = field(default_factory=list)

    # ---------------------------------------------------------------- state

    @classmethod
    def load(cls, dist: str = DEFAULT_DIST) -> "Session":
        system = mn.CompiledSystem.load(os.path.join(dist, "rocks.circuit.json"))
        with open(os.path.join(dist, "rocks.ui.json"), "r", encoding="utf-8") as fh:
            ui = json.load(fh)
        questions = {
            name: Question(
                name=name,
                prompt=q["prompt"],
                cost=float(q["cost"]),
                kind=q["kind"],
                options=q["options"],
            )
            for name, q in ui["questions"].items()
        }
        return cls(system=system, questions=questions, taxa=list(ui["taxa"]))

    def fork(self, answers: List[Answer]) -> "Session":
        return Session(self.system, self.questions, answers, self.taxa)

    def skip(self, question: str) -> None:
        self.answers.append(Answer(question, "(skipped)", None, "guessing"))

    def answered(self) -> List[str]:
        return [a.question for a in self.answers]

    def remaining(self) -> List[str]:
        done = set(self.answered())
        return [n for n in self.questions if n not in done]

    def _split(self, skip: Optional[str] = None):
        """Answers split into hard evidence and soft likelihood rows.

        A skipped question is recorded with value None so it is not asked twice,
        and contributes nothing here.
        """
        hard: Dict[str, object] = {}
        soft: Dict[str, Dict[object, float]] = {}
        for a in self.answers:
            if a.question == skip or a.value is None:
                continue
            q = self.questions[a.question]
            keep = CONFIDENCE[a.confidence]
            if keep >= 1.0 or q.kind == "quantized":
                # numeric scratch-test answers are clamped: the band is what it is
                hard[a.question] = a.value
                continue
            others = [o["value"] for o in q.options if o["value"] != a.value]
            row = {a.value: keep}
            if others:
                spill = (1.0 - keep) / len(others)
                for v in others:
                    row[v] = spill
            soft[a.question] = row
        return hard, soft

    # ------------------------------------------------------------ inference

    def _mass(self, extra: Optional[Tuple[str, object]] = None) -> Dict[str, float]:
        """Unnormalized P(rock, evidence) per rock, as a plain dict."""
        hard, soft = self._split()
        if extra is not None:
            hard = dict(hard)
            hard[extra[0]] = extra[1]
            soft.pop(extra[0], None)
        try:
            lw = self.system.log_weights_for(hard, mode_priors=soft or None)
            ranked = self.system.ranked_map(lw, None)
        except ValueError:
            return {}
        return {modes["rock"]: math.exp(-cost) for cost, modes in ranked}

    def posterior(self) -> List[Candidate]:
        mass = self._mass()
        total = math.fsum(mass.values())
        if total <= 0.0:
            return []
        out = [Candidate(n, m / total) for n, m in mass.items()]
        out.sort(key=lambda c: -c.posterior)
        return out

    def strict_survivors(self) -> List[str]:
        """Candidates consistent with every answer taken as fact.

        Empty means no known rock matches the full answer set, i.e. either the
        specimen is outside the matrix or one answer is wrong. Reporting that is
        much more useful than silently ranking whichever entry the hedging
        happened to favour.
        """
        hard = {a.question: a.value for a in self.answers if a.value is not None}
        try:
            lw = self.system.log_weights_for(hard)
            ranked = self.system.ranked_map(lw, None)
        except ValueError:
            return []
        return [m["rock"] for cost, m in ranked if cost < math.inf]

    def contradicted(self) -> bool:
        return not self.strict_survivors()

    @staticmethod
    def _entropy(masses: Sequence[float]) -> float:
        total = math.fsum(masses)
        if total <= 0.0:
            return 0.0
        h = 0.0
        for m in masses:
            p = m / total
            if p > 0.0:
                h -= p * math.log(p)
        return h

    def value_of_information(self) -> List[Tuple[str, float, float]]:
        """[(question, voi, voi_per_cost)] best first, over unanswered questions.

        Computed here rather than via CompiledSystem.value_of_information so it
        stays correct under soft evidence, which the library's version does not
        accept.
        """
        base = self._mass()
        if not base:
            return []
        h0 = self._entropy(list(base.values()))

        out = []
        for name in self.remaining():
            q = self.questions[name]
            branches = []
            for opt in q.options:
                m = self._mass(extra=(name, opt["value"]))
                if m:
                    branches.append(list(m.values()))
            total = math.fsum(math.fsum(b) for b in branches)
            if total <= 0.0:
                continue
            expected = math.fsum(
                (math.fsum(b) / total) * self._entropy(b) for b in branches
            )
            voi = h0 - expected
            out.append((name, voi, voi / q.cost))
        out.sort(key=lambda t: -t[2])
        return out

    def next_question(self, min_gain: float = 1e-4) -> Optional[Question]:
        ranked = self.value_of_information()
        if not ranked:
            return None
        name, voi, _ = ranked[0]
        if voi < min_gain:
            return None
        return self.questions[name]

    def answer(self, question: str, label: str, confidence: str = "sure") -> None:
        q = self.questions[question]
        opt = next(o for o in q.options if o["label"] == label)
        self.answers.append(Answer(question, label, opt["value"], confidence))

    # ----------------------------------------------------------- explanation

    def discriminators(self, top: str, runner_up: str) -> List[Tuple[str, float]]:
        """Unanswered questions ranked by how well they separate two candidates."""
        out = []
        for name in self.remaining():
            q = self.questions[name]
            best = 0.0
            for opt in q.options:
                m = self._mass(extra=(name, opt["value"]))
                if not m:
                    continue
                total = math.fsum(m.values())
                if total <= 0:
                    continue
                gap = abs(m.get(top, 0.0) - m.get(runner_up, 0.0)) / total
                best = max(best, gap)
            if best > 0.0:
                out.append((name, best))
        out.sort(key=lambda t: -t[1])
        return out

    def counterfactuals(self) -> List[Tuple[str, str, str]]:
        """(question, alternative answer, resulting top candidate) for answers
        whose single change would flip the verdict."""
        current = self.posterior()
        if not current:
            return []
        top = current[0].name

        out = []
        for a in self.answers:
            q = self.questions[a.question]
            keep = [x for x in self.answers if x is not a]
            for opt in q.options:
                if opt["value"] == a.value:
                    continue
                probe = self.fork(
                    keep + [Answer(a.question, opt["label"], opt["value"], a.confidence)]
                )
                alt = probe.posterior()
                if alt and alt[0].name != top:
                    out.append((a.question, opt["label"], alt[0].name))
                    break
        return out
