"""The tutoring cycle: select question -> diagnose answer -> infer -> update model -> recommend.

Pipeline for one answer
1. Domain model: compute the correct answer and every misconception model's prediction.
2. Diagnosis: misconceptions whose prediction equals the learner's answer become hypotheses.
3. Forward chaining over facts from the answer, the student model and the ontology
   (affectsConcept, remediatedBy, hasPrerequisite) derives suspicions, confirmations,
   follow-up needs and recommendations, with an explanation for every step.
4. Student model update (BKT mastery, misconception status, XP/badges).
5. If hypotheses are ambiguous or unconfirmed, a diagnostic follow-up question is generated
   on which the competing hypotheses predict different answers.
"""
from __future__ import annotations

import re

from .inference import ForwardChainer, tutoring_rules
from .knowledge_base import KnowledgeBase
from .slicing import (DEFAULT_LIST, answers_equal, discriminating_question, evaluate,
                      matching_models, normalise_answer, parse_expr, parse_values,
                      predictions, show, trace)
from .student_model import BKTParams, StudentStore

READY = 0.6          # prerequisite probability at which a concept is unlocked
MAX_FOLLOWUP_DEPTH = 2


class Tutor:
    def __init__(self, kb: KnowledgeBase, store: StudentStore, params: BKTParams = BKTParams()):
        self.kb, self.store, self.params = kb, store, params
        self.engine = ForwardChainer(tutoring_rules())

    # ================================================================ selection
    def learning_path(self, sid: int) -> list[dict]:
        mastery = self.store.mastery(sid)
        # Concepts without questions (e.g. ListBasics) are assumed prior knowledge (scope assumption).
        for cid in self.kb.concepts:
            if not self.kb.questions_for(cid):
                mastery[cid] = 1.0
        path = []
        for cid in self.kb.concept_order():
            c = self.kb.concepts[cid]
            p = mastery.get(cid, self.params.p_init)
            prereqs = self.kb.direct_prerequisites(cid)
            unlocked = all(mastery.get(q, self.params.p_init) >= READY for q in prereqs)
            path.append({"id": cid, "label": c.label, "description": c.description, "p": round(p, 3),
                         "mastered": p >= self.params.mastery_threshold, "unlocked": unlocked,
                         "prerequisites": [self.kb.concepts[q].label for q in prereqs]})
        return path

    def _bank_payload(self, qid: str, kind: str, reason: str) -> dict:
        q = self.kb.questions[qid]
        return {"id": q.id, "values": q.values, "code": q.code, "concept": q.concept,
                "concept_label": self.kb.concepts[q.concept].label, "kind": kind,
                "reason": reason, "followup_for": [], "depth": 0}

    def next_question(self, sid: int, pending: dict | None = None, concept: str | None = None) -> dict:
        if pending:
            return pending
        answered = self.store.answered_codes(sid)
        order = lambda q: (answered.get(q.id) is not None, answered.get(q.id) or 0, q.difficulty, q.id)

        if concept and concept in self.kb.concepts:                       # learner-chosen practice
            q = sorted(self.kb.questions_for(concept), key=order)[0]
            return self._bank_payload(q.id, "practice", f"You chose to practise {self.kb.concepts[concept].label}.")

        misc = self.store.misconceptions(sid)
        for key, row in misc.items():                                     # remediation first
            if row["status"] != "confirmed":
                continue
            info = self.kb.misconceptions[key]
            candidates = sorted((q for q in self.kb.questions.values() if key in q.reveals), key=order)
            reason = (f"Remedial practice: these questions are answered differently by a learner who holds "
                      f"the misconception '{info.label}', so they show whether it has been overcome.")
            if candidates:
                return self._bank_payload(candidates[0].id, "remedial", reason)

        path = self.learning_path(sid)
        path = [c for c in path if self.kb.questions_for(c["id"])]
        frontier = [c for c in path if c["unlocked"] and not c["mastered"]]
        target = frontier[0] if frontier else min(path, key=lambda c: c["p"])
        q = sorted(self.kb.questions_for(target["id"]), key=order)[0]
        why = (f"Next on your learning path: {target['label']}. "
               + (f"Its prerequisites ({', '.join(target['prerequisites'])}) are sufficiently mastered."
                  if target["prerequisites"] else "It has no prerequisites."))
        return self._bank_payload(q.id, "path", why)

    # ================================================================ answering
    def _followup(self, hypotheses: list[str], values: list, avoid: str, depth: int, mode: str) -> dict | None:
        found = discriminating_question(hypotheses, values if len(values) >= 5 else DEFAULT_LIST, {avoid})
        if not found:
            found = discriminating_question(hypotheses, DEFAULT_LIST, {avoid})
            values = DEFAULT_LIST
        if not found:
            return None
        expr, _ = found
        labels = [self.kb.misconceptions[h].label for h in hypotheses]
        concept = self.kb.misconceptions[hypotheses[0]].concept
        reason = ("Diagnostic follow-up: your last answer fits more than one explanation ("
                  + " / ".join(labels) + "). This question is chosen so that each explanation leads to a different answer."
                  if mode == "discriminate" else
                  f"Diagnostic follow-up: checking whether '{labels[0]}' was a slip or a consistent belief.")
        return {"id": "FU:" + expr.code(), "values": repr(values if len(values) >= 5 else DEFAULT_LIST),
                "code": expr.code(), "concept": concept, "concept_label": self.kb.concepts[concept].label,
                "kind": "followup", "reason": reason, "followup_for": hypotheses, "depth": depth + 1}

    def answer(self, sid: int, q: dict, answer_text: str) -> dict:
        kb, store, prm = self.kb, self.store, self.params
        values, expr = parse_values(q["values"]), parse_expr(q["code"])
        parsed_ok, student = normalise_answer(answer_text)
        correct_value = evaluate(values, expr)
        correct = parsed_ok and answers_equal(student, correct_value)
        hypotheses = matching_models(values, expr, student) if parsed_ok and not correct else []
        preds = predictions(values, expr)
        misc = store.misconceptions(sid)
        active = [k for k, v in misc.items() if v["status"] in ("suspected", "confirmed")]
        mastery = store.mastery(sid)

        # ---------------------------------------------------------- facts
        facts = {("answer", "correct" if correct else "incorrect"), ("targets", q["concept"])}
        for m in hypotheses:
            facts.add(("matches", m))
            if misc.get(m, {}).get("evidence", 0) > 0 and misc[m]["status"] != "resolved":
                facts.add(("prior_evidence", m))
        if q["kind"] == "followup":
            facts |= {("followup_for", m) for m in q["followup_for"]}
        for m in active:
            facts.add(("active", m))
            if m in preds:
                facts.add(("discriminates", m))
        for m in set(hypotheses) | set(active):
            facts.add(("affects", m, kb.misconceptions[m].concept))
            facts.add(("remediated_by", m, kb.misconceptions[m].activity))
        for cid in kb.concepts:
            facts |= {("prerequisite", cid, p) for p in kb.direct_prerequisites(cid)}
            if mastery.get(cid, prm.p_init) >= prm.mastery_threshold:
                facts.add(("mastered", cid))

        wm, firings = self.engine.run(facts)
        derived = lambda name: sorted({f[1] for f in wm if f[0] == name})

        # ---------------------------------------------------------- model update
        before, after = store.update_mastery(sid, q["concept"], correct, prm)
        confirmed, suspected = set(derived("confirmed")), set(derived("suspect"))
        status = {}
        for m in hypotheses:
            if m in confirmed:
                store.set_misconception(sid, m, "confirmed", +1); status[m] = "confirmed"
            elif m in suspected:
                store.set_misconception(sid, m, "suspected", +1); status[m] = "suspected"
            else:                                                     # ambiguous: weak evidence only
                store.set_misconception(sid, m, misc.get(m, {}).get("status", "suspected"), 0)
                status[m] = "ambiguous"
        resolved = []
        for m in derived("evidence_against"):
            remaining = misc[m]["evidence"] - 1
            new_status = "resolved" if remaining <= 0 else misc[m]["status"]
            store.set_misconception(sid, m, new_status, -1)
            if new_status == "resolved":
                resolved.append(m)

        # ---------------------------------------------------------- follow-up
        followup = None
        depth = q.get("depth", 0)
        if depth < MAX_FOLLOWUP_DEPTH:
            amb = derived("ambiguous")
            if amb:
                # if no single question separates all hypotheses, test the first one on its own
                followup = (self._followup(amb, values, expr.code(), depth, "discriminate")
                            or self._followup(amb[:1], values, expr.code(), depth, "confirm"))
            elif derived("to_confirm"):
                followup = self._followup(derived("to_confirm")[:1], values, expr.code(), depth, "confirm")

        # ---------------------------------------------------------- recommendations
        activities = [kb.activities[a] for a in derived("recommend_activity")]
        for c in derived("recommend_worked_example"):
            acts = {kb.misconceptions[m].activity for m in kb.misconceptions if kb.misconceptions[m].concept == c}
            activities += [kb.activities[a] for a in sorted(acts)][:1]

        # ---------------------------------------------------------- gamification
        xp = (10 if correct else 2 if hypotheses else 0) + (5 if correct and q["kind"] == "followup" else 0)
        stud = store.award(sid, xp, correct)
        new_badges = []
        checks = [("First Steps", correct),
                  ("On a Roll (5 in a row)", stud["streak"] >= 5),
                  ("Detective (finished a diagnostic follow-up)", q["kind"] == "followup"),
                  ("Bug Squasher (overcame a misconception)", bool(resolved)),
                  ("Reverse Master", q["concept"] == "ReverseSlicing" and after >= prm.mastery_threshold),
                  ("Slice Scholar (all concepts mastered)",
                   all(c["mastered"] for c in self.learning_path(sid)))]
        for name, ok in checks:
            if ok and store.add_badge(sid, name):
                new_badges.append(name)

        store.log_attempt(sid, q["id"], q["values"], q["concept"], answer_text, correct, hypotheses, q["kind"])

        ml = kb.misconceptions
        return {
            "correct": correct,
            "parsed": parsed_ok,
            "your_answer": show(student) if parsed_ok else answer_text,
            "correct_answer": show(correct_value),
            "trace": trace(values, expr),
            "diagnosis": [{"key": m, "label": ml[m].label, "description": ml[m].description,
                           "explanation": ml[m].explanation, "concept": kb.concepts[ml[m].concept].label,
                           "status": status[m]} for m in hypotheses],
            "unclassified": bool(derived("unclassified_error")),
            "resolved": [ml[m].label for m in resolved],
            "inconclusive": [ml[m].label for m in derived("inconclusive_for")],
            "competing_predictions": ({ml[m].label: show(preds[m]) for m in q["followup_for"] if m in preds}
                                      if q["kind"] == "followup" else {}),
            "reasoning": [{"rule": f.rule, "explanation": self._readable(f.explanation),
                           "derived": [" ".join(map(str, d)) for d in f.derived]} for f in firings],
            "activities": [{"label": a.label, "kind": a.kind, "content": a.content} for a in activities],
            "review_prerequisites": [kb.concepts[c].label for c in derived("review_prerequisite")],
            "mastery": {"concept": kb.concepts[q["concept"]].label, "before": round(before, 3), "after": round(after, 3)},
            "followup": followup,
            "xp_gained": xp, "xp": stud["xp"], "streak": stud["streak"], "new_badges": new_badges,
        }

    def _readable(self, text: str) -> str:
        """Replace ontology identifiers in rule explanations with their human-readable labels."""
        names = {k: m.label for k, m in self.kb.misconceptions.items()}
        names |= {k: c.label for k, c in self.kb.concepts.items()}
        names |= {k: a.label for k, a in self.kb.activities.items()}
        return re.sub(r"\b[A-Za-z_]+\b", lambda m: f"'{names[m.group(0)]}'" if m.group(0) in names else m.group(0), text)

    # ================================================================ dashboard
    def dashboard(self, sid: int) -> dict:
        misc = self.store.misconceptions(sid)
        ml = self.kb.misconceptions
        return {
            "student": self.store.student(sid),
            "path": self.learning_path(sid),
            "misconceptions": [{"label": ml[k].label, "status": v["status"], "evidence": v["evidence"],
                                "concept": self.kb.concepts[ml[k].concept].label} for k, v in misc.items()],
            "badges": self.store.badges(sid),
            "recent": self.store.recent_attempts(sid),
        }
