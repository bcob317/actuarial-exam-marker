"""A local page for marking answers by hand.

    python -m marker.marking_page --sheet data/public/review/marks_sheet.csv

Opens a page in your browser showing one answer at a time beside its marking
points. Click a mark for each point and add a comment if you want one. Every
click is saved straight to the marks sheet.

The page shows only what a marker should see: the question, the scheme and the
answer. It reads the marks sheet, the question files and the answer files, and
nothing else. It cannot serve any other file, so it never shows a design key,
a comparison report or any output of the automatic marker.

It listens on this computer only (127.0.0.1) and uses only the standard library.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import secrets
import sys
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import REPO_ROOT
from .import_marks import COLUMNS
from .marks import ANSWER_EXTENSIONS
from .schema import DataError, Question, allowed_marks, load_question_file, load_questions

DEFAULT_PORT = 8765


class SheetError(ValueError):
    pass


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return 0.0


class MarkingSession:
    """The marks sheet, with the questions and answers it refers to. All access is under one lock."""

    def __init__(self, sheet: Path, questions: dict[str, Question], answers_dir: Path, marker: str | None = None) -> None:
        self.sheet = sheet
        self.questions = questions
        self.answers_dir = answers_dir
        self.progress_path = sheet.with_suffix(".progress.json")
        self._lock = threading.Lock()
        self.fieldnames, self.rows = self._read()
        markers = sorted({r["marker"] for r in self.rows})
        if marker is None:
            if len(markers) != 1:
                raise SheetError(f"the sheet has marks from several markers ({', '.join(markers)}); choose one with --marker")
            marker = markers[0]
        elif marker not in markers:
            raise SheetError(f"marker {marker!r} has no rows in the sheet. Markers present: {', '.join(markers)}")
        self.marker = marker

        self.order: list[str] = []
        self.question_of: dict[str, str] = {}
        for r in self.rows:
            if r["marker"] != marker:
                continue
            if r["question_id"] not in questions:
                raise SheetError(f"question {r['question_id']!r} in the sheet has no question file")
            if r["answer_id"] not in self.question_of:
                self.order.append(r["answer_id"])
                self.question_of[r["answer_id"]] = r["question_id"]
        if not self.order:
            raise SheetError("the sheet has no answers to mark")
        missing = [a for a in self.order if self._answer_file(a) is None]
        if missing:
            raise SheetError(f"no answer file in {answers_dir} for: {', '.join(missing[:5])}" + (" …" if len(missing) > 5 else ""))

    # ── Files ────────────────────────────────────────────────────────────────

    def _read(self) -> tuple[list[str], list[dict]]:
        with open(self.sheet, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            fieldnames = [h.strip() for h in (reader.fieldnames or [])]
            missing = [c for c in COLUMNS if c not in fieldnames]
            if missing:
                raise SheetError(f"{self.sheet.name} is missing column(s): {', '.join(missing)}")
            rows = [{(k or "").strip(): (v or "") for k, v in row.items() if k} for row in reader]
        for r in rows:
            for c in ("question_id", "answer_id", "point_id", "marker"):
                r[c] = r[c].strip()
        return fieldnames, rows

    def _write(self) -> None:
        """Replace the sheet in one step, so a crash cannot leave it half written."""
        fd, tmp = tempfile.mkstemp(dir=self.sheet.parent, prefix=self.sheet.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=self.fieldnames)
                writer.writeheader()
                writer.writerows(self.rows)
            os.replace(tmp, self.sheet)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _answer_file(self, answer_id: str) -> Path | None:
        for ext in ANSWER_EXTENSIONS:
            path = self.answers_dir / f"{answer_id}{ext}"
            if path.exists():
                return path
        return None

    def _done(self) -> set[str]:
        if not self.progress_path.exists():
            return set()
        data = json.loads(self.progress_path.read_text(encoding="utf-8"))
        return set(data.get(self.marker, []))

    def _save_done(self, done: set[str]) -> None:
        data = json.loads(self.progress_path.read_text(encoding="utf-8")) if self.progress_path.exists() else {}
        data[self.marker] = sorted(done)
        self.progress_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    # ── Reading ──────────────────────────────────────────────────────────────

    def _rows_for(self, answer_id: str) -> list[dict]:
        return [r for r in self.rows if r["answer_id"] == answer_id and r["marker"] == self.marker]

    def _total(self, answer_id: str) -> tuple[float, float]:
        """(sum of the marks awarded, the same capped at the question's maximum)."""
        question = self.questions[self.question_of[answer_id]]
        raw = sum(_number(r["marks_awarded"]) for r in self._rows_for(answer_id))
        return raw, min(raw, question.max_marks)

    def overview(self) -> dict:
        with self._lock:
            done = self._done()
            answers = []
            for answer_id in self.order:
                question = self.questions[self.question_of[answer_id]]
                raw, capped = self._total(answer_id)
                answers.append({
                    "answer_id": answer_id, "question_id": question.question_id, "max_marks": question.max_marks,
                    "total": capped, "raw_total": raw, "done": answer_id in done,
                })
            return {"marker": self.marker, "sheet": self.sheet.name, "answers": answers}

    def answer(self, answer_id: str) -> dict:
        with self._lock:
            if answer_id not in self.question_of:
                raise SheetError(f"no answer {answer_id!r} in the sheet for marker {self.marker!r}")
            question = self.questions[self.question_of[answer_id]]
            by_point = {r["point_id"]: r for r in self._rows_for(answer_id)}
            total_only = "" in by_point
            points = []
            for p in question.marking_points:
                row = by_point.get(p.id)
                points.append({
                    "id": p.id, "description": p.description, "alternatives": p.alternatives, "marks": p.marks,
                    "steps": allowed_marks(p.marks), "value": p.value, "tolerance": p.tolerance, "formula": p.formula,
                    "awarded": _number(row["marks_awarded"]) if row else None,
                    "comment": row["comment"] if row else "", "in_sheet": row is not None,
                })
            raw, capped = self._total(answer_id)
            return {
                "answer_id": answer_id,
                "position": self.order.index(answer_id), "count": len(self.order),
                "question": {
                    "id": question.question_id, "title": question.title, "type": question.question_type,
                    "context": question.context, "text": question.question_text, "max_marks": question.max_marks,
                },
                "text": self._answer_file(answer_id).read_text(encoding="utf-8"),
                "points": points, "total_only": total_only,
                "raw_total": raw, "total": capped, "done": answer_id in self._done(),
            }

    # ── Writing ──────────────────────────────────────────────────────────────

    def set_mark(self, answer_id: str, point_id: str, marks: float | None = None, comment: str | None = None) -> dict:
        """Change the mark or the comment of one point and save the sheet."""
        with self._lock:
            row = next((r for r in self._rows_for(answer_id) if r["point_id"] == point_id), None)
            if row is None or not point_id:
                raise SheetError(f"no row for answer {answer_id!r}, point {point_id!r}")
            point = self.questions[self.question_of[answer_id]].point(point_id)
            if marks is not None:
                if marks not in allowed_marks(point.marks):
                    raise SheetError(f"{marks:g} is not a valid mark for a point worth {point.marks:g}")
                row["marks_awarded"] = f"{marks:g}"
            if comment is not None:
                row["comment"] = " ".join(comment.split())
            self._write()
            raw, capped = self._total(answer_id)
            return {"raw_total": raw, "total": capped}

    def set_done(self, answer_id: str, done: bool) -> dict:
        with self._lock:
            if answer_id not in self.question_of:
                raise SheetError(f"no answer {answer_id!r}")
            current = self._done()
            (current.add if done else current.discard)(answer_id)
            self._save_done(current)
            return {"done": done, "done_count": len(current & set(self.order))}


# ── The page ─────────────────────────────────────────────────────────────────

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Marking</title>
<style>
:root { --bg:#f6f5f1; --panel:#fff; --ink:#1d1c1a; --muted:#6b675f; --line:#dedad0; --accent:#1f5f8b; --accent-ink:#fff; --on:#1f5f8b; --done:#2c7a4b; --warn:#9a5b00; }
@media (prefers-color-scheme: dark) { :root { --bg:#161718; --panel:#1f2123; --ink:#ecebe7; --muted:#a09d95; --line:#34373a; --accent:#6fb3e0; --accent-ink:#0d1b24; --on:#6fb3e0; --done:#6cc48f; --warn:#e0a94f; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:16px/1.5 -apple-system, "Segoe UI", system-ui, sans-serif; }
header { position:sticky; top:0; z-index:5; background:var(--panel); border-bottom:1px solid var(--line); padding:10px 16px; display:flex; flex-wrap:wrap; gap:10px 14px; align-items:center; }
header select { font:inherit; padding:6px 8px; border:1px solid var(--line); border-radius:6px; background:var(--bg); color:var(--ink); max-width:100%; }
button { font:inherit; cursor:pointer; border:1px solid var(--line); background:var(--bg); color:var(--ink); border-radius:6px; padding:6px 12px; }
button:hover { border-color:var(--accent); }
button:focus-visible, select:focus-visible, textarea:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
.spacer { flex:1 1 auto; }
.total { font-weight:650; font-variant-numeric:tabular-nums; }
.progress, .saved { color:var(--muted); font-size:14px; }
.saved.error { color:var(--warn); font-weight:600; }
#done.is-done { background:var(--done); border-color:var(--done); color:#fff; }
main { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.15fr); gap:16px; padding:16px; max-width:1500px; margin:0 auto; }
@media (max-width: 900px) { main { grid-template-columns:1fr; } }
section { background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:16px; min-width:0; }
h2 { font-size:13px; letter-spacing:.06em; text-transform:uppercase; color:var(--muted); margin:0 0 8px; font-weight:650; }
.context { color:var(--muted); margin:0 0 10px; }
.qtext { font-weight:650; margin:0 0 4px; }
.meta { color:var(--muted); font-size:14px; margin:0 0 14px; }
pre.answer { white-space:pre-wrap; overflow-wrap:anywhere; font:inherit; margin:0; padding-top:14px; border-top:1px solid var(--line); }
.left { position:sticky; top:66px; align-self:start; max-height:calc(100vh - 82px); overflow:auto; }
@media (max-width: 900px) { .left { position:static; max-height:none; } }
ol.points { list-style:none; margin:0; padding:0; }
ol.points > li { padding:12px 0; border-top:1px solid var(--line); display:grid; grid-template-columns:2.2em minmax(0,1fr); gap:0 6px; }
ol.points > li:first-child { border-top:0; padding-top:0; }
.num { color:var(--muted); font-variant-numeric:tabular-nums; }
.desc { margin:0 0 6px; }
.alt, .numeric { color:var(--muted); font-size:14px; margin:0 0 6px; }
.numeric code { font-size:13px; }
.row { display:flex; flex-wrap:wrap; gap:8px; align-items:flex-start; }
.marks { display:inline-flex; border:1px solid var(--line); border-radius:6px; overflow:hidden; }
.marks button { border:0; border-radius:0; border-left:1px solid var(--line); padding:6px 14px; min-width:44px; font-variant-numeric:tabular-nums; background:var(--bg); }
.marks button:first-child { border-left:0; }
.marks button[aria-pressed="true"] { background:var(--on); color:var(--accent-ink); font-weight:650; }
textarea { font:inherit; font-size:14px; flex:1 1 220px; min-width:0; min-height:36px; height:36px; resize:vertical; padding:6px 8px; border:1px solid var(--line); border-radius:6px; background:var(--bg); color:var(--ink); }
.note { color:var(--muted); font-size:14px; margin:0 0 12px; }
.empty { color:var(--warn); }
</style>
</head>
<body>
<header>
  <button id="prev" title="Previous answer (left arrow)">← Previous</button>
  <select id="jump" aria-label="Jump to an answer"></select>
  <button id="next" title="Next answer (right arrow)">Next →</button>
  <span class="progress" id="progress"></span>
  <span class="spacer"></span>
  <span class="saved" id="saved" role="status"></span>
  <span class="total" id="total"></span>
  <button id="done"></button>
</header>
<main>
  <section class="left">
    <h2 id="qhead">Question</h2>
    <p class="context" id="context"></p>
    <p class="qtext" id="qtext"></p>
    <p class="meta" id="meta"></p>
    <h2>Answer</h2>
    <pre class="answer" id="answer"></pre>
  </section>
  <section>
    <h2>Marking points</h2>
    <p class="note" id="note"></p>
    <ol class="points" id="points"></ol>
  </section>
</main>
<script>
const TOKEN = "__TOKEN__";
const $ = id => document.getElementById(id);
const fmt = m => m === 0.5 ? "½" : (Number.isInteger(m) ? String(m) : (Math.floor(m) ? Math.floor(m) : "") + "½");
let overview = null, current = null;

async function api(path, body) {
  const options = body ? {method: "POST", headers: {"Content-Type": "application/json", "X-Token": TOKEN}, body: JSON.stringify(body)} : {};
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed");
  return data;
}
function saved(text, isError) { const s = $("saved"); s.textContent = text; s.className = "saved" + (isError ? " error" : ""); }
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }

function drawHeader() {
  const jump = $("jump"); jump.textContent = "";
  overview.answers.forEach((a, i) => {
    const o = el("option", "", `${a.done ? "✓ " : "   "}${i + 1}. ${a.answer_id}  (${fmt(a.total)}/${fmt(a.max_marks)})`);
    o.value = a.answer_id; jump.appendChild(o);
  });
  if (current) jump.value = current.answer_id;
  const done = overview.answers.filter(a => a.done).length;
  $("progress").textContent = `${done} of ${overview.answers.length} done · marking as ${overview.marker}`;
}
function drawTotal() {
  const capped = current.raw_total > current.total ? ` (points add to ${fmt(current.raw_total)}, capped)` : "";
  $("total").textContent = `${fmt(current.total)} / ${fmt(current.question.max_marks)}${capped}`;
  const b = $("done"); b.textContent = current.done ? "✓ Done" : "Mark as done"; b.className = current.done ? "is-done" : "";
  b.setAttribute("aria-pressed", current.done);
}

function drawAnswer() {
  const q = current.question;
  $("qhead").textContent = `Question ${q.id}` + (q.title ? ` · ${q.title}` : "");
  $("context").textContent = q.context || ""; $("context").hidden = !q.context;
  $("qtext").textContent = q.text;
  $("meta").textContent = `${q.type} · maximum ${fmt(q.max_marks)} · answer ${current.position + 1} of ${current.count} (${current.answer_id})`;
  $("answer").textContent = current.text.trim() || "(blank answer)";
  $("note").textContent = current.total_only
    ? "This answer has a total-only row in the sheet, so it cannot be marked point by point here."
    : (q.type === "calculation" ? "Calculation: penalise a mistake once, where it is made. Award later steps that follow correctly from the candidate's own figure." : "Marks are saved as you click.");
  const list = $("points"); list.textContent = "";
  current.points.forEach((p, i) => {
    const li = el("li"); li.appendChild(el("span", "num", `${i + 1}.`));
    const body = el("div");
    body.appendChild(el("p", "desc", p.description));
    p.alternatives.forEach(a => body.appendChild(el("p", "alt", `Also accept: ${a}`)));
    if (p.value !== null || p.formula) {
      const n = el("p", "numeric");
      const bits = [];
      if (p.value !== null) bits.push(`value ${p.value}` + (p.tolerance !== null ? ` ± ${p.tolerance}` : ""));
      if (p.formula) bits.push(`follows from: ${p.formula}`);
      n.textContent = bits.join(" · "); body.appendChild(n);
    }
    if (!p.in_sheet) { body.appendChild(el("p", "empty", "No row for this point in the sheet.")); li.appendChild(body); list.appendChild(li); return; }
    const row = el("div", "row");
    const group = el("div", "marks"); group.setAttribute("role", "group"); group.setAttribute("aria-label", `Marks for point ${i + 1}`);
    p.steps.forEach(step => {
      const b = el("button", "", fmt(step)); b.type = "button";
      b.setAttribute("aria-pressed", p.awarded === step);
      b.title = step === 0 ? "No marks" : (step === p.marks ? "Full marks" : `${fmt(step)} marks`);
      b.onclick = async () => {
        try {
          const r = await api("/api/mark", {answer_id: current.answer_id, point_id: p.id, marks: step});
          p.awarded = step; current.raw_total = r.raw_total; current.total = r.total;
          group.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", x === b));
          const o = overview.answers.find(a => a.answer_id === current.answer_id); o.total = r.total;
          drawTotal(); drawHeader(); saved("Saved");
        } catch (e) { saved("Not saved: " + e.message, true); }
      };
      group.appendChild(b);
    });
    row.appendChild(group);
    const box = el("textarea"); box.placeholder = "Comment (optional)"; box.value = p.comment; box.setAttribute("aria-label", `Comment for point ${i + 1}`);
    box.onchange = async () => {
      try { await api("/api/mark", {answer_id: current.answer_id, point_id: p.id, comment: box.value}); p.comment = box.value; saved("Saved"); }
      catch (e) { saved("Not saved: " + e.message, true); }
    };
    row.appendChild(box); body.appendChild(row); li.appendChild(body); list.appendChild(li);
  });
  drawTotal();
}

async function show(answerId) {
  if (document.activeElement && document.activeElement.tagName === "TEXTAREA") document.activeElement.blur();
  current = await api("/api/answer?id=" + encodeURIComponent(answerId));
  drawAnswer(); drawHeader(); saved("");
  history.replaceState(null, "", "#" + encodeURIComponent(answerId));
  window.scrollTo(0, 0);
}
function step(delta) {
  const i = current.position + delta;
  if (i >= 0 && i < overview.answers.length) show(overview.answers[i].answer_id);
}
$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("jump").onchange = e => show(e.target.value);
$("done").onclick = async () => {
  try {
    const r = await api("/api/done", {answer_id: current.answer_id, done: !current.done});
    current.done = r.done; overview.answers.find(a => a.answer_id === current.answer_id).done = r.done;
    drawTotal(); drawHeader(); saved("Saved");
  } catch (e) { saved("Not saved: " + e.message, true); }
};
document.addEventListener("keydown", e => {
  if (["TEXTAREA", "SELECT", "INPUT"].includes(e.target.tagName) || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "ArrowLeft") step(-1);
  if (e.key === "ArrowRight") step(1);
});
(async () => {
  try {
    overview = await api("/api/overview");
    const wanted = decodeURIComponent(location.hash.slice(1));
    const first = overview.answers.find(a => a.answer_id === wanted) || overview.answers.find(a => !a.done) || overview.answers[0];
    await show(first.answer_id);
  } catch (e) { saved("Could not load: " + e.message, true); }
})();
</script>
</body>
</html>
"""


def make_handler(session: MarkingSession, token: str):
    page = PAGE.replace("__TOKEN__", token).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # keep the terminal quiet
            pass

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data: dict) -> None:
            self._send(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")

        def _local(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost")

        def do_GET(self) -> None:
            if not self._local():
                return self._json(403, {"error": "this page is for this computer only"})
            url = urlparse(self.path)
            try:
                if url.path == "/":
                    return self._send(200, page, "text/html; charset=utf-8")
                if url.path == "/api/overview":
                    return self._json(200, session.overview())
                if url.path == "/api/answer":
                    return self._json(200, session.answer(parse_qs(url.query).get("id", [""])[0]))
            except SheetError as exc:
                return self._json(400, {"error": str(exc)})
            # There is deliberately no route that serves a file from disk.
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if not self._local() or self.headers.get("X-Token") != token:
                return self._json(403, {"error": "not allowed"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path == "/api/mark":
                    marks = body.get("marks")
                    return self._json(200, session.set_mark(
                        str(body.get("answer_id", "")), str(body.get("point_id", "")),
                        float(marks) if marks is not None else None, body.get("comment"),
                    ))
                if self.path == "/api/done":
                    return self._json(200, session.set_done(str(body.get("answer_id", "")), bool(body.get("done"))))
            except (SheetError, ValueError, TypeError) as exc:
                return self._json(400, {"error": str(exc)})
            self._json(404, {"error": "not found"})

    return Handler


def open_session(sheet: Path, questions_dir: Path | None = None, data: str = "local", marker: str | None = None) -> MarkingSession:
    """Load the sheet with its questions and answers. Questions default to a questions/ folder beside the sheet."""
    if not sheet.is_file():
        raise SheetError(f"marks sheet not found: {sheet}")
    if questions_dir is None and (sheet.parent / "questions").is_dir():
        questions_dir = sheet.parent / "questions"
    if questions_dir is not None:
        loaded = [load_question_file(p) for p in sorted(questions_dir.glob("*.json"))]
    else:
        loaded = load_questions(data)
    return MarkingSession(sheet, {q.question_id: q for q in loaded}, sheet.parent / "answers", marker)


def serve(session: MarkingSession, port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(session, secrets.token_urlsafe(16)))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.marking_page", description="Mark answers by hand in a local browser page.")
    p.add_argument("--sheet", type=Path, required=True, help="the marks sheet to fill in; answers are read from answers/ beside it")
    p.add_argument("--questions-dir", type=Path, help="folder of question files; default is questions/ beside the sheet, else data/<--data>/questions")
    p.add_argument("--data", choices=["public", "local"], default="local", help="where the questions are, if not beside the sheet")
    p.add_argument("--marker", help="whose rows to mark; needed only when the sheet has several markers")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    args = p.parse_args(argv)

    try:
        session = open_session(args.sheet, args.questions_dir, args.data, args.marker)
        server = serve(session, args.port)
    except (SheetError, DataError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: could not start on port {args.port} ({exc}). Try --port with another number.", file=sys.stderr)
        return 2

    url = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        shown = args.sheet.resolve().relative_to(REPO_ROOT)
    except ValueError:
        shown = args.sheet
    print(f"Marking {len(session.order)} answer(s) as {session.marker!r}. Saving to {shown}.", flush=True)
    print(f"Open {url}  (Ctrl+C here to stop)", flush=True)
    if not args.no_open:
        threading.Timer(0.4, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped. Your marks are saved.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
