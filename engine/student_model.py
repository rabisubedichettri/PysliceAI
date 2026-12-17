"""Student model persisted in SQLite.

* Concept mastery: Bayesian Knowledge Tracing (Corbett and Anderson, 1994),
  one probability P(known) per concept, updated after every attempt.
* Misconception model (an overlay of 'bugs'): evidence counts and a status of
  suspected / confirmed / resolved for each misconception.
* Gamification: XP, streak and badges.
All SQL uses parameter binding (no string formatting of user input).
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass

SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    xp INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id),
    question TEXT NOT NULL, list_values TEXT NOT NULL, concept TEXT NOT NULL,
    answer TEXT NOT NULL, correct INTEGER NOT NULL,
    hypotheses TEXT NOT NULL, kind TEXT NOT NULL, ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS mastery (
    student_id INTEGER NOT NULL REFERENCES students(id),
    concept TEXT NOT NULL, p_known REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (student_id, concept)
);
CREATE TABLE IF NOT EXISTS misconceptions (
    student_id INTEGER NOT NULL REFERENCES students(id),
    key TEXT NOT NULL, evidence INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL, updated REAL NOT NULL,
    PRIMARY KEY (student_id, key)
);
CREATE TABLE IF NOT EXISTS badges (
    student_id INTEGER NOT NULL REFERENCES students(id),
    badge TEXT NOT NULL, ts REAL NOT NULL,
    PRIMARY KEY (student_id, badge)
);
"""


@dataclass(frozen=True)
class BKTParams:
    """Initial values; a full study would fit these to data (e.g. by EM)."""
    p_init: float = 0.2
    p_learn: float = 0.15
    p_guess: float = 0.1   # free-text answers are hard to guess
    p_slip: float = 0.1
    mastery_threshold: float = 0.85  # Corbett and Anderson used 0.95; lowered for a short prototype session


def bkt_update(p: float, correct: bool, prm: BKTParams = BKTParams()) -> float:
    if correct:
        post = p * (1 - prm.p_slip) / (p * (1 - prm.p_slip) + (1 - p) * prm.p_guess)
    else:
        post = p * prm.p_slip / (p * prm.p_slip + (1 - p) * (1 - prm.p_guess))
    return post + (1 - post) * prm.p_learn


class StudentStore:
    def __init__(self, path: str):
        self.path = path
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        """Open, commit (or roll back) and always close the connection."""
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------- students
    def get_or_create(self, name: str) -> int:
        with self._conn() as c:
            row = c.execute("SELECT id FROM students WHERE name = ?", (name,)).fetchone()
            if row:
                return row["id"]
            return c.execute("INSERT INTO students(name, created) VALUES (?, ?)",
                             (name, time.time())).lastrowid

    def student(self, sid: int) -> dict:
        with self._conn() as c:
            return dict(c.execute("SELECT * FROM students WHERE id = ?", (sid,)).fetchone())

    # ------------------------------------------------------------- mastery
    def mastery(self, sid: int) -> dict[str, float]:
        with self._conn() as c:
            return {r["concept"]: r["p_known"] for r in
                    c.execute("SELECT concept, p_known FROM mastery WHERE student_id = ?", (sid,))}

    def update_mastery(self, sid: int, concept: str, correct: bool,
                       prm: BKTParams = BKTParams()) -> tuple[float, float]:
        before = self.mastery(sid).get(concept, prm.p_init)
        after = bkt_update(before, correct, prm)
        with self._conn() as c:
            c.execute("""INSERT INTO mastery(student_id, concept, p_known, attempts) VALUES (?, ?, ?, 1)
                         ON CONFLICT(student_id, concept) DO UPDATE SET p_known = excluded.p_known,
                         attempts = attempts + 1""", (sid, concept, after))
        return before, after

    # ------------------------------------------------------------- misconceptions
    def misconceptions(self, sid: int) -> dict[str, dict]:
        with self._conn() as c:
            return {r["key"]: dict(r) for r in
                    c.execute("SELECT key, evidence, status FROM misconceptions WHERE student_id = ?", (sid,))}

    def set_misconception(self, sid: int, key: str, status: str, delta: int) -> None:
        with self._conn() as c:
            c.execute("""INSERT INTO misconceptions(student_id, key, evidence, status, updated)
                         VALUES (?, ?, ?, ?, ?)
                         ON CONFLICT(student_id, key) DO UPDATE SET
                           evidence = MAX(0, evidence + ?), status = excluded.status, updated = excluded.updated""",
                      (sid, key, max(delta, 0), status, time.time(), delta))

    # ------------------------------------------------------------- attempts / gamification
    def log_attempt(self, sid: int, question: str, values: str, concept: str, answer: str,
                    correct: bool, hypotheses: list[str], kind: str) -> None:
        with self._conn() as c:
            c.execute("""INSERT INTO attempts(student_id, question, list_values, concept, answer, correct,
                         hypotheses, kind, ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                      (sid, question, values, concept, answer, int(correct), json.dumps(hypotheses), kind, time.time()))

    def recent_attempts(self, sid: int, limit: int = 15) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM attempts WHERE student_id = ? ORDER BY id DESC LIMIT ?", (sid, limit))
            return [dict(r) | {"hypotheses": json.loads(r["hypotheses"])} for r in rows]

    def answered_codes(self, sid: int) -> dict[str, int]:
        with self._conn() as c:
            rows = c.execute("""SELECT question, SUM(correct) AS ok FROM attempts
                                WHERE student_id = ? GROUP BY question""", (sid,))
            return {r["question"]: r["ok"] for r in rows}

    def award(self, sid: int, xp: int, correct: bool) -> dict:
        with self._conn() as c:
            c.execute("UPDATE students SET xp = xp + ?, streak = CASE WHEN ? THEN streak + 1 ELSE 0 END WHERE id = ?",
                      (xp, int(correct), sid))
        return self.student(sid)

    def add_badge(self, sid: int, badge: str) -> bool:
        with self._conn() as c:
            cur = c.execute("INSERT OR IGNORE INTO badges(student_id, badge, ts) VALUES (?, ?, ?)",
                            (sid, badge, time.time()))
            return cur.rowcount == 1

    def badges(self, sid: int) -> list[str]:
        with self._conn() as c:
            return [r["badge"] for r in c.execute("SELECT badge FROM badges WHERE student_id = ? ORDER BY ts", (sid,))]
