"""Python list indexing/slicing semantics and a library of misconception models.

The *correct* model is CPython itself. Each *misconception model* is a small,
deterministic function that reproduces the answer a learner holding that
misconception would give (a "bug library" in the sense of Brown and Burton,
1978). Comparing a learner's answer with every model's prediction lets the
tutor form misconception hypotheses instead of only marking right/wrong.

Answers are never evaluated with eval(); learner input is parsed with
ast.literal_eval and expressions are parsed with ast into a restricted form.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any, Callable

INDEX_ERROR = "IndexError"
VALUE_ERROR = "ValueError"
GENERIC_ERROR = "Error"
NA = object()  # "this misconception model does not apply to this question"


@dataclass(frozen=True)
class Expr:
    """A restricted indexing/slicing expression: a[i] or a[start:stop:step]."""
    kind: str                      # "index" | "slice"
    index: int | None = None
    start: int | None = None
    stop: int | None = None
    step: int | None = None
    has_step: bool = False         # a[1:3:] vs a[1:3] are equivalent; kept for display

    def code(self, name: str = "a") -> str:
        if self.kind == "index":
            return f"{name}[{self.index}]"
        fmt = lambda v: "" if v is None else str(v)
        text = f"{name}[{fmt(self.start)}:{fmt(self.stop)}"
        if self.step is not None or self.has_step:
            text += f":{fmt(self.step)}"
        return text + "]"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "index": self.index, "start": self.start,
                "stop": self.stop, "step": self.step}

    @staticmethod
    def from_dict(d: dict) -> "Expr":
        return Expr(d["kind"], d.get("index"), d.get("start"), d.get("stop"),
                    d.get("step"), d.get("step") is not None)


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------
def _int_node(node: ast.AST | None) -> int | None:
    if node is None:
        return None
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if (isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd))
            and isinstance(node.operand, ast.Constant) and type(node.operand.value) is int):
        return -node.operand.value if isinstance(node.op, ast.USub) else node.operand.value
    raise ValueError("Only integer literals are supported inside [ ].")


def parse_expr(text: str) -> Expr:
    """Parse 'a[1:4:2]' / 'a[-1]' / 'print(a[::2])' into an Expr."""
    text = text.strip()
    if text.startswith("print(") and text.endswith(")"):
        text = text[6:-1]
    try:
        tree = ast.parse(text, mode="eval").body
    except SyntaxError as exc:
        raise ValueError(f"Not a valid expression: {text}") from exc
    if not isinstance(tree, ast.Subscript):
        raise ValueError("Expression must look like name[...].")
    sl = tree.slice
    if isinstance(sl, ast.Slice):
        step_written = sl.step is not None or text.rstrip("]").count(":") == 2
        return Expr("slice", None, _int_node(sl.lower), _int_node(sl.upper),
                    _int_node(sl.step), step_written)
    return Expr("index", _int_node(sl))


def parse_values(text: str) -> list:
    value = ast.literal_eval(text.strip())
    if not isinstance(value, (list, tuple)):
        raise ValueError("The list must be written like [10, 20, 30].")
    return list(value)


def normalise_answer(text: str) -> tuple[bool, Any]:
    """Turn learner input into a comparable value. Returns (parsed_ok, value)."""
    raw = (text or "").strip()
    low = raw.lower().replace(" ", "")
    if low in {"indexerror", "indexerror:listindexoutofrange"}:
        return True, INDEX_ERROR
    if low.startswith("valueerror"):
        return True, VALUE_ERROR
    if low in {"error", "exception", "crash"}:
        return True, GENERIC_ERROR
    try:
        value = ast.literal_eval(raw)
    except (ValueError, SyntaxError):
        # tolerate unquoted single characters such as  [p, y]  -> ['p', 'y']
        if raw.startswith("[") and raw.endswith("]"):
            inner = [x.strip().strip("'\"") for x in raw[1:-1].split(",") if x.strip()]
            return True, [int(x) if x.lstrip("-").isdigit() else x for x in inner]
        return False, raw
    if isinstance(value, tuple):
        value = list(value)
    return True, value


def answers_equal(student: Any, predicted: Any) -> bool:
    if student == GENERIC_ERROR:
        return predicted in (INDEX_ERROR, VALUE_ERROR)
    # type check stops 20 == [20] style confusions and keeps 1 distinct from True
    return type(student) is type(predicted) and student == predicted


def show(value: Any) -> str:
    return value if value in (INDEX_ERROR, VALUE_ERROR) else repr(value)


# --------------------------------------------------------------------------
# Correct semantics (delegated to CPython) and an explainable trace
# --------------------------------------------------------------------------
def evaluate(values: list, e: Expr) -> Any:
    try:
        if e.kind == "index":
            return values[e.index]
        return values[slice(e.start, e.stop, e.step)]
    except IndexError:
        return INDEX_ERROR
    except ValueError:
        return VALUE_ERROR


def trace(values: list, e: Expr) -> dict:
    """Step-by-step explanation of how Python computes the result."""
    n = len(values)
    result = evaluate(values, e)
    steps: list[str] = []
    out = {"values": values, "code": e.code(), "result": show(result),
           "visited": [], "start": None, "stop": None, "step": None, "steps": steps}
    if e.kind == "index":
        i = e.index
        if i < 0:
            steps.append(f"Negative index {i} counts from the end: {n} + ({i}) = {n + i}.")
            i = n + i
        if 0 <= i < n:
            steps.append(f"Position {i} holds {values[i]!r} (positions start at 0).")
            out["visited"] = [i]
        else:
            steps.append(f"Valid positions are 0..{n - 1} (or -{n}..-1), so this raises IndexError.")
        return out
    if e.step == 0:
        steps.append("A step of 0 can never move forward or backward, so Python raises ValueError.")
        return out
    step = 1 if e.step is None else e.step
    s, p, st = slice(e.start, e.stop, e.step).indices(n)
    steps.append(f"step = {step}" + (" (default)" if e.step is None else "") +
                 (": move right." if step > 0 else ": move LEFT, so defaults start at the end."))
    if e.start is None:
        steps.append(f"start omitted -> default {'0 (first element)' if step > 0 else f'{n - 1} (last element)'}.")
    elif e.start < 0:
        steps.append(f"start {e.start} is negative -> {n} + ({e.start}) = {n + e.start}" +
                     (f", clipped to {s}." if s != n + e.start else "."))
    elif s != e.start:
        steps.append(f"start {e.start} is beyond the list, so it is clipped to {s} (slicing never raises IndexError).")
    if e.stop is None:
        steps.append("stop omitted -> slice runs " + ("to the end." if step > 0 else "to the beginning (including position 0)."))
    else:
        if e.stop < 0:
            steps.append(f"stop {e.stop} is negative -> {n} + ({e.stop}) = {n + e.stop}.")
        clipped = (e.stop >= 0 and p != e.stop) or (e.stop < 0 and p != n + e.stop)
        steps.append(f"stop position {p}" + (" (clipped to the list)" if clipped else "") +
                     " is EXCLUSIVE: it is never included.")
    visited = list(range(s, p, st))
    out.update(start=s, stop=p, step=st, visited=visited)
    if visited:
        steps.append("Visit positions " + ", ".join(map(str, visited)) +
                     " -> " + ", ".join(repr(values[k]) for k in visited) + ".")
    else:
        steps.append("No position satisfies the start/stop/step conditions, so the result is an empty list [].")
    return out


# --------------------------------------------------------------------------
# Misconception models (the bug library)
# --------------------------------------------------------------------------
def _safe(values: list, *, index: int | None = None, sl: slice | None = None) -> Any:
    try:
        return values[index] if sl is None else values[sl]
    except IndexError:
        return INDEX_ERROR
    except ValueError:
        return VALUE_ERROR


def _norm(values, e):
    return slice(e.start, e.stop, e.step).indices(len(values))


def m_one_based(values, e):
    if e.kind == "index":
        if e.index < 0:
            return NA
        return INDEX_ERROR if e.index == 0 else _safe(values, index=e.index - 1)
    if e.step == 0 or not any(v is not None and v > 0 for v in (e.start, e.stop)):
        return NA
    shift = lambda v: v - 1 if v is not None and v > 0 else v
    return _safe(values, sl=slice(shift(e.start), shift(e.stop), e.step))


def m_inclusive_stop(values, e):
    if e.kind != "slice" or e.stop is None or e.step == 0:
        return NA
    s, p, st = _norm(values, e)
    p2 = min(p + 1, len(values)) if st > 0 else max(p - 1, -1)
    return [values[k] for k in range(s, p2, st)]


def m_ignores_step(values, e):
    if e.kind != "slice" or e.step is None or abs(e.step) <= 1:
        return NA
    return values[e.start:e.stop:(1 if e.step > 0 else -1)]


def m_step_skips(values, e):
    if e.kind != "slice" or e.step is None or abs(e.step) <= 1:
        return NA
    return values[e.start:e.stop:e.step + (1 if e.step > 0 else -1)]


def m_reversed_traversal(values, e):
    if e.kind != "slice" or (e.step is not None and e.step <= 0):
        return NA
    res = evaluate(values, e)
    return res[::-1] if isinstance(res, list) and len(res) > 1 else NA


def m_negative_step_forward(values, e):
    if e.kind != "slice" or e.step is None or e.step >= 0:
        return NA
    return values[e.start:e.stop:-e.step]


def m_negative_step_defaults(values, e):
    if e.kind != "slice" or e.step is None or e.step >= 0 or (e.start is not None and e.stop is not None):
        return NA
    start = 0 if e.start is None else e.start
    stop = len(values) if e.stop is None else e.stop
    return values[start:stop:e.step]


def _shift_neg(v):
    return v - 1 if v is not None and v < 0 else v


def m_negative_off_by_one(values, e):
    if e.kind == "index":
        return NA if e.index >= 0 else _safe(values, index=e.index - 1)
    if e.step == 0 or not any(v is not None and v < 0 for v in (e.start, e.stop)):
        return NA
    return values[_shift_neg(e.start):_shift_neg(e.stop):e.step]


def m_negative_as_positive(values, e):
    absval = lambda v: -v if v is not None and v < 0 else v
    if e.kind == "index":
        return NA if e.index >= 0 else _safe(values, index=-e.index)
    if e.step == 0 or not any(v is not None and v < 0 for v in (e.start, e.stop)):
        return NA
    return values[absval(e.start):absval(e.stop):e.step]


def m_slice_out_of_range_raises(values, e):
    n = len(values)
    if e.kind != "slice" or e.step == 0:
        return NA
    if any(v is not None and (v > n or v < -n) for v in (e.start, e.stop)):
        return INDEX_ERROR
    return NA


def m_index_clamps(values, e):
    n = len(values)
    if e.kind != "index" or -n <= e.index < n:
        return NA
    return values[-1] if e.index >= n else values[0]


def m_start_after_stop_reverses(values, e):
    if e.kind != "slice" or e.start is None or e.stop is None or (e.step is not None and e.step <= 0):
        return NA
    s, p, _ = _norm(values, e)
    if s <= p:
        return NA
    return [values[k] for k in range(min(s, len(values) - 1), p, -1)]


def m_empty_slice_raises(values, e):
    return INDEX_ERROR if e.kind == "slice" and evaluate(values, e) == [] else NA


def m_default_stop_excludes_last(values, e):
    if e.kind != "slice" or e.stop is not None or (e.step is not None and e.step <= 0):
        return NA
    return values[e.start:len(values) - 1:e.step]


def m_slice_returns_element(values, e):
    res = evaluate(values, e)
    return res[0] if e.kind == "slice" and isinstance(res, list) and len(res) == 1 else NA


def m_index_returns_list(values, e):
    res = evaluate(values, e)
    return [res] if e.kind == "index" and res not in (INDEX_ERROR,) else NA


def m_zero_step_allowed(values, e):
    return [] if e.kind == "slice" and e.step == 0 else NA


# key -> callable. Keys are the 'modelKey' data property of Misconception
# individuals in the OWL ontology; the ontology supplies names, explanations,
# affected concepts and remediation, the code supplies the executable model.
MODELS: dict[str, Callable[[list, Expr], Any]] = {
    "one_based": m_one_based,
    "inclusive_stop": m_inclusive_stop,
    "ignores_step": m_ignores_step,
    "step_skips": m_step_skips,
    "reversed_traversal": m_reversed_traversal,
    "negative_step_forward": m_negative_step_forward,
    "negative_step_defaults": m_negative_step_defaults,
    "negative_off_by_one": m_negative_off_by_one,
    "negative_as_positive": m_negative_as_positive,
    "slice_out_of_range_raises": m_slice_out_of_range_raises,
    "index_clamps": m_index_clamps,
    "start_after_stop_reverses": m_start_after_stop_reverses,
    "empty_slice_raises": m_empty_slice_raises,
    "default_stop_excludes_last": m_default_stop_excludes_last,
    "slice_returns_element": m_slice_returns_element,
    "index_returns_list": m_index_returns_list,
    "zero_step_allowed": m_zero_step_allowed,
}


def predictions(values: list, e: Expr, keys=None) -> dict[str, Any]:
    """Predicted answer of every applicable misconception model that differs from the correct answer."""
    correct = evaluate(values, e)
    out = {}
    for key in (keys or MODELS):
        try:
            pred = MODELS[key](values, e)
        except Exception:  # a model that cannot handle a case simply does not apply
            continue
        if pred is not NA and not answers_equal(pred, correct) and pred != correct:
            out[key] = pred
    return out


def matching_models(values: list, e: Expr, student: Any) -> list[str]:
    return [k for k, pred in predictions(values, e).items() if answers_equal(student, pred)]


# --------------------------------------------------------------------------
# Diagnostic follow-up question generation
# --------------------------------------------------------------------------
DEFAULT_LIST = [10, 20, 30, 40, 50]


def _candidates(n: int):
    small = [None, 0, 1, 2, 3, 4, -1, -2, -3]
    for i in range(-n - 1, n + 2):
        yield Expr("index", i)
    for step in (None, 2, -1, -2, 3, 0):
        for start in small + [n + 2]:
            for stop in small + [n + 2]:
                yield Expr("slice", None, start, stop, step, step is not None)


def _complexity(e: Expr) -> int:
    if e.kind == "index":
        return abs(e.index)
    parts = [v for v in (e.start, e.stop, e.step) if v is not None]
    return 2 * len(parts) + sum(abs(v) for v in parts) // 2


def discriminating_question(hypotheses: list[str], values: list | None = None,
                            avoid: set[str] | None = None) -> tuple[Expr, dict] | None:
    """Find the simplest question on which every hypothesis predicts a *different*
    answer, and each differs from the correct answer. With one hypothesis this is a
    confirmation question; with several it separates competing explanations."""
    values = values or DEFAULT_LIST
    avoid = avoid or set()
    best = None
    for e in _candidates(len(values)):
        if e.code() in avoid:
            continue
        preds = predictions(values, e, hypotheses)
        if set(preds) != set(hypotheses):
            continue
        shown = [show(v) for v in preds.values()]
        if len(set(shown)) != len(shown):
            continue
        score = _complexity(e) + (5 if evaluate(values, e) in (INDEX_ERROR, VALUE_ERROR) else 0)
        if best is None or score < best[0]:
            best = (score, e, preds)
    return None if best is None else (best[1], best[2])
