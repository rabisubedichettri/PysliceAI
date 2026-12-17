"""PySlice AI - Flask web application.

Run:
    python ontology/build_ontology.py      # once (or after editing the generator)
    python app.py                          # then open http://127.0.0.1:5000

Set PYSLICE_REASON=1 to run the Pellet reasoner at start-up (requires Java 21+
for the Pellet build bundled with recent Owlready2).
"""
from __future__ import annotations

import os
import pathlib
import secrets

from flask import Flask, jsonify, redirect, render_template, request, session, url_for

from engine.knowledge_base import KnowledgeBase
from engine.slicing import parse_expr, parse_values, trace
from engine.student_model import StudentStore
from engine.tutor import Tutor

BASE = pathlib.Path(__file__).resolve().parent


def create_app(db_path: str | None = None, reason: bool | None = None) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("PYSLICE_SECRET", secrets.token_hex(32))
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    if reason is None:
        reason = os.environ.get("PYSLICE_REASON") == "1"
    kb = KnowledgeBase(reason=reason)
    store = StudentStore(db_path or str(BASE / "pyslice.db"))
    tutor = Tutor(kb, store)
    app.extensions["tutor"] = tutor

    def sid() -> int | None:
        return session.get("sid")

    # ------------------------------------------------------------ pages
    @app.route("/", methods=["GET", "POST"])
    def index():
        if request.method == "POST":
            name = (request.form.get("name") or "").strip()[:40]
            if name:
                session.clear()
                session["sid"], session["name"] = store.get_or_create(name), name
                return redirect(url_for("learn"))
        return render_template("index.html", name=session.get("name"))

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.route("/learn")
    def learn():
        if not sid():
            return redirect(url_for("index"))
        concepts = [(c["id"], c["label"]) for c in tutor.learning_path(sid())]
        return render_template("learn.html", name=session["name"], concepts=concepts)

    @app.route("/dashboard")
    def dashboard():
        if not sid():
            return redirect(url_for("index"))
        return render_template("dashboard.html", name=session["name"], d=tutor.dashboard(sid()))

    @app.route("/playground")
    def playground():
        return render_template("playground.html", name=session.get("name"))

    @app.route("/ontology")
    def ontology():
        return render_template("ontology.html", name=session.get("name"), kb=kb,
                               order=kb.concept_order(), report=kb.reasoning_report)

    # ------------------------------------------------------------ JSON API
    @app.get("/api/question")
    def api_question():
        if not sid():
            return jsonify(error="not logged in"), 401
        concept = request.args.get("concept") or None
        pending = session.pop("pending", None)   # a diagnostic follow-up always comes first
        q = tutor.next_question(sid(), pending, concept)
        session["current"] = q          # the server, not the browser, remembers the question
        return jsonify({k: q[k] for k in ("values", "code", "concept_label", "kind", "reason")})

    @app.post("/api/answer")
    def api_answer():
        q = session.get("current")
        if not sid() or not q:
            return jsonify(error="no active question"), 400
        answer = str((request.get_json(silent=True) or {}).get("answer", ""))[:200]
        result = tutor.answer(sid(), q, answer)
        session.pop("current", None)
        if result["followup"]:
            session["pending"] = result["followup"]
            result["followup"] = {"reason": result["followup"]["reason"]}
        return jsonify(result)

    @app.post("/api/trace")
    def api_trace():
        data = request.get_json(silent=True) or {}
        try:
            values = parse_values(str(data.get("values", ""))[:300])
            expr = parse_expr(str(data.get("code", ""))[:60])
            if len(values) > 20:
                raise ValueError("Please use at most 20 elements.")
        except (ValueError, SyntaxError) as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(trace(values, expr))

    return app


if __name__ == "__main__":
    create_app().run(debug=False, port=int(os.environ.get("PORT", 5000)))
