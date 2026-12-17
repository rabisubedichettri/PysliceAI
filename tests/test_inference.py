from engine.inference import ForwardChainer, Rule, tutoring_rules


def run(facts):
    wm, trace = ForwardChainer(tutoring_rules()).run(facts)
    return wm, [f.rule for f in trace]


def test_chaining_and_negation():
    rules = [Rule("a", [("p", "?x")], [("q", "?x")], "{x}", salience=2),
             Rule("b", [("q", "?x")], [("r", "?x")], "{x}", unless=[("block", "?x")], salience=1)]
    wm, trace = ForwardChainer(rules).run({("p", 1), ("p", 2), ("block", 2)})
    assert ("r", 1) in wm and ("r", 2) not in wm
    assert [f.rule for f in trace].count("a") == 2


def test_single_new_hypothesis_needs_confirmation():
    wm, fired = run({("answer", "incorrect"), ("targets", "StepValue"), ("matches", "ignores_step")})
    assert ("suspect", "ignores_step") in wm and ("to_confirm", "ignores_step") in wm
    assert ("confirmed", "ignores_step") not in wm


def test_repeated_evidence_confirms_and_triggers_ontology_rules():
    wm, fired = run({("answer", "incorrect"), ("targets", "StepValue"), ("matches", "ignores_step"),
                     ("prior_evidence", "ignores_step"), ("affects", "ignores_step", "StepValue"),
                     ("remediated_by", "ignores_step", "ACT_Step"), ("prerequisite", "StepValue", "ExclusiveStop")})
    assert ("confirmed", "ignores_step") in wm
    assert ("recommend_activity", "ACT_Step") in wm
    assert ("review_prerequisite", "ExclusiveStop") in wm


def test_mastered_prerequisite_is_not_reviewed():
    wm, _ = run({("answer", "incorrect"), ("targets", "StepValue"), ("matches", "ignores_step"),
                 ("prior_evidence", "ignores_step"), ("affects", "ignores_step", "StepValue"),
                 ("prerequisite", "StepValue", "ExclusiveStop"), ("mastered", "ExclusiveStop")})
    assert ("review_prerequisite", "ExclusiveStop") not in wm


def test_ambiguity_requests_followup_and_blocks_suspicion():
    wm, _ = run({("answer", "incorrect"), ("targets", "X"), ("matches", "m1"), ("matches", "m2")})
    assert ("need_followup", "discriminate") in wm
    assert not any(f[0] == "suspect" for f in wm)


def test_unclassified_error():
    wm, _ = run({("answer", "incorrect"), ("targets", "StepValue")})
    assert ("unclassified_error", "StepValue") in wm
