"""Interactive field session.

    python -m rockhounds.identify            # answer the questions yourself
    python -m rockhounds.identify --demo     # watch a scripted granite session
    python -m rockhounds.identify --trace    # show information gain per question

Everything runs against the two files in web/dist/. No network, no compilation.
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Optional, Sequence

from rockhounds.engine import CONFIDENCE, DEFAULT_DIST, Session

CONF_KEYS = ["certain", "sure", "probably", "guessing"]

DEMO = [
    ("appearance", "Speckled -- you can see separate grains of different colours", "sure"),
    ("main_colour", "Pink", "sure"),
    ("shine", "Like polished metal", "guessing"),      # deliberately wrong, hedged
    ("hardness", "Nothing marks it, and it scratches glass", "certain"),
]


def show_ranking(session: Session, limit: int = 4) -> None:
    ranked = session.posterior()
    if not ranked:
        print("  (nothing matches)")
        return
    for c in ranked[:limit]:
        bar = "#" * max(1, round(c.posterior * 28))
        print("    %-16s %5.1f%%  %s" % (c.name.replace("_", " "), c.posterior * 100, bar))
    if session.contradicted():
        print("    ! no rock matches every answer exactly -- at least one is probably off")


def report(session: Session) -> None:
    ranked = session.posterior()
    print()
    print("=" * 62)
    if not ranked:
        print("No match. The answers rule out everything in the database.")
        return

    top = ranked[0]
    print("Best match: %s   (%.0f%% confident)"
          % (top.name.replace("_", " ").upper(), top.posterior * 100))

    if session.contradicted():
        print()
        print("Caution: no entry matches all of your answers exactly, so one of")
        print("them is probably misread. The ranking assumes the least-bad set.")

    print()
    print("Based on:")
    for a in session.answers:
        hedge = "" if a.confidence == "certain" else "  (%s)" % a.confidence
        print("  - %-14s %s%s" % (a.question, a.label, hedge))

    flips = session.counterfactuals()
    if flips:
        print()
        print("What would change the answer:")
        for question, alt, becomes in flips[:3]:
            print("  - if %s were \"%s\" -> %s"
                  % (question, alt, becomes.replace("_", " ")))

    if len(ranked) > 1:
        runner = ranked[1]
        disc = session.discriminators(top.name, runner.name)
        if disc:
            print()
            print("To rule out %s, check: %s"
                  % (runner.name.replace("_", " "),
                     ", ".join(n for n, _ in disc[:3])))
    print("=" * 62)


def ask(session: Session, question, trace: bool) -> bool:
    """Returns False if the user wants to stop."""
    print()
    print(question.prompt)
    if trace:
        ranked = {n: v for n, v, _ in session.value_of_information()}
        print("  [cost %g, information gain %.3f nats]"
              % (question.cost, ranked.get(question.name, 0.0)))
    for i, opt in enumerate(question.options, 1):
        print("  %d) %s" % (i, opt["label"]))
    print("  s) skip -- I can't tell")
    print("  q) stop and show the answer")

    while True:
        raw = input("> ").strip().lower()
        if raw in ("q", "quit"):
            return False
        if raw in ("s", "skip", ""):
            session.skip(question.name)
            return True
        if raw.isdigit() and 1 <= int(raw) <= len(question.options):
            label = question.options[int(raw) - 1]["label"]
            break
        print("  (enter a number, s, or q)")

    print("  How sure are you?")
    for i, key in enumerate(CONF_KEYS, 1):
        print("    %d) %s" % (i, key))
    while True:
        raw = input("  > ").strip()
        if raw == "":
            conf = "sure"
            break
        if raw.isdigit() and 1 <= int(raw) <= len(CONF_KEYS):
            conf = CONF_KEYS[int(raw) - 1]
            break
        print("    (enter 1-4)")
    session.answer(question.name, label, conf)
    return True


def run_demo(session: Session, trace: bool) -> None:
    print("Scripted session. Note answer 3 is wrong on purpose, marked as a guess.")
    for name, label, conf in DEMO:
        q = session.questions[name]
        print()
        print("Q: %s" % q.prompt)
        print("A: %s  (%s)" % (label, conf))
        session.answer(name, label, conf)
        show_ranking(session, limit=3)
    report(session)


def main(argv: Optional[Sequence[str]] = None) -> None:
    ap = argparse.ArgumentParser(description="Interactive field rock identification CLI.")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--dist", default=DEFAULT_DIST)
    args = ap.parse_args(argv)

    if not os.path.exists(os.path.join(args.dist, "rocks.circuit.json")):
        sys.exit("run `python -m rockhounds.build` first")
    session = Session.load(args.dist)

    print("Rock identifier -- %d rocks and minerals, %d questions available"
          % (len(session.taxa), len(session.questions)))

    if args.demo:
        run_demo(session, args.trace)
        return

    while True:
        q = session.next_question()
        if q is None:
            break
        if not ask(session, q, args.trace):
            break
        print()
        print("  Current best guesses:")
        show_ranking(session)
    report(session)


if __name__ == "__main__":
    main()
