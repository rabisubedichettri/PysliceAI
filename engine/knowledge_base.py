"""Load the OWL ontology with Owlready2 and expose it as a read-only index.

The ontology is the single source of domain knowledge (concepts, prerequisites,
misconceptions, remediation activities and questions). It is loaded once at
start-up; optionally the Pellet reasoner is run to check consistency, classify
defined classes (e.g. AdvancedConcept, DiagnosticQuestion) and apply the SWRL
rules. The result is compiled into plain Python dictionaries so that web
requests never touch the (non-thread-safe) quadstore.
"""
from __future__ import annotations

import pathlib
from dataclasses import dataclass, field

from owlready2 import World

ONTOLOGY_FILE = pathlib.Path(__file__).resolve().parent.parent / "ontology" / "pyslice.owl"


@dataclass
class Concept:
    id: str
    label: str
    description: str
    prerequisites: list[str] = field(default_factory=list)


@dataclass
class MisconceptionInfo:
    key: str
    id: str
    label: str
    description: str
    explanation: str
    concept: str
    activity: str


@dataclass
class Activity:
    id: str
    label: str
    kind: str
    content: str


@dataclass
class QuestionInfo:
    id: str
    values: str
    code: str
    concept: str
    difficulty: int
    reveals: list[str]


class KnowledgeBase:
    def __init__(self, path: pathlib.Path = ONTOLOGY_FILE, reason: bool = False):
        if not path.exists():
            raise FileNotFoundError(f"{path} not found - run: python ontology/build_ontology.py")
        self.world = World()
        with open(path, "rb") as fh:   # file object avoids Windows file-URI issues
            self.onto = self.world.get_ontology("http://www.example.org/pyslice-ai/ontology#").load(fileobj=fh)
        self.reasoning_report: dict = {"ran": False}
        if reason:
            self.reasoning_report = self.run_pellet()
        self._compile()

    # ------------------------------------------------------------------ reasoning
    def run_pellet(self) -> dict:
        """Run Pellet (needs Java). Returns what was inferred, for the XAI/about page."""
        import owlready2
        from owlready2 import OwlReadyInconsistentOntologyError, sync_reasoner_pellet
        owlready2.reasoning.JAVA_MEMORY = 1000   # MB; the 2000 MB default fails on 32-bit Java
        o = self.onto
        report = {"ran": True, "consistent": True}
        try:
            with o:
                sync_reasoner_pellet(self.world, infer_property_values=True,
                                     infer_data_property_values=False, debug=0)
        except OwlReadyInconsistentOntologyError:
            report["consistent"] = False
            return report
        except Exception as exc:  # Java missing etc. - degrade gracefully
            return {"ran": False, "error": str(exc)}
        report["advanced_concepts"] = sorted(c.name for c in o.AdvancedConcept.instances())
        report["diagnostic_questions"] = len(list(o.DiagnosticQuestion.instances()))
        demo = o.DemoStudent
        report["swrl_demo"] = {
            "student": demo.name,
            "exhibits": [m.name for m in demo.exhibitsMisconception],
            "recommendedActivity": [a.name for a in demo.recommendedActivity],
            "needsReview": [c.name for c in demo.needsReview],
            "is_StrugglingStudent": o.StrugglingStudent in demo.is_a or demo in o.StrugglingStudent.instances(),
        }
        # transitive closure of prerequisites as inferred by the reasoner
        report["transitive_prerequisites"] = {
            c.name: sorted(p.name for p in c.hasPrerequisite) for c in o.LearningConcept.instances()}
        return report

    # ------------------------------------------------------------------ indexing
    def _compile(self) -> None:
        o = self.onto
        self.concepts: dict[str, Concept] = {}
        for c in o.LearningConcept.instances():
            self.concepts[c.name] = Concept(c.name, c.label_text, c.description,
                                            sorted(p.name for p in c.hasPrerequisite))
        self.activities = {a.name: Activity(a.name, a.label_text, a.activityType, a.content)
                           for a in o.LearningActivity.instances()}
        self.misconceptions: dict[str, MisconceptionInfo] = {}
        for m in o.Misconception.instances():
            self.misconceptions[m.modelKey] = MisconceptionInfo(
                m.modelKey, m.name, m.label_text, m.description, m.explanation,
                m.affectsConcept[0].name, m.remediatedBy[0].name)
        self.questions: dict[str, QuestionInfo] = {}
        for q in o.Question.instances():
            self.questions[q.name] = QuestionInfo(
                q.name, q.listValues, q.codeExpression, q.targetsConcept[0].name,
                q.difficulty, sorted(m.modelKey for m in q.canReveal))

    # ------------------------------------------------------------------ queries
    def direct_prerequisites(self, concept: str) -> list[str]:
        """Direct prerequisites as asserted in Protégé (not the transitive closure)."""
        if not hasattr(self, "_direct"):
            self._compute_direct()
        return self._direct.get(concept, [])

    def _compute_direct(self) -> dict[str, list[str]]:
        # remove prerequisites that are implied by another prerequisite (transitive reduction)
        direct = {}
        for cid, c in self.concepts.items():
            implied = set()
            for p in c.prerequisites:
                implied |= set(self.all_prerequisites(p))
            direct[cid] = [p for p in c.prerequisites if p not in implied]
        self._direct = direct
        return direct

    def all_prerequisites(self, concept: str) -> list[str]:
        seen, stack = [], list(self.concepts[concept].prerequisites)
        while stack:
            p = stack.pop()
            if p not in seen:
                seen.append(p)
                stack.extend(self.concepts[p].prerequisites)
        return seen

    def concept_order(self) -> list[str]:
        """Topological order of concepts (prerequisites first) for the learning path."""
        order, done = [], set()

        def visit(c):
            if c in done:
                return
            done.add(c)
            for p in sorted(self.concepts[c].prerequisites):
                visit(p)
            order.append(c)
        for c in sorted(self.concepts, key=lambda k: len(self.all_prerequisites(k))):
            visit(c)
        return order

    def questions_for(self, concept: str) -> list[QuestionInfo]:
        return sorted((q for q in self.questions.values() if q.concept == concept),
                      key=lambda q: (q.difficulty, q.id))
