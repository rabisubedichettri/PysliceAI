import itertools
import random

import pytest

from engine.slicing import (DEFAULT_LIST, INDEX_ERROR, VALUE_ERROR, Expr, discriminating_question,
                            evaluate, matching_models, normalise_answer, parse_expr, predictions, trace)

V = [10, 20, 30, 40, 50]


@pytest.mark.parametrize("code,expected", [
    ("a[0]", 10), ("a[-1]", 50), ("a[5]", INDEX_ERROR), ("a[1:4:2]", [20, 40]), ("a[::-1]", V[::-1]),
    ("a[3:1]", []), ("a[2:10]", [30, 40, 50]), ("a[::0]", VALUE_ERROR), ("print(a[-3:])", [30, 40, 50]),
])
def test_evaluate_matches_python(code, expected):
    assert evaluate(V, parse_expr(code)) == expected


def test_trace_agrees_with_cpython_on_random_slices():
    rng = random.Random(7)
    vals = list(range(8))
    opts = [None, *range(-10, 11)]
    for _ in range(3000):
        s, e, st = rng.choice(opts), rng.choice(opts), rng.choice([None, -3, -2, -1, 1, 2, 3])
        t = trace(vals, Expr("slice", None, s, e, st))
        assert [vals[k] for k in t["visited"]] == vals[s:e:st]


@pytest.mark.parametrize("text,expected", [
    ("[20, 40]", (True, [20, 40])), ("(20, 40)", (True, [20, 40])), ("IndexError", (True, INDEX_ERROR)),
    ("valueerror: slice step cannot be zero", (True, VALUE_ERROR)), ("[p, y]", (True, ["p", "y"])),
    ("hello", (False, "hello")),
])
def test_normalise_answer(text, expected):
    assert normalise_answer(text) == expected


def test_parse_rejects_code_injection():
    for bad in ("a[__import__('os')]", "a[1+1]", "os.system('x')", "a[x]"):
        with pytest.raises(ValueError):
            parse_expr(bad)


def test_brief_example_distinguishes_misconceptions():
    e = parse_expr("a[1:4:2]")
    assert matching_models(V, e, [20, 30, 40]) == ["ignores_step"]
    assert matching_models(V, e, [10, 30]) == ["one_based"]
    assert matching_models(V, e, [40, 20]) == ["reversed_traversal"]
    assert matching_models(V, e, [20, 40]) == []


@pytest.mark.parametrize("code,answer,model", [
    ("a[1:3]", [20, 30, 40], "inclusive_stop"), ("a[-1]", 40, "negative_off_by_one"),
    ("a[-2]", 30, "negative_as_positive"), ("a[2:10]", INDEX_ERROR, "slice_out_of_range_raises"),
    ("a[7]", 50, "index_clamps"), ("a[4:1]", [50, 40, 30], "start_after_stop_reverses"),
    ("a[3:1]", INDEX_ERROR, "empty_slice_raises"), ("a[2:]", [30, 40], "default_stop_excludes_last"),
    ("a[1:2]", 20, "slice_returns_element"), ("a[1]", [20], "index_returns_list"),
    ("a[::0]", [], "zero_step_allowed"), ("a[::-1]", [], "negative_step_defaults"),
    ("a[4:1:-1]", [], "negative_step_forward"), ("a[::2]", [10, 40], "step_skips"),
])
def test_each_model_predicts_its_characteristic_error(code, answer, model):
    assert model in matching_models(V, parse_expr(code), answer)


def test_predictions_never_equal_correct_answer():
    for e in itertools.islice((Expr("slice", None, s, t, st) for s in (None, 0, 2, -2, 9)
                               for t in (None, 1, 4, -1, 9) for st in (None, 2, -1, -2, 0)), None):
        correct = evaluate(V, e)
        assert all(p != correct for p in predictions(V, e).values())


def test_discriminating_question_separates_hypotheses():
    e, preds = discriminating_question(["one_based", "inclusive_stop"])
    assert set(preds) == {"one_based", "inclusive_stop"}
    assert preds["one_based"] != preds["inclusive_stop"]
    assert evaluate(DEFAULT_LIST, e) not in preds.values()
