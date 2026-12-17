// PySlice AI front-end: question flow, explainable feedback and the slicing visualiser.
"use strict";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(url, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

// ---------------------------------------------------------------- visualiser
// Draws the list with positive indices above and negative indices below,
// marks start (S) and stop (E, exclusive) and animates the visited positions.
function renderViz(container, t, animate = true) {
  const n = t.values.length;
  const visited = t.visited || [];
  const cols = t.values.map((v, i) => i);
  const markerRow = cols.map((i) => {
    let m = "";
    if (t.start === i && t.step !== null) m += '<span class="m-start">S▼</span>';
    if (t.stop === i && t.step !== null) m += '<span class="m-stop"> E✕</span>';
    return `<td class="marker">${m}</td>`;
  }).join("");
  const stopOutside = t.step !== null && (t.stop >= n || t.stop < 0) ? `<td class="marker"><span class="m-stop">E✕ ${t.stop === -1 ? "(before 0)" : "(end)"}</span></td>` : "";
  const order = cols.map((i) => `<td class="order">${visited.indexOf(i) >= 0 ? "#" + (visited.indexOf(i) + 1) : ""}</td>`).join("");
  container.innerHTML = `<table>
      <tr>${markerRow}${stopOutside}</tr>
      <tr>${cols.map((i) => `<td class="idx">${i}</td>`).join("")}</tr>
      <tr>${t.values.map((v, i) => `<td><div class="cell" data-i="${i}">${esc(JSON.stringify(v))}</div></td>`).join("")}</tr>
      <tr>${cols.map((i) => `<td class="idx">${i - n}</td>`).join("")}</tr>
      <tr>${order}</tr>
    </table>
    <div class="small muted">Top row: positive index · bottom row: negative index · S = start · E = stop (never included) · #k = order visited${t.step ? " · step " + t.step : ""}</div>`;
  const cells = container.querySelectorAll(".cell");
  if (!animate) { visited.forEach((i) => cells[i].classList.add("picked")); return; }
  visited.forEach((i, k) => {
    setTimeout(() => {
      cells.forEach((c) => c.classList.remove("current"));
      cells[i].classList.add("current", "picked");
      if (k === visited.length - 1) setTimeout(() => cells[i].classList.remove("current"), 500);
    }, 450 * (k + 1));
  });
}

function parseList(text) {
  try { return JSON.parse(text.replace(/'/g, '"')); } catch { return null; }
}

// ---------------------------------------------------------------- learn page
function initLearn() {
  let busy = false;

  async function loadQuestion() {
    const concept = $("concept-select").value;
    const q = await api("/api/question" + (concept ? "?concept=" + encodeURIComponent(concept) : ""));
    const kindLabel = { path: "Learning path", followup: "Diagnostic follow-up", remedial: "Remedial practice", practice: "Practice" }[q.kind] || q.kind;
    $("q-kind").textContent = `${kindLabel} · ${q.concept_label}`;
    $("q-kind").className = "pill " + q.kind;
    $("q-reason").textContent = q.reason;
    $("q-code").textContent = `a = ${q.values}\nprint(${q.code})`;
    const values = parseList(q.values);
    if (values) renderViz($("q-viz"), { values, visited: [], start: null, stop: null, step: null }, false);
    $("answer").value = "";
    $("answer").focus();
    $("result-card").classList.add("hidden");
  }

  $("answer-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (busy) return;
    busy = true;
    try { showResult(await api("/api/answer", { answer: $("answer").value })); }
    catch (e) { alert(e.message); }
    finally { busy = false; }
  });
  $("next").addEventListener("click", loadQuestion);
  $("concept-select").addEventListener("change", loadQuestion);
  loadQuestion();
}

function showResult(r) {
  $("result-card").classList.remove("hidden");
  $("verdict").textContent = r.correct ? "✔ Correct" : r.parsed ? "✘ Not quite" : "✘ Could not read your answer";
  $("verdict").className = r.correct ? "verdict-ok" : "verdict-bad";
  $("answers").innerHTML = `Your answer: <code>${esc(r.your_answer)}</code> · Python gives: <code>${esc(r.correct_answer)}</code>`;

  let diag = "";
  for (const d of r.diagnosis) {
    const st = { suspected: "suspected (seen once)", confirmed: "confirmed (seen repeatedly)", ambiguous: "one of several possible explanations" }[d.status];
    diag += `<div class="diag"><h4>Possible misconception: ${esc(d.label)}</h4>
      <div class="small muted">${esc(d.description)} · concept: ${esc(d.concept)} · status: ${esc(st)}</div>
      <p>${esc(d.explanation)}</p></div>`;
  }
  if (r.unclassified) diag += `<div class="diag"><h4>No known misconception matches this answer</h4><p>It may be a slip. Compare your answer with the step-by-step trace below.</p></div>`;
  if (Object.keys(r.competing_predictions).length) {
    diag += `<p class="small">The follow-up separated these explanations: ` +
      Object.entries(r.competing_predictions).map(([k, v]) => `${esc(k)} → <code>${esc(v)}</code>`).join(" · ") + `.</p>`;
  }
  if (r.resolved.length) diag += `<div class="activity">🎉 Evidence that you have overcome: ${r.resolved.map(esc).join(", ")}.</div>`;
  $("diagnosis").innerHTML = diag;

  renderViz($("r-viz"), r.trace, true);
  $("steps").innerHTML = r.trace.steps.map((s) => `<li>${esc(s)}</li>`).join("");

  let acts = r.activities.map((a) => `<div class="activity"><b>Recommended: ${esc(a.label)}</b> <span class="small muted">(${esc(a.kind)})</span><p>${esc(a.content)}</p></div>`).join("");
  if (r.review_prerequisites.length) acts += `<div class="activity"><b>Review first:</b> ${r.review_prerequisites.map(esc).join(", ")} (prerequisite concepts not yet mastered).</div>`;
  $("activities").innerHTML = acts;

  $("reasoning").innerHTML = r.reasoning.map((f) =>
    `<li><code>${esc(f.rule)}</code>: ${esc(f.explanation)}${f.derived.length ? ` <span class="small muted">⇒ ${f.derived.map(esc).join("; ")}</span>` : ""}</li>`).join("")
    || "<li>No rules fired.</li>";

  const m = r.mastery;
  $("progress").innerHTML = `Mastery of <b>${esc(m.concept)}</b>: ${Math.round(m.before * 100)}% → ${Math.round(m.after * 100)}% ·
    +${r.xp_gained} XP (total ${r.xp}) · streak ${r.streak}` + (r.new_badges.length ? ` · 🏅 New badge: ${r.new_badges.map(esc).join(", ")}` : "");
  if (r.followup) { $("followup").textContent = "Next: " + r.followup.reason; $("followup").classList.remove("hidden"); }
  else $("followup").classList.add("hidden");
  $("next").focus();
}

// ---------------------------------------------------------------- playground
function initPlayground() {
  const run = async (ev) => {
    if (ev) ev.preventDefault();
    $("play-error").textContent = "";
    try {
      const t = await api("/api/trace", { values: $("play-values").value, code: $("play-code").value });
      $("play-result").textContent = `${t.code}  →  ${t.result}`;
      renderViz($("play-viz"), t, true);
      $("play-steps").innerHTML = t.steps.map((s) => `<li>${esc(s)}</li>`).join("");
    } catch (e) { $("play-error").textContent = e.message; }
  };
  $("play-form").addEventListener("submit", run);
  run();
}
