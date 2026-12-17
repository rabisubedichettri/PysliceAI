"""A small, explainable forward-chaining production-rule engine.

* Working memory: a set of ground facts (tuples), e.g. ("matches", "ignores_step").
* Rules: IF all condition patterns match (variables start with '?'), optional
  negated patterns do NOT match, and optional tests hold, THEN assert facts.
* Control: stratified by salience - rules of higher salience run to a fixpoint
  before lower ones, so negation ("not") only looks at facts that can no longer
  change (as in CLIPS-style conflict resolution).
* Explanation: every firing is recorded with its bindings and a human-readable
  justification, giving a complete "why" trace for the XAI panel.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable

Fact = tuple
Bindings = dict


def _is_var(x) -> bool:
    return isinstance(x, str) and x.startswith("?")


def _unify(pattern: Fact, fact: Fact, b: Bindings) -> Bindings | None:
    if len(pattern) != len(fact):
        return None
    out = dict(b)
    for p, f in zip(pattern, fact):
        if _is_var(p):
            if p in out and out[p] != f:
                return None
            out[p] = f
        elif p != f:
            return None
    return out


def _subst(pattern: Fact, b: Bindings) -> Fact:
    return tuple(b.get(p, p) if _is_var(p) else p for p in pattern)


@dataclass
class Rule:
    name: str
    when: list[Fact]
    then: list[Fact]
    explain: str
    unless: list[Fact] = field(default_factory=list)
    test: Callable[[Bindings], bool] | None = None
    salience: int = 0


@dataclass
class Firing:
    rule: str
    bindings: dict
    derived: list[Fact]
    explanation: str


class ForwardChainer:
    def __init__(self, rules: Iterable[Rule]):
        self.rules = sorted(rules, key=lambda r: -r.salience)

    def _matches(self, rule: Rule, facts: set[Fact]):
        partial = [{}]
        for pattern in rule.when:
            partial = [nb for b in partial for f in facts
                       if (nb := _unify(pattern, f, b)) is not None]
            if not partial:
                return []
        result = []
        for b in partial:
            if any(_unify(_subst(neg, b), f, b) is not None for neg in rule.unless for f in facts):
                continue
            if rule.test and not rule.test(b):
                continue
            result.append(b)
        return result

    def run(self, facts: Iterable[Fact]) -> tuple[set[Fact], list[Firing]]:
        wm: set[Fact] = set(facts)
        trace: list[Firing] = []
        fired: set[tuple] = set()          # refraction: each instantiation fires once
        for level in sorted({r.salience for r in self.rules}, reverse=True):
            stratum = [r for r in self.rules if r.salience == level]
            changed = True
            while changed:
                changed = False
                for rule in stratum:
                    for b in self._matches(rule, wm):
                        key = (rule.name, tuple(sorted(b.items())))
                        if key in fired:
                            continue
                        fired.add(key)
                        new = [_subst(t, b) for t in rule.then]
                        new = [f for f in new if f not in wm]
                        wm.update(new)
                        if new:
                            changed = True
                        clean = {k[1:]: v for k, v in b.items()}
                        trace.append(Firing(rule.name, clean, new, rule.explain.format(**clean)))
        return wm, trace


# ---------------------------------------------------------------------------
# PySlice AI diagnostic and pedagogical rule base
# ---------------------------------------------------------------------------
def tutoring_rules() -> list[Rule]:
    return [
        # --- stratum 1: interpret the evidence --------------------------------
        Rule("R1_CorrectEvidence", [("answer", "correct"), ("targets", "?c")],
             [("evidence_for", "?c")],
             "The answer is correct, so it counts as evidence of knowing concept {c}.", salience=50),
        Rule("R2_AmbiguousHypotheses", [("matches", "?m1"), ("matches", "?m2")],
             [("ambiguous", "?m1"), ("ambiguous", "?m2"), ("need_followup", "discriminate")],
             "Your answer is predicted by BOTH misconception {m1} and {m2}, so the evidence alone cannot tell them apart.",
             test=lambda b: b["?m1"] < b["?m2"], salience=50),
        Rule("R3_UnclassifiedError", [("answer", "incorrect"), ("targets", "?c")],
             [("unclassified_error", "?c"), ("recommend_worked_example", "?c")],
             "The answer is incorrect but matches no known misconception for concept {c}; it may be a slip, so a worked example is suggested.",
             unless=[("matches", "?any")], salience=50),
        Rule("R4_ResolveEvidence", [("answer", "correct"), ("active", "?m"), ("discriminates", "?m")],
             [("evidence_against", "?m")],
             "A learner holding {m} would have answered differently, so this correct answer is evidence that {m} is being overcome.",
             salience=50),
        Rule("R5_Inconclusive", [("answer", "correct"), ("active", "?m")],
             [("inconclusive_for", "?m")],
             "This question gives the same answer with or without misconception {m}, so it does not change our belief about {m}.",
             unless=[("discriminates", "?m")], salience=50),
        # --- stratum 2: form hypotheses ---------------------------------------
        Rule("R6_SingleHypothesis", [("answer", "incorrect"), ("matches", "?m")],
             [("suspect", "?m")],
             "Your answer is exactly what a learner with misconception {m} would produce.",
             unless=[("ambiguous", "?m")], salience=40),
        Rule("R7_FollowupDisambiguated", [("answer", "incorrect"), ("matches", "?m"), ("followup_for", "?m")],
             [("confirmed", "?m")],
             "The diagnostic follow-up question was designed to separate hypotheses, and your answer matched {m}.",
             unless=[("ambiguous", "?m")], salience=40),
        # --- stratum 3: confirm with history ---------------------------------
        Rule("R8_ConfirmByRepetition", [("suspect", "?m"), ("prior_evidence", "?m")],
             [("confirmed", "?m")],
             "Misconception {m} has now been observed on more than one question, so it is confirmed.", salience=30),
        Rule("R9_NeedConfirmation", [("suspect", "?m")], [("need_followup", "confirm"), ("to_confirm", "?m")],
             "{m} has been observed once; a confirmation question is scheduled before acting on it.",
             unless=[("confirmed", "?m")], salience=20),
        # --- stratum 4: pedagogical decisions (ontology-driven) ---------------
        Rule("R10_WeakConcept", [("confirmed", "?m"), ("affects", "?m", "?c")],
             [("weak_concept", "?c")],
             "Ontology: {m} affectsConcept {c}, so {c} is marked as needing review.", salience=10),
        Rule("R11_Remediate", [("confirmed", "?m"), ("remediated_by", "?m", "?a")],
             [("recommend_activity", "?a")],
             "Ontology: {m} remediatedBy {a}, so activity {a} is recommended.", salience=10),
        Rule("R12_PrerequisiteReview", [("weak_concept", "?c"), ("prerequisite", "?c", "?p")],
             [("review_prerequisite", "?p")],
             "Ontology: {c} hasPrerequisite {p}, and {p} is not yet mastered, so it is reviewed first.",
             unless=[("mastered", "?p")], salience=5),
    ]
