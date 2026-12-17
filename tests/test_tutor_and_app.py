import pytest

from app import create_app
from engine.knowledge_base import KnowledgeBase
from engine.student_model import StudentStore, bkt_update
from engine.tutor import Tutor


@pytest.fixture()
def tutor(tmp_path):
    return Tutor(KnowledgeBase(), StudentStore(str(tmp_path / "t.db")))


def test_ontology_loaded(tutor):
    kb = tutor.kb
    assert len(kb.concepts) == 14 and len(kb.misconceptions) == 17 and len(kb.questions) == 30
    assert kb.concept_order()[0] == "ListBasics"
    assert "ignores_step" in kb.questions["Q20"].reveals


def test_bkt_moves_in_the_right_direction():
    assert bkt_update(0.3, True) > 0.3
    assert bkt_update(0.3, False) < bkt_update(0.3, True)


def test_first_question_follows_prerequisites(tutor):
    sid = tutor.store.get_or_create("t")
    assert tutor.next_question(sid)["concept"] in ("ListBasics", "ZeroBasedIndexing")


def test_misconception_cycle(tutor):
    sid = tutor.store.get_or_create("t")
    q = tutor._bank_payload("Q20", "path", "")
    r1 = tutor.answer(sid, q, "[20, 30, 40]")
    assert r1["diagnosis"][0]["key"] == "ignores_step" and r1["diagnosis"][0]["status"] == "suspected"
    fu = r1["followup"]
    assert fu and fu["kind"] == "followup" and fu["followup_for"] == ["ignores_step"]
    # answer the follow-up the same (mistaken) way -> confirmed + remediation
    from engine.slicing import MODELS, parse_expr, parse_values, show
    wrong = show(MODELS["ignores_step"](parse_values(fu["values"]), parse_expr(fu["code"])))
    r2 = tutor.answer(sid, fu, wrong)
    assert r2["diagnosis"][0]["status"] == "confirmed"
    assert any(a["label"] == "Walking with a step" for a in r2["activities"])
    assert tutor.next_question(sid)["kind"] == "remedial"
    # correct answers on discriminating questions resolve it
    for _ in range(3):
        q = tutor.next_question(sid)
        from engine.slicing import evaluate
        tutor.answer(sid, q, show(evaluate(parse_values(q["values"]), parse_expr(q["code"]))))
    assert tutor.store.misconceptions(sid)["ignores_step"]["status"] == "resolved"


def test_ambiguous_answer_gets_discriminating_followup(tutor):
    sid = tutor.store.get_or_create("t")
    # a[-2] answered 30 fits both 'negative_off_by_one' and 'negative_as_positive'
    q = tutor._bank_payload("Q05", "path", "")
    r = tutor.answer(sid, q, "30")
    keys = {d["key"] for d in r["diagnosis"]}
    assert keys == {"negative_off_by_one", "negative_as_positive"}
    assert all(d["status"] == "ambiguous" for d in r["diagnosis"])
    fu = r["followup"]
    assert set(fu["followup_for"]) == keys and fu["code"] == "a[-1]"
    # learner answers 20 -> only 'negative_as_positive' predicts that -> confirmed via R7
    r2 = tutor.answer(sid, fu, "20")
    assert [(d["key"], d["status"]) for d in r2["diagnosis"]] == [("negative_as_positive", "confirmed")]
    assert r2["competing_predictions"] == {"Negative index off by one": "40", "Negative sign ignored": "20"}


def test_inseparable_hypotheses_fall_back_to_confirmation(tutor):
    sid = tutor.store.get_or_create("t")
    r = tutor.answer(sid, tutor._bank_payload("Q07", "path", ""), "50")
    assert r["followup"] is not None and len(r["followup"]["followup_for"]) == 1


def test_web_flow(tmp_path):
    app = create_app(str(tmp_path / "w.db"), reason=False)
    c = app.test_client()
    assert c.get("/learn").status_code == 302
    c.post("/", data={"name": "web"})
    for page in ("/learn", "/dashboard", "/playground", "/ontology"):
        assert c.get(page).status_code == 200
    q = c.get("/api/question").get_json()
    assert "code" in q and "followup_for" not in q
    r = c.post("/api/answer", json={"answer": "999"}).get_json()
    assert "correct" in r and "reasoning" in r
    assert c.post("/api/answer", json={"answer": "1"}).status_code == 400   # no replay
    # a follow-up is served even when the learner has picked a topic
    c.get("/api/question?concept=StepValue")
    r = c.post("/api/answer", json={"answer": "[20, 30, 40]"}).get_json()
    assert r["followup"] is not None
    assert c.get("/api/question?concept=StepValue").get_json()["kind"] == "followup"
    t = c.post("/api/trace", json={"values": "[1,2,3]", "code": "a[::-1]"}).get_json()
    assert t["result"] == "[3, 2, 1]"
    assert c.post("/api/trace", json={"values": "__import__('os')", "code": "a[0]"}).status_code == 400
